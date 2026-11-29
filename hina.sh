#!/usr/bin/env bash
# Hina launcher: runs everything directly on your machine (no Docker).
#
#   ./hina.sh                         show all available commands
#   ./hina.sh start                      web app + gateway + model host, local only
#   ./hina.sh start-agent                start only the Python model host
#   ./hina.sh stop
#   ./hina.sh restart
#   ./hina.sh status
#   ./hina.sh logs [app|gateway|proxy|tunnel]
#   ./hina.sh install-tunnel [cloudflared|ngrok]
#   ./hina.sh auth-ngrok <authtoken>
#   ./hina.sh expose [cloudflared|ngrok] start Hina and publish it through a tunnel
#   ./hina.sh unexpose                   back to local-only
#   ./hina.sh link                       print the private public link again
#   ./hina.sh doctor                     check prerequisites
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export PATH="$HOME/.local/bin:$PATH"

# ---------------------------------------------------------------- paths ----
RUNNER="$ROOT_DIR/server/run-local.mjs"
GATEWAY_JS="$ROOT_DIR/server/gateway.mjs"
PROXY_JS="$ROOT_DIR/server/expose-proxy.mjs"
MODEL_HOST="$ROOT_DIR/python/mcp_helper/model_host.py"
REQUIREMENTS_FILE="$ROOT_DIR/requirements.txt"
AI_REQUIREMENTS_FILE="$ROOT_DIR/python/mcp_helper/requirements-ai.txt"
MODEL_ACTIVATE="$ROOT_DIR/python/hinav4/bin/activate"
MODEL_PYTHON="$ROOT_DIR/python/hinav4/bin/python"
FRONTEND_DIR="$ROOT_DIR/hinav4-frontend"
FRONTEND_NEXT="$FRONTEND_DIR/node_modules/next/dist/bin/next"

RUN_DIR="$ROOT_DIR/.hina-run"
PID_FILE="$ROOT_DIR/.hina-app.pid"            # web app (kept for compatibility)
MODEL_PID_FILE="$ROOT_DIR/.hina-model-host.pid"
LOG_FILE="$ROOT_DIR/.hina-app.log"
GATEWAY_PID="$RUN_DIR/gateway.pid"   # legacy; the gateway is now owned by run-local.mjs
PROXY_PID="$RUN_DIR/proxy.pid";      PROXY_LOG="$RUN_DIR/proxy.log"
PROXY_PORT_FILE="$RUN_DIR/proxy-port"
TUNNEL_PID="$RUN_DIR/tunnel.pid";    TUNNEL_LOG="$RUN_DIR/tunnel.log"
TUNNEL_KIND_FILE="$RUN_DIR/tunnel.kind"
MODE_FILE="$RUN_DIR/mode"                     # "local" or "expose"
PUBLIC_URL_FILE="$RUN_DIR/public-url"
SHARE_TOKEN_FILE="$RUN_DIR/share-token"

# ------------------------------------------------------------- settings ----
WEB_PORT="${HINA_WEB_PORT:-3000}"
GATEWAY_PORT="${HINA_GATEWAY_PORT:-8787}"
PROXY_PORT_WAS_SET="${HINA_PROXY_PORT+x}"
PROXY_PORT="${HINA_PROXY_PORT:-8080}"
DEFAULT_TUNNEL="${HINA_TUNNEL:-cloudflared}"

log() { printf '%s\n' "$*"; }
err() { printf '%s\n' "$*" >&2; }
have() { command -v "$1" >/dev/null 2>&1; }

# ------------------------------------------------------ process helpers ----
read_pid_file() {
  local file="$1" value
  [[ -f "$file" ]] || return 1
  value="$(<"$file")"
  [[ "$value" =~ ^[0-9]+$ ]] || return 1
  printf '%s\n' "$value"
}

proc_matches() {
  local pid="$1" needle="$2" command_line
  kill -0 "$pid" 2>/dev/null || return 1
  command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
  [[ "$command_line" == *"$needle"* ]]
}

