# Docker Sandbox skill

## Goal
Test and verify generated scripts, apps, or code inside a fresh, network-isolated Docker container and destroy the container immediately after execution.

## Required MCP tools
- `docker_run_test`

## Execution steps
1. Ensure the target file exists in outputs or pass inline file contents in `files`.
2. Call `docker_run_test(command=..., filename=..., files=..., image=...)` with a focused verification command (syntax check, unit test, HTTP smoke test, or script execution).
3. Inspect `exit_code`, `stdout`, and `stderr`. Confirm `container_destroyed` is true.
4. Report the exact test output and pass/fail status clearly.

## Output format
Summarize the command tested, exit code, key stdout/stderr output, and confirm the ephemeral container was removed.

## Guards
Never claim tests passed unless `exit_code == 0`. Containers run with `--network=none` and strict memory/CPU limits and are always destroyed after the run.
