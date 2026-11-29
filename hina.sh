#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
RUNNER="$ROOT_DIR/server/run-local.mjs"
MODEL_HOST="$ROOT_DIR/python/mcp_helper/model_host.py"
REQUIREMENTS_FILE="$ROOT_DIR/requirements.txt"
AI_REQUIREMENTS_FILE="$ROOT_DIR/python/mcp_helper/requirements-ai.txt"
MODEL_ACTIVATE="$ROOT_DIR/python/hinav4/bin/activate"
MODEL_PYTHON="$ROOT_DIR/python/hinav4/bin/python"
FRONTEND_DIR="$ROOT_DIR/hinav4-frontend"
FRONTEND_NEXT="$FRONTEND_DIR/node_modules/next/dist/bin/next"
PID_FILE="$ROOT_DIR/.hina-app.pid"
MODEL_PID_FILE="$ROOT_DIR/.hina-model-host.pid"
LOG_FILE="$ROOT_DIR/.hina-app.log"

ensure_dependencies() {
  local command_name
  for command_name in python3 node npm sha256sum; do
    if ! command -v "$command_name" >/dev/null 2>&1; then
      printf 'Required command not found: %s\n' "$command_name" >&2
      return 1
    fi
  done

  if [[ ! -f "$MODEL_ACTIVATE" || ! -x "$MODEL_PYTHON" ]]; then
    printf 'Creating Python virtual environment at %s.\n' "$ROOT_DIR/python/hinav4"
    if ! python3 -m venv "$ROOT_DIR/python/hinav4"; then
      printf 'Could not create the virtual environment. Install Python venv support (for example, python3-venv) and try again.\n' >&2
      return 1
    fi
  fi

  local python_stamp="$ROOT_DIR/python/hinav4/.hina-requirements.sha256"
  local python_fingerprint python_version python_state
  python_fingerprint="$(sha256sum "$REQUIREMENTS_FILE" "$AI_REQUIREMENTS_FILE" | sha256sum | awk '{print $1}')"
  python_version="$("$MODEL_PYTHON" --version 2>&1)"
  python_state="$python_fingerprint $python_version"
  if [[ ! -f "$python_stamp" ]] || [[ "$(<"$python_stamp")" != "$python_state" ]]; then
    printf 'Installing Python dependencies from requirements.txt.\n'
    "$MODEL_PYTHON" -m pip install -r "$REQUIREMENTS_FILE"
    printf '%s\n' "$python_state" >"$python_stamp.tmp"
    mv -- "$python_stamp.tmp" "$python_stamp"
  else
    printf 'Python dependencies are up to date.\n'
  fi

  local frontend_stamp="$FRONTEND_DIR/node_modules/.hina-package-lock.sha256"
  local frontend_fingerprint
  frontend_fingerprint="$(sha256sum "$FRONTEND_DIR/package.json" "$FRONTEND_DIR/package-lock.json" | sha256sum | awk '{print $1}')"
  if [[ ! -x "$FRONTEND_NEXT" || ! -f "$frontend_stamp" ]] || [[ "$(<"$frontend_stamp")" != "$frontend_fingerprint" ]]; then
    printf 'Installing frontend dependencies with npm ci.\n'
    (cd "$FRONTEND_DIR" && npm ci)
    printf '%s\n' "$frontend_fingerprint" >"$frontend_stamp.tmp"
    mv -- "$frontend_stamp.tmp" "$frontend_stamp"
  else
    printf 'Frontend dependencies are up to date.\n'
  fi
}

is_app_process() {
  local pid="$1"
  local command_line

  kill -0 "$pid" 2>/dev/null || return 1
  command_line="$(ps -p "$pid" -o args= 2>/dev/null || true)"
  [[ "$command_line" == *"$RUNNER"* ]]
}

is_model_host_process() {
  local pid="$1"
  local command_line executable expected_executable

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

stop_app_process() {
  local pid="$1"
  kill -TERM "$pid"
  for _ in {1..50}; do
    if ! is_app_process "$pid"; then
      return 0
    fi
    sleep 0.2
  done
  return 1
}

stop_model_host_process() {
  local pid="$1"
  kill -INT "$pid"
  for _ in {1..50}; do
    if ! is_model_host_process "$pid"; then
      return 0
    fi
    sleep 0.2
  done

  kill -TERM "$pid"
  for _ in {1..25}; do
    if ! is_model_host_process "$pid"; then
      return 0
    fi
    sleep 0.2
  done
  return 1
}

start_app() {
  local app_pid="" model_pid="" app_started=0 log_start_line=0 model_log_start_line

  ensure_dependencies

  if [[ -f "$PID_FILE" ]]; then
    app_pid="$(<"$PID_FILE")"
    if [[ ! "$app_pid" =~ ^[0-9]+$ ]] || ! is_app_process "$app_pid"; then
      rm -f -- "$PID_FILE"
      app_pid=""
    fi
  fi

  if [[ -z "$app_pid" ]]; then
    if [[ -f "$LOG_FILE" ]]; then
      log_start_line="$(wc -l <"$LOG_FILE")"
    fi
    nohup node "$RUNNER" dev >>"$LOG_FILE" 2>&1 </dev/null &
    app_pid=$!
    app_started=1
    printf '%s\n' "$app_pid" >"$PID_FILE"

    local app_ready=0
    for _ in {1..100}; do
      local new_output
      new_output="$(tail -n "+$((log_start_line + 1))" "$LOG_FILE" 2>/dev/null || true)"
      if grep -q 'Local:.*http' <<<"$new_output"; then
        local url
        url="$(sed -n 's/.*Local: *\(http[^ ]*\).*/\1/p' <<<"$new_output" | tail -n 1)"
        printf 'Web app ready at %s.\n' "$url"
        app_ready=1
        break
      fi
      if ! is_app_process "$app_pid"; then
        rm -f -- "$PID_FILE"
        printf 'Web app failed to start. Recent log output:\n' >&2
        tail -n 20 "$LOG_FILE" >&2 || true
        return 1
      fi
      sleep 0.2
    done
    if (( ! app_ready )); then
      printf 'Web app is still starting (PID %s). Logs: %s\n' "$app_pid" "$LOG_FILE"
    fi
  fi

  if [[ -f "$MODEL_PID_FILE" ]]; then
    model_pid="$(<"$MODEL_PID_FILE")"
    if [[ "$model_pid" =~ ^[0-9]+$ ]] && is_model_host_process "$model_pid"; then
      printf 'Model host is already running (PID %s).\n' "$model_pid"
      return 0
    fi
    rm -f -- "$MODEL_PID_FILE"
    model_pid=""
  fi

  model_pid="$(find_model_host_process || true)"
  if [[ -n "$model_pid" ]]; then
    printf 'Model host is already running (PID %s); leaving it unmanaged.\n' "$model_pid"
    return 0
  fi

  if [[ -f "$LOG_FILE" ]]; then
    model_log_start_line="$(wc -l <"$LOG_FILE")"
  else
    model_log_start_line=0
  fi
  source "$MODEL_ACTIVATE"
  if [[ -z "${HINA_UI_WS:-}" ]]; then
    if [[ -n "${NEXT_PUBLIC_CHAT_WS_URL:-}" ]]; then
      export HINA_UI_WS="$(python -c 'import sys; from urllib.parse import urlsplit, urlunsplit; u = urlsplit(sys.argv[1]); print(urlunsplit((u.scheme, u.netloc, "/agent", u.query, "")))' "$NEXT_PUBLIC_CHAT_WS_URL")"
    else
      local gateway_host="${HINA_GATEWAY_HOST:-127.0.0.1}"
      local gateway_port="${HINA_GATEWAY_PORT:-8787}"
      if [[ "$gateway_host" == "0.0.0.0" || "$gateway_host" == "::" ]]; then
        gateway_host="127.0.0.1"
      fi
      if [[ "$gateway_host" == *:* && "$gateway_host" != \[* ]]; then
        gateway_host="[$gateway_host]"
      fi
      export HINA_UI_WS="ws://$gateway_host:$gateway_port/agent"
    fi
  fi
  local start_dir="$PWD"
  cd "$ROOT_DIR"
  nohup bash -c 'trap - INT; source "$1" && cd "$2" && exec python "$3"' \
    _ "$MODEL_ACTIVATE" "$ROOT_DIR" "$MODEL_HOST" >>"$LOG_FILE" 2>&1 </dev/null &
  model_pid=$!
  cd "$start_dir"
  printf '%s\n' "$model_pid" >"$MODEL_PID_FILE"

  for _ in {1..300}; do
    local model_output
    model_output="$(tail -n "+$((model_log_start_line + 1))" "$LOG_FILE" 2>/dev/null || true)"
    if grep -q 'hina_ui connected to' <<<"$model_output"; then
      printf 'Model host connected to the Hina gateway (PID %s).\n' "$model_pid"
      return 0
    fi
    if ! is_model_host_process "$model_pid"; then
      rm -f -- "$MODEL_PID_FILE"
      if (( app_started )); then
        if stop_app_process "$app_pid"; then
          rm -f -- "$PID_FILE"
        else
          printf 'Web app could not be stopped after model host startup failed (PID %s).\n' "$app_pid" >&2
        fi
      fi
      printf 'Model host failed to start. Recent log output:\n' >&2
      tail -n 30 "$LOG_FILE" >&2 || true
      return 1
    fi
    sleep 0.2
  done

  printf 'Model host is still starting (PID %s). Logs: %s\n' "$model_pid" "$LOG_FILE"
}

stop_app() {
  local stopped=0 failed=0

  if [[ -f "$MODEL_PID_FILE" ]]; then
    local model_pid
    model_pid="$(<"$MODEL_PID_FILE")"
    if [[ "$model_pid" =~ ^[0-9]+$ ]] && is_model_host_process "$model_pid"; then
      if stop_model_host_process "$model_pid"; then
        rm -f -- "$MODEL_PID_FILE"
        printf 'Model host stopped.\n'
        stopped=1
      else
        printf 'Model host did not stop in time (PID %s).\n' "$model_pid" >&2
        failed=1
      fi
    else
      rm -f -- "$MODEL_PID_FILE"
    fi
  fi

  if [[ -f "$PID_FILE" ]]; then
    local app_pid
    app_pid="$(<"$PID_FILE")"
    if [[ "$app_pid" =~ ^[0-9]+$ ]] && is_app_process "$app_pid"; then
      if stop_app_process "$app_pid"; then
        rm -f -- "$PID_FILE"
        printf 'Web app and managed gateway stopped.\n'
        stopped=1
      else
        printf 'Web app did not stop in time (PID %s).\n' "$app_pid" >&2
        failed=1
      fi
    else
      rm -f -- "$PID_FILE"
    fi
  fi

  if (( failed )); then
    return 1
  elif (( ! stopped )); then
    printf 'Hina is not running (no managed process PID files).\n'
  fi
}

case "${1:-}" in
  start) start_app ;;
  stop) stop_app ;;
  *)
    printf 'Usage: %s {start|stop}\n' "$0" >&2
    exit 2
    ;;
esac