managed_running() {
  local pid
  pid="$(read_pid_file "$1")" || return 1
  proc_matches "$pid" "$2"
}

stop_managed() {
  local label="$1" file="$2" needle="$3" pid
  if ! pid="$(read_pid_file "$file")"; then
    rm -f -- "$file"
    return 0
  fi
  if proc_matches "$pid" "$needle"; then
    kill -TERM "$pid" 2>/dev/null || true
    for _ in {1..50}; do
      proc_matches "$pid" "$needle" || break
      sleep 0.2
    done
    if proc_matches "$pid" "$needle"; then
      err "$label did not stop in time (PID $pid)."
      return 1
    fi
    log "$label stopped."
  fi
  rm -f -- "$file"
}

wait_for_http() {
  local url="$1" tries="${2:-50}"
  for ((i = 0; i < tries; i++)); do
    if curl -fsS --max-time 1 "$url" >/dev/null 2>&1; then return 0; fi
    sleep 0.2
  done
  return 1
}

# ------------------------------------------------------- dependencies ------
ensure_dependencies() {
  local command_name
  for command_name in python3 node npm sha256sum curl; do
    if ! have "$command_name"; then
      err "Required command not found: $command_name"
      return 1
    fi
  done

  if [[ ! -f "$MODEL_ACTIVATE" || ! -x "$MODEL_PYTHON" ]]; then
    log "Creating Python virtual environment at $ROOT_DIR/python/hinav4."
    if ! python3 -m venv "$ROOT_DIR/python/hinav4"; then
      err "Could not create the virtual environment. Install Python venv support (e.g. python3-venv) and try again."
      return 1
    fi
  fi

  local req_files=() pip_args=() f
  for f in "$REQUIREMENTS_FILE" "$AI_REQUIREMENTS_FILE"; do
    if [[ -f "$f" ]]; then
      req_files+=("$f")
      pip_args+=(-r "$f")
    fi
  done
  if ((${#req_files[@]})); then
    local python_stamp="$ROOT_DIR/python/hinav4/.hina-requirements.sha256"
    local python_fingerprint python_version python_state
    python_fingerprint="$(sha256sum "${req_files[@]}" | sha256sum | awk '{print $1}')"
    python_version="$("$MODEL_PYTHON" --version 2>&1)"
    python_state="$python_fingerprint $python_version"
    if [[ ! -f "$python_stamp" ]] || [[ "$(<"$python_stamp")" != "$python_state" ]]; then
      log "Installing Python dependencies."
      "$MODEL_PYTHON" -m pip install "${pip_args[@]}"
      printf '%s\n' "$python_state" >"$python_stamp.tmp"
      mv -- "$python_stamp.tmp" "$python_stamp"
    else
      log "Python dependencies are up to date."
    fi
  else
    err "No requirements.txt found; skipping Python dependency install."
  fi

  local frontend_stamp="$FRONTEND_DIR/node_modules/.hina-package-lock.sha256"
  local frontend_fingerprint
  frontend_fingerprint="$(sha256sum "$FRONTEND_DIR/package.json" "$FRONTEND_DIR/package-lock.json" | sha256sum | awk '{print $1}')"
  if [[ ! -x "$FRONTEND_NEXT" || ! -f "$frontend_stamp" ]] || [[ "$(<"$frontend_stamp")" != "$frontend_fingerprint" ]]; then
    log "Installing frontend dependencies with npm ci."
    (cd "$FRONTEND_DIR" && npm ci)
    printf '%s\n' "$frontend_fingerprint" >"$frontend_stamp.tmp"
    mv -- "$frontend_stamp.tmp" "$frontend_stamp"
  else
    log "Frontend dependencies are up to date."
  fi
}

# --------------------------------------------------------- model host ------
is_model_host_process() {
  local pid="$1" command_line executable expected_executable
  kill -0 "$pid" 2>/dev/null || return 1
  command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
  executable="$(readlink -f "/proc/$pid/exe" 2>/dev/null || true)"
  expected_executable="$(readlink -f "$MODEL_PYTHON" 2>/dev/null || true)"
  [[ -n "$executable" && "$executable" == "$expected_executable" && "$command_line" == *"$MODEL_HOST"* ]] \
    || [[ "$command_line" == *"source"*"$MODEL_ACTIVATE"*"$MODEL_HOST"* ]]
}

find_model_host_process() {
  local pid command_line
  while read -r pid command_line; do
    if is_model_host_process "$pid"; then
      printf '%s\n' "$pid"
      return 0
    fi
  done < <(ps -eo pid=,args=)
  return 1
}

stop_model_host_process() {
  local pid="$1"
  kill -INT "$pid"
  for _ in {1..50}; do
    is_model_host_process "$pid" || return 0
    sleep 0.2
  done
  kill -TERM "$pid"
  for _ in {1..25}; do
    is_model_host_process "$pid" || return 0
    sleep 0.2
  done
  return 1
}

start_model_host() {
  local model_pid="" model_log_start_line=0

  if [[ -f "$MODEL_PID_FILE" ]]; then
    model_pid="$(<"$MODEL_PID_FILE")"
    if [[ "$model_pid" =~ ^[0-9]+$ ]] && is_model_host_process "$model_pid"; then
      log "Model host is already running (PID $model_pid)."
      return 0
    fi
    rm -f -- "$MODEL_PID_FILE"
  fi

  model_pid="$(find_model_host_process || true)"
  if [[ -n "$model_pid" ]]; then
    log "Model host is already running (PID $model_pid); leaving it unmanaged."
    return 0
  fi

  [[ -f "$LOG_FILE" ]] && model_log_start_line="$(wc -l <"$LOG_FILE")"

  # The model host always talks to the gateway locally, even when the browser
  # reaches it through a tunnel. /agent is never exposed publicly.
  if [[ -z "${HINA_UI_WS:-}" ]]; then
    if [[ "$(current_mode)" == "expose" ]]; then
      export HINA_UI_WS="ws://127.0.0.1:$GATEWAY_PORT/agent"
    elif [[ -n "${NEXT_PUBLIC_CHAT_WS_URL:-}" ]]; then
      HINA_UI_WS="$("$MODEL_PYTHON" -c 'import sys; from urllib.parse import urlsplit, urlunsplit; u = urlsplit(sys.argv[1]); print(urlunsplit((u.scheme, u.netloc, "/agent", u.query, "")))' "$NEXT_PUBLIC_CHAT_WS_URL")"
      export HINA_UI_WS
    else
      local gateway_host="${HINA_GATEWAY_HOST:-127.0.0.1}"
      if [[ "$gateway_host" == "0.0.0.0" || "$gateway_host" == "::" ]]; then
        gateway_host="127.0.0.1"
      fi
      if [[ "$gateway_host" == *:* && "$gateway_host" != \[* ]]; then
        gateway_host="[$gateway_host]"
      fi
      export HINA_UI_WS="ws://$gateway_host:$GATEWAY_PORT/agent"
    fi
  fi

  (
    cd "$ROOT_DIR"
    nohup bash -c 'trap - INT; source "$1" && cd "$2" && exec python "$3"' \
      _ "$MODEL_ACTIVATE" "$ROOT_DIR" "$MODEL_HOST" >>"$LOG_FILE" 2>&1 </dev/null &
    printf '%s\n' "$!" >"$MODEL_PID_FILE"
  )
  model_pid="$(<"$MODEL_PID_FILE")"

  for _ in {1..300}; do
    if tail -n "+$((model_log_start_line + 1))" "$LOG_FILE" 2>/dev/null | grep -q 'hina_ui connected to'; then
      local connected_pid
      if is_model_host_process "$model_pid"; then
        connected_pid="$model_pid"
      else
        connected_pid="$(find_model_host_process || true)"
      fi
      if [[ -z "$connected_pid" ]]; then
        rm -f -- "$MODEL_PID_FILE"
        err "Model host connected, but its process could not be identified."
        return 1
      fi
      model_pid="$connected_pid"
      printf '%s\n' "$model_pid" >"$MODEL_PID_FILE"
      log "Model host connected to the Hina gateway (PID $model_pid)."
      return 0
    fi
    if ! kill -0 "$model_pid" 2>/dev/null; then
      rm -f -- "$MODEL_PID_FILE"
      err "Model host failed to start. Recent log output:"
      tail -n 30 "$LOG_FILE" >&2 || true
      return 1
    fi
    sleep 0.2
  done
  err "Model host did not connect within 60 seconds (PID $model_pid). It remains running; check $LOG_FILE."
  return 1
}

# ------------------------------------------------------------ web app ------
start_web_app() {
  local log_start_line=0 app_pid=""

  if managed_running "$PID_FILE" "$RUNNER"; then
    log "Web app is already running."
    return 0
  fi
  rm -f -- "$PID_FILE"

  [[ -f "$LOG_FILE" ]] && log_start_line="$(wc -l <"$LOG_FILE")"
  # PORT is for Next only; pin the gateway port so it can never inherit 3000.
  HINA_GATEWAY_PORT="$GATEWAY_PORT" PORT="$WEB_PORT" nohup node "$RUNNER" dev >>"$LOG_FILE" 2>&1 </dev/null &
  app_pid=$!
  printf '%s\n' "$app_pid" >"$PID_FILE"

  for _ in {1..150}; do
    local new_output url
    new_output="$(tail -n "+$((log_start_line + 1))" "$LOG_FILE" 2>/dev/null || true)"
    if grep -q 'Local:.*http' <<<"$new_output"; then
      url="$(sed -n 's/.*Local: *\(http[^ ]*\).*/\1/p' <<<"$new_output" | tail -n 1)"
      log "Web app ready at $url."
      return 0
    fi
    if ! proc_matches "$app_pid" "$RUNNER"; then
      rm -f -- "$PID_FILE"
      err "Web app failed to start. Recent log output:"
      tail -n 20 "$LOG_FILE" >&2 || true
      return 1
    fi
    sleep 0.2
  done
  log "Web app is still starting (PID $app_pid). Logs: $LOG_FILE"
}

new_share_token() {
  (umask 077; od -An -tx1 -N24 /dev/urandom | tr -d ' \n' >"$SHARE_TOKEN_FILE")
}

proxy_port_available() {
  node - "$1" >/dev/null 2>&1 <<'NODE'
const net = require("node:net");
const portText = process.argv[2] ?? "";
if (!/^[0-9]{1,5}$/.test(portText)) process.exit(2);
const port = Number(portText);
if (!Number.isInteger(port) || port < 1 || port > 65535) process.exit(2);
const server = net.createServer();
server.once("error", () => process.exit(1));
server.listen(port, "127.0.0.1", () => server.close());
NODE
}

select_proxy_port() {
  local status base candidate limit
  if proxy_port_available "$PROXY_PORT"; then
    return 0
  else
    status=$?
  fi

  if [[ "$status" -eq 2 ]]; then
    err "Invalid access proxy port: $PROXY_PORT (expected 1-65535)."
    return 1
  fi

  if [[ -n "$PROXY_PORT_WAS_SET" || -n "${HINA_CF_TUNNEL_TOKEN:-}" ]]; then
    err "Access proxy port $PROXY_PORT is already in use."
    err "Stop its listener or choose a free HINA_PROXY_PORT matching your tunnel route."
    return 1
  fi

  base=$((10#$PROXY_PORT))
  limit=$((base + 20))
  if ((limit > 65535)); then limit=65535; fi
  for ((candidate = base + 1; candidate <= limit; candidate++)); do
    if proxy_port_available "$candidate"; then
      log "Access proxy port $base is occupied; using free port $candidate."
      PROXY_PORT="$candidate"
      return 0
    fi
  done

  err "No free access proxy port found between $base and $limit."
  err "Stop a listener or set HINA_PROXY_PORT to a free port."
  return 1
}

start_proxy() {
  if [[ ! -f "$PROXY_JS" ]]; then
    err "Access proxy script is missing: $PROXY_JS"
    return 1
  fi
  stop_managed "Old proxy" "$PROXY_PID" "$PROXY_JS" || return 1
  select_proxy_port || return 1
  : >"$PROXY_LOG"
  printf '%s\n' "$PROXY_PORT" >"$PROXY_PORT_FILE"
  new_share_token
  HINA_SHARE_TOKEN="$(<"$SHARE_TOKEN_FILE")" HINA_PROXY_PORT="$PROXY_PORT" \
    HINA_WEB_PORT="$WEB_PORT" HINA_GATEWAY_PORT="$GATEWAY_PORT" \
    nohup node "$PROXY_JS" >>"$PROXY_LOG" 2>&1 </dev/null &
  printf '%s\n' "$!" >"$PROXY_PID"
  sleep 0.5
  if ! managed_running "$PROXY_PID" "$PROXY_JS"; then
    err "Access proxy failed to start:"
    tail -n 20 "$PROXY_LOG" >&2 || true
    return 1
  fi
}

# --------------------------------------------------------------- tunnel ----
ngrok_has_token() {
  [[ -n "${NGROK_AUTHTOKEN:-}" ]] && return 0
  local cfg
  for cfg in "$HOME/.config/ngrok/ngrok.yml" "$HOME/.ngrok2/ngrok.yml"; do
    grep -qs 'authtoken' "$cfg" && return 0
  done
  return 1
}

start_tunnel() {
  local kind="$1" pattern="" pid
  : >"$TUNNEL_LOG"
  rm -f -- "$PUBLIC_URL_FILE"

  case "$kind" in
    cloudflared)
      have cloudflared || { err "cloudflared is not installed. Run: ./hina.sh install-tunnel cloudflared"; return 1; }
      if [[ -n "${HINA_CF_TUNNEL_TOKEN:-}" ]]; then
        # Named tunnel on your own domain. Route it to http://127.0.0.1:$PROXY_PORT in the Cloudflare dashboard.
        if [[ -z "${HINA_PUBLIC_URL:-}" ]]; then
          err "Named Cloudflare tunnel needs HINA_PUBLIC_URL (e.g. https://hina.example.com)."
          return 1
        fi
        TUNNEL_TOKEN="$HINA_CF_TUNNEL_TOKEN" nohup cloudflared tunnel --no-autoupdate run >"$TUNNEL_LOG" 2>&1 </dev/null &
      else
        nohup cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:$PROXY_PORT" >"$TUNNEL_LOG" 2>&1 </dev/null &
        pattern='https://[a-z0-9-]+\.trycloudflare\.com'
      fi
      ;;
    ngrok)
      have ngrok || { err "ngrok is not installed. Run: ./hina.sh install-tunnel ngrok"; return 1; }
      if ! ngrok_has_token; then
        err "ngrok needs an authtoken. Run: ./hina.sh auth-ngrok <token>   (https://dashboard.ngrok.com/get-started/your-authtoken)"
        return 1
      fi
      local args=(http "127.0.0.1:$PROXY_PORT" --log=stdout)
      [[ -n "${HINA_NGROK_DOMAIN:-}" ]] && args+=(--url "https://$HINA_NGROK_DOMAIN")
      nohup ngrok "${args[@]}" >"$TUNNEL_LOG" 2>&1 </dev/null &
      pattern='https://[A-Za-z0-9.-]+\.ngrok[A-Za-z0-9.-]*'
      ;;
    *)
      err "Unknown tunnel provider: $kind (use cloudflared or ngrok)"
      return 1
      ;;
  esac
  pid=$!
  printf '%s\n' "$pid" >"$TUNNEL_PID"
  printf '%s\n' "$kind" >"$TUNNEL_KIND_FILE"

  if [[ -n "${HINA_PUBLIC_URL:-}" && -z "$pattern" ]]; then
    printf '%s\n' "${HINA_PUBLIC_URL%/}" >"$PUBLIC_URL_FILE"
    return 0
  fi

  local url=""
  for _ in {1..150}; do
    url="$(grep -Eo "$pattern" "$TUNNEL_LOG" 2>/dev/null | head -n 1 || true)"
    [[ -n "$url" ]] && break
    if ! proc_matches "$pid" "$kind"; then
      err "$kind exited. Recent log output:"
      tail -n 20 "$TUNNEL_LOG" >&2 || true
      return 1
    fi
    sleep 0.2
  done
  if [[ -z "$url" ]]; then
    err "Timed out waiting for the $kind URL. Check $TUNNEL_LOG"
    return 1
  fi
  printf '%s\n' "$url" >"$PUBLIC_URL_FILE"
}

install_tunnel() {
  local kind="${1:-$DEFAULT_TUNNEL}" arch dest="$HOME/.local/bin"
  case "$(uname -m)" in
    x86_64) arch=amd64 ;;
    aarch64 | arm64) arch=arm64 ;;
    armv7l | armv6l) arch=arm ;;
    *) err "Unsupported CPU: $(uname -m)"; return 1 ;;
  esac
  mkdir -p "$dest"

  case "$kind" in
    cloudflared)
      if have cloudflared; then log "cloudflared already installed: $(cloudflared --version 2>&1 | head -n1)"; return 0; fi
      if have pacman && sudo pacman -S --needed --noconfirm cloudflared; then :
      elif have yay && yay -S --needed --noconfirm cloudflared-bin; then :
      else
        log "Downloading the cloudflared release binary to $dest."
        curl -fL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$arch" -o "$dest/cloudflared"
        chmod +x "$dest/cloudflared"
      fi
      ;;
    ngrok)
      if have ngrok; then log "ngrok already installed: $(ngrok version 2>&1 | head -n1)"; return 0; fi
      if have yay && yay -S --needed --noconfirm ngrok; then :
      else
        log "Downloading ngrok to $dest."
        local tmp
        tmp="$(mktemp -d)"
        curl -fL "https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-linux-$arch.tgz" -o "$tmp/ngrok.tgz"
        tar -xzf "$tmp/ngrok.tgz" -C "$dest" ngrok
        rm -rf -- "$tmp"
      fi
      ;;
    *)
      err "Usage: $0 install-tunnel [cloudflared|ngrok]"
      return 1
      ;;
  esac

  if have "$kind"; then
    log "$kind installed."
    if [[ "$kind" == "ngrok" ]]; then log "Next: ./hina.sh auth-ngrok <your-authtoken>"; fi
  else
    err "$kind was installed but is not on PATH. Add \$HOME/.local/bin to your PATH."
    return 1
  fi
}

