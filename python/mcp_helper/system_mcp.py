"""Sandboxed, read-only local system telemetry MCP server for Arch Linux hosts."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as ServerClass
except ImportError:
    from mcp.server.fastmcp import FastMCP as ServerClass

mcp = ServerClass("System Telemetry")

_SERVICE_NAME_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")


def _run_readonly(args: list[str], *, timeout: int = 6) -> tuple[int, str, str]:
    proc = subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()


def _read_meminfo() -> dict[str, Any]:
    mem_path = Path("/proc/meminfo")
    if not mem_path.is_file():
        return {}
    values: dict[str, int] = {}
    for line in mem_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        parts = rest.strip().split()
        if parts and parts[0].isdigit():
            values[key] = int(parts[0])
    total_kb = values.get("MemTotal", 0)
    avail_kb = values.get("MemAvailable", values.get("MemFree", 0))
    used_kb = max(0, total_kb - avail_kb)
    swap_total_kb = values.get("SwapTotal", 0)
    swap_free_kb = values.get("SwapFree", 0)
    return {
        "total_gb": round(total_kb / (1024 * 1024), 2),
        "available_gb": round(avail_kb / (1024 * 1024), 2),
        "used_gb": round(used_kb / (1024 * 1024), 2),
        "used_percent": round((used_kb / total_kb) * 100, 1) if total_kb else 0.0,
        "swap_total_gb": round(swap_total_kb / (1024 * 1024), 2),
        "swap_used_gb": round(max(0, swap_total_kb - swap_free_kb) / (1024 * 1024), 2),
    }


def _read_uptime_seconds() -> float | None:
    up_path = Path("/proc/uptime")
    if not up_path.is_file():
        return None
    try:
        return float(up_path.read_text(encoding="utf-8").split()[0])
    except (ValueError, IndexError, OSError):
        return None


@mcp.tool()
def get_system_overview() -> str:
    """Return read-only host OS, kernel, CPU load, RAM/swap, uptime, and root disk usage."""
    uname = platform.uname()
    load_avg = [round(x, 2) for x in (os.getloadavg() if hasattr(os, "getloadavg") else [])]
    uptime_sec = _read_uptime_seconds()
    uptime_hrs = round(uptime_sec / 3600, 2) if uptime_sec is not None else None
    mem = _read_meminfo()
    disk = shutil.disk_usage("/")
    disk_info = {
        "total_gb": round(disk.total / (1024**3), 2),
        "used_gb": round(disk.used / (1024**3), 2),
        "free_gb": round(disk.free / (1024**3), 2),
        "used_percent": round((disk.used / disk.total) * 100, 1) if disk.total else 0.0,
    }
    summary = (
        f"Host {uname.node} ({uname.system} {uname.release}, {uname.machine}), "
        f"{os.cpu_count()} CPU cores, load {load_avg}, uptime {uptime_hrs}h, "
        f"RAM {mem.get('used_gb')}/{mem.get('total_gb')} GB ({mem.get('used_percent')}%), "
        f"Disk / {disk_info['used_gb']}/{disk_info['total_gb']} GB ({disk_info['used_percent']}% used)."
    )
    payload = {
        "ok": True,
        "summary": summary,
        "hostname": uname.node,
        "os": f"{uname.system} {uname.release}",
        "arch": uname.machine,
        "cpu_cores": os.cpu_count(),
        "load_average_1m_5m_15m": load_avg,
        "uptime_hours": uptime_hrs,
        "memory": mem,
        "root_disk": disk_info,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool()
def list_processes(sort_by: str = "cpu", limit: int = 15) -> str:
    """List top running processes sorted by CPU or memory usage (read-only)."""
    sort_key = "-pmem" if str(sort_by).strip().lower() in {"mem", "memory", "ram"} else "-pcpu"
    bounded = max(1, min(30, int(limit or 15)))
    rc, out, err = _run_readonly(
        ["ps", "-eo", "pid,user,pcpu,pmem,stat,comm", f"--sort={sort_key}"]
    )
    if rc != 0:
        return json.dumps({"ok": False, "error": err or "ps failed"}, ensure_ascii=False)
    lines = out.splitlines()
    rows = []
    summary_lines = []
    for line in lines[1 : bounded + 1]:
        parts = line.split(None, 5)
        if len(parts) < 6:
            continue
        row = {
            "pid": int(parts[0]) if parts[0].isdigit() else parts[0],
            "user": parts[1],
            "cpu_percent": float(parts[2]) if parts[2].replace(".", "", 1).isdigit() else parts[2],
            "mem_percent": float(parts[3]) if parts[3].replace(".", "", 1).isdigit() else parts[3],
            "stat": parts[4],
            "command": parts[5][:120],
        }
        rows.append(row)
        summary_lines.append(f"PID {row['pid']} {row['command']} (CPU {row['cpu_percent']}%, MEM {row['mem_percent']}%, user {row['user']})")
    summary = f"Top {len(rows)} processes by {sort_key.lstrip('-')}:\n" + "\n".join(summary_lines[:15])
    return json.dumps({"ok": True, "sort_by": sort_key.lstrip("-"), "summary": summary, "processes": rows}, ensure_ascii=False, indent=2)


@mcp.tool()
def get_disk_usage() -> str:
    """Return mounted filesystem disk usage via df -hT (read-only)."""
    rc, out, err = _run_readonly(["df", "-hT", "-x", "tmpfs", "-x", "devtmpfs"])
    if rc != 0:
        return json.dumps({"ok": False, "error": err or "df failed"}, ensure_ascii=False)
    return json.dumps({"ok": True, "summary": out[:4000], "output": out[:6000]}, ensure_ascii=False, indent=2)


@mcp.tool()
def get_service_status(service: str = "") -> str:
    """Inspect systemd service status for a named unit or list active/failed services (read-only)."""
    unit = (service or "").strip()
    if unit:
        if not _SERVICE_NAME_RE.fullmatch(unit):
            raise ValueError("Invalid systemd unit name.")
        rc, out, err = _run_readonly(["systemctl", "status", unit, "--no-pager", "-n", "15"])
        text = (out or err)[:6000]
        return json.dumps(
            {
                "ok": rc in (0, 3),
                "service": unit,
                "exit_code": rc,
                "summary": text[:2000],
                "output": text,
            },
            ensure_ascii=False,
            indent=2,
        )
    rc, out, err = _run_readonly(
        ["systemctl", "list-units", "--type=service", "--state=running,failed", "--no-pager", "--no-legend"]
    )
    if rc != 0:
        return json.dumps({"ok": False, "error": err or "systemctl failed"}, ensure_ascii=False)
    lines = out.splitlines()[:40]
    return json.dumps({"ok": True, "summary": "\n".join(lines[:25]), "services": lines}, ensure_ascii=False, indent=2)


@mcp.tool()
def get_sensors() -> str:
    """Read hardware thermal zones and lm_sensors output (read-only)."""
    zones: list[dict[str, Any]] = []
    thermal_root = Path("/sys/class/thermal")
    if thermal_root.is_dir():
        for zone in sorted(thermal_root.glob("thermal_zone*")):
            try:
                ztype = (zone / "type").read_text(encoding="utf-8").strip()
                raw_temp = (zone / "temp").read_text(encoding="utf-8").strip()
                temp_c = round(int(raw_temp) / 1000.0, 1)
                zones.append({"zone": zone.name, "type": ztype, "temp_c": temp_c})
            except Exception:
                continue
    sensors_out = ""
    if shutil.which("sensors"):
        rc, out, _ = _run_readonly(["sensors"])
        if rc == 0:
            sensors_out = out[:4000]
    zone_str = ", ".join(f"{z['type']}: {z['temp_c']}°C" for z in zones)
    summary = sensors_out[:2500] if sensors_out else (f"Thermal zones: {zone_str}" if zone_str else "No thermal sensors found.")
    return json.dumps(
        {"ok": bool(zones or sensors_out), "summary": summary, "thermal_zones": zones, "sensors_output": sensors_out},
        ensure_ascii=False,
        indent=2,
    )


if __name__ == "__main__":
    mcp.run()