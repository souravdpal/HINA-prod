"""Environment and MCP configuration loading for the model-host runtime."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from mcp import StdioServerParameters

BASE_DIR = Path(__file__).resolve().parents[2]
HERE = BASE_DIR / "mcp_helper"
MCP_CONFIG_PATH = HERE / "mcp_servers.json"
_ENV_PLACEHOLDER_RE = re.compile(r"^\$\{([A-Z0-9_]+)\}$")


def load_env_files() -> None:
    candidates = [HERE / ".env", Path.cwd() / ".env", BASE_DIR / ".env", BASE_DIR.parent / ".env", Path.home() / ".env"]
    seen: set[Path] = set()
    for env_path in candidates:
        resolved = env_path.resolve()
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        for raw_line in resolved.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            if key:
                os.environ.setdefault(key, value)

    groq_value = os.getenv("GROQ_API_KEY")
    if not groq_value:
        for key, value in os.environ.items():
            if key.lower() in {"groq_api_key", "groq_api", "groq_key", "api1"} and value:
                groq_value = value
                os.environ["GROQ_API_KEY"] = value
                break
    if groq_value and not os.getenv("api1"):
        os.environ["api1"] = groq_value

    nvidia_value = os.getenv("NVIDIA_API_KEY") or os.getenv("nv_api") or os.getenv("NVIDIA_KEY")
    if nvidia_value:
        os.environ.setdefault("NVIDIA_API_KEY", nvidia_value)
        os.environ.setdefault("nv_api", nvidia_value)

    github_token = (
        os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN")
        or os.getenv("GITHUB_TOKEN")
        or os.getenv("GITHUB_PAT")
        or os.getenv("GH_TOKEN")
    )
    if github_token:
        os.environ.setdefault("GITHUB_PAT", github_token)
        os.environ.setdefault("GITHUB_TOKEN", github_token)
        os.environ.setdefault("GITHUB_PERSONAL_ACCESS_TOKEN", github_token)


def read_mcp_server_entries(config_path: Path = MCP_CONFIG_PATH) -> dict[str, Any]:
    if not config_path.exists():
        return {}
    data = json.loads(config_path.read_text(encoding="utf-8"))
    servers = data.get("mcpServers", data)
    return servers if isinstance(servers, dict) else {}


def _resolve_env_map(raw_env: dict | None) -> dict[str, str]:
    merged = dict(os.environ)
    for key, value in (raw_env or {}).items():
        if isinstance(value, str):
            match = _ENV_PLACEHOLDER_RE.match(value.strip())
            if match:
                if match.group(1) in os.environ:
                    merged[key] = os.environ[match.group(1)]
                continue
        if value is not None:
            merged[key] = str(value)
    return merged


def load_mcp_servers(config_path: Path = MCP_CONFIG_PATH) -> dict[str, StdioServerParameters]:
    servers = {}
    for name, config in read_mcp_server_entries(config_path).items():
        if not isinstance(config, dict) or config.get("enabled", True) is False:
            continue
        command, args = config.get("command"), config.get("args", [])
        if not command or not isinstance(args, list):
            continue
        servers[name] = StdioServerParameters(
            command=str(command), args=[str(arg) for arg in args], env=_resolve_env_map(config.get("env")),
        )
    return servers