# ------------------------------------------------------------- lifecycle ---
current_mode() {
  if [[ -f "$MODE_FILE" ]]; then cat "$MODE_FILE"; else printf 'local\n'; fi
}

print_public_link() {
  if [[ -f "$PUBLIC_URL_FILE" && -f "$SHARE_TOKEN_FILE" ]]; then
    log ""
    log "Private public link (contains your access key; do not post it):"
    log "  $(<"$PUBLIC_URL_FILE")/?key=$(<"$SHARE_TOKEN_FILE")"
    log ""
  else
    err "Hina is not exposed. Run: ./hina.sh expose"
  fi
}

start_local() {
  mkdir -p "$RUN_DIR"
  ensure_dependencies
  printf 'local\n' >"$MODE_FILE"
  start_web_app
  start_model_host
}

start_exposed() {
  local kind="${1:-$DEFAULT_TUNNEL}"
  mkdir -p "$RUN_DIR"
  ensure_dependencies
  have curl || { err "curl is required."; return 1; }

  if ! start_proxy; then
    if ! managed_running "$PROXY_PID" "$PROXY_JS"; then
      rm -f -- "$PROXY_PID" "$PROXY_PORT_FILE" "$SHARE_TOKEN_FILE"
    fi
    return 1
  fi
  if ! start_tunnel "$kind"; then
    if stop_managed "Access proxy" "$PROXY_PID" "$PROXY_JS"; then
      rm -f -- "$SHARE_TOKEN_FILE" "$PROXY_PORT_FILE"
    else
      err "The access proxy may still be running; use ./hina.sh stop to retry cleanup."
    fi
    rm -f -- "$PUBLIC_URL_FILE" "$TUNNEL_KIND_FILE"
    return 1
  fi
  printf 'expose\n' >"$MODE_FILE"

  local public_url ws_url
  public_url="$(<"$PUBLIC_URL_FILE")"
  ws_url="wss://${public_url#https://}/ws"
  # Baked into the browser bundle when the web app starts, so it starts after the tunnel.
  export NEXT_PUBLIC_CHAT_WS_URL="$ws_url"
  # The public ws URL is not loopback, so run-local.mjs would normally skip the gateway.
  # These make it start (and later stop) the local gateway itself, with per-tab routing.
  export HINA_MANAGE_LOCAL_GATEWAY=true
  export HINA_GATEWAY_HOST=127.0.0.1
  export HINA_GATEWAY_ROUTING=turn

  start_web_app
  start_model_host
  print_public_link
  err "Anyone with that link can use Hina, including tools that touch this computer. Run ./hina.sh unexpose when done."
}

stop_all() {
  local failed=0 model_pid
  if [[ -f "$MODEL_PID_FILE" ]]; then
    model_pid="$(<"$MODEL_PID_FILE")"
    if [[ "$model_pid" =~ ^[0-9]+$ ]] && is_model_host_process "$model_pid"; then
      if stop_model_host_process "$model_pid"; then log "Model host stopped."; else err "Model host did not stop (PID $model_pid)."; failed=1; fi
    fi
    rm -f -- "$MODEL_PID_FILE"
  fi
  stop_managed "Web app" "$PID_FILE" "$RUNNER" || failed=1
  local kind needle
  kind="$(cat "$TUNNEL_KIND_FILE" 2>/dev/null || true)"
  needle="${kind:-cloudflared}"
  stop_managed "Tunnel" "$TUNNEL_PID" "$needle" || failed=1
  if stop_managed "Access proxy" "$PROXY_PID" "$PROXY_JS"; then
    rm -f -- "$PROXY_PORT_FILE"
  else
    failed=1
  fi
  stop_managed "Gateway" "$GATEWAY_PID" "$GATEWAY_JS" || failed=1
  rm -f -- "$MODE_FILE" "$PUBLIC_URL_FILE" "$SHARE_TOKEN_FILE" "$TUNNEL_KIND_FILE"
  return "$failed"
}

show_status() {
  local mode kind
  mode="$(current_mode)"
  kind="$(cat "$TUNNEL_KIND_FILE" 2>/dev/null || true)"
  row() { printf '  %-14s %s\n' "$1" "$2"; }
  log "Hina status (mode: $mode)"
  if managed_running "$PID_FILE" "$RUNNER"; then row "Web app" "running (PID $(<"$PID_FILE"))"; else row "Web app" "stopped"; fi
  local mp; mp="$(find_model_host_process || true)"
  if [[ -n "$mp" ]]; then row "Model host" "running (PID $mp)"; else row "Model host" "stopped"; fi
  if curl -fsS --max-time 1 "http://127.0.0.1:$GATEWAY_PORT/health" >/dev/null 2>&1; then row "Gateway" "healthy on :$GATEWAY_PORT"; else row "Gateway" "not answering"; fi
  local proxy_port="$PROXY_PORT"
  if [[ -f "$PROXY_PORT_FILE" ]]; then proxy_port="$(<"$PROXY_PORT_FILE")"; fi
  if managed_running "$PROXY_PID" "$PROXY_JS"; then row "Access proxy" "running on :$proxy_port"; else row "Access proxy" "off"; fi
  if [[ -n "$kind" ]] && managed_running "$TUNNEL_PID" "$kind"; then row "Tunnel" "$kind -> $(cat "$PUBLIC_URL_FILE" 2>/dev/null || echo '?')"; else row "Tunnel" "off"; fi
}

