System Telemetry Skill

Goal

Inspect local host telemetry (CPU, RAM, disk usage, running processes, and systemd service status) safely in read-only mode.

Required MCP tools

get_system_overview

list_processes

get_disk_usage

get_service_status

Execution steps

Call get_system_overview for general CPU, RAM, uptime, or host health questions.

Call list_processes when asked about running processes or top CPU/memory consumers.

Call get_disk_usage when asked about mounted filesystems or disk space.

Call get_service_status when asked about systemd services or a specific unit.

Guards

All tools are strictly read-only. Never attempt to restart, stop, or modify system services or files.