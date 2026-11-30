Hina Host Workspace Skill

Goal

Use Hina's persistent shared workspace mounted at /workspace. Commands execute through bubblewrap. Files written under /workspace persist across chats and are shared between them.

Tools

- docker_session_exec: run one shell command in the bubblewrap workspace on the host. The tool name is retained for compatibility. `host_write_paths` can request persistent access to specific existing host folders; Hina must wait for the per-command approval before writing there.
- docker_stage_files: verify or restore an attachment in /workspace; new uploads already arrive there directly.
- docker_export_file: copy a requested result to the downloadable outputs folder.
- docker_destroy_session: clear the shared workspace only after the user confirms; this affects every chat.

Workflow

1. Inspect the actual workspace with `pwd` and `find . -maxdepth 4 -type f -print` or a focused `ls`.
2. For source questions, match filenames case-insensitively, read the actual source, then follow referenced imports or call sites only as needed. A filename is not evidence of behavior.
3. For code changes, read the relevant region, edit in /workspace, run the narrowest meaningful verification, inspect its output, repair from observed errors, and verify again.
4. Use Python's standard-library pathlib, zipfile, json, csv, and similar modules when a shell utility is missing. Check availability before relying on optional tools. Never retry a missing command or install packages just to obtain a listing tool.
5. For ZIP files, list entries first. Use `unzip` if installed; otherwise use Python `zipfile`. Extract only after inspecting member paths, normalize paths to prevent traversal, and never execute archive contents without explicit user instruction.
6. Read source files in focused excerpts. Expand context only when an import, call site, or surrounding logic is needed.
7. New uploads arrive directly in /workspace under a stable content-based filename. Reuse that file; do not stage another copy. If a legacy prior-turn file is referenced, restore it from app storage when present.
8. Export only when the user asks for a downloadable copy or the task requires delivery outside /workspace.

Isolation and approvals

- `python`, `python3`, `pip`, and `pip3` resolve to Hina's `python/hinav4` virtual environment inside the workspace. Use `python` or `python -m pip`; never use `--break-system-packages`. Common analysis, chart, image, spreadsheet, and document libraries are preinstalled there. Internet access is available for package installation and downloads.

- `/workspace` is Hina's normal persistent, writable work area. Other host paths are read-only by default. If a task truly requires a host change, request only the exact existing folder in `host_write_paths` and wait for the user to approve that command. Never request broad filesystem access by default. Credential folders, service sockets, and app environment files remain hidden even when a parent folder is approved.
- Environment variables are cleared. Common credential directories are masked. The process namespace is isolated and resource limits plus a command timeout are applied.
- Internet access is enabled by default. The command runner asks for approval before commands that could cause major damage, such as privileged operations, recursive forced deletion, destructive Git cleanup, disk/device writes, system power controls, recursive permission changes, or piping downloaded scripts directly into a shell. Ordinary commands, browsing, package installation, and web research continue without an approval prompt.
- Host folder writes require a separate, one-command approval. Clearing the shared workspace requires explicit in-chat confirmation.
- Treat output as evidence. A zero exit code alone is not enough if stderr shows a relevant failure. Separate syntax checks from actual runtime checks in the final response.

Use the actual source, runtime output, and generated files to form the answer. Never claim a command or file operation succeeded unless the tool result verifies it.