show_logs() {
  case "${1:-app}" in
    app) tail -n 80 -f "$LOG_FILE" ;;
    gateway) tail -n 300 -f "$LOG_FILE" | grep --line-buffered -E "gateway|^\[(ui|agent|blocked)" ;;
    proxy) tail -n 80 -f "$PROXY_LOG" ;;
    tunnel) tail -n 80 -f "$TUNNEL_LOG" ;;
    *) err "Usage: $0 logs [app|gateway|proxy|tunnel]"; return 2 ;;
  esac
}

doctor() {
  local ok=1 c
  for c in python3 node npm curl sha256sum; do
    if have "$c"; then log "  ok   $c"; else log "  MISS $c"; ok=0; fi
  done
  for c in cloudflared ngrok; do
    if have "$c"; then log "  ok   $c (tunnel)"; else log "  --   $c not installed (./hina.sh install-tunnel $c)"; fi
  done
  [[ -f "$MODEL_ACTIVATE" ]] && log "  ok   python venv" || log "  --   python venv missing (created on first start)"
  [[ -f "$ROOT_DIR/.env" ]] && log "  ok   .env present" || log "  --   no .env in project root (needed for provider keys)"
  ((ok)) || return 1
}

start_agent() {
  if [[ ! -x "$MODEL_PYTHON" ]]; then
    err "Python virtual environment is missing. Run ./hina.sh start first."
    return 1
  fi
  if ! curl -fsS --max-time 1 "http://127.0.0.1:$GATEWAY_PORT/health" >/dev/null 2>&1; then
    err "Hina gateway is not running on port $GATEWAY_PORT. Start Hina first."
    return 1
  fi
  start_model_host
}

usage() {
  cat >&2 <<EOF
Usage: $0 <command>
  help                          show this command list
  start                         start Hina locally
  start-agent                   start only the Python model host (requires a running gateway)
  stop                          stop everything this script started
  restart                       stop, then start in the same mode
  status                        show what is running
  logs [app|gateway|proxy|tunnel]
  install-tunnel [cloudflared|ngrok]
  auth-ngrok <authtoken>
  expose [cloudflared|ngrok]    start Hina and publish it via a tunnel (private key link)
  unexpose                      stop the tunnel and go back to local-only
  link                          print the private link again
  doctor                        check prerequisites
EOF
}

if [[ -z "${1:-}" || "$1" == "help" || "$1" == "--help" || "$1" == "-h" ]]; then
  usage
  exit 0
fi

case "${1:-}" in
  start) start_local ;;
  start-agent) start_agent ;;
  stop) stop_all || true ;;
  restart)
    prev_mode="$(current_mode)"; prev_kind="$(cat "$TUNNEL_KIND_FILE" 2>/dev/null || true)"
    stop_all || true
    if [[ "$prev_mode" == "expose" ]]; then start_exposed "${prev_kind:-$DEFAULT_TUNNEL}"; else start_local; fi
    ;;
  status) show_status ;;
  logs) show_logs "${2:-app}" ;;
  install-tunnel) install_tunnel "${2:-$DEFAULT_TUNNEL}" ;;
  auth-ngrok)
    [[ -n "${2:-}" ]] || { err "Usage: $0 auth-ngrok <authtoken>"; exit 2; }
    have ngrok || { err "ngrok not installed. Run: $0 install-tunnel ngrok"; exit 1; }
    ngrok config add-authtoken "$2"
    ;;
  expose) stop_all || true; start_exposed "${2:-$DEFAULT_TUNNEL}" ;;
  unexpose) stop_all || true; start_local ;;
  link) print_public_link ;;
  doctor) doctor ;;
  *)
    err "Unknown command: $1"
    usage
    exit 2
    ;;
esac