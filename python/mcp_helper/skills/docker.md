Docker 24/7 Workplace Skill

Goal

Use Hina's always-on 24/7 Docker workplace container (hina-workplace, /workspace) to inspect, edit, test, and export code files with minimal token usage using targeted Linux CLI commands.

Required MCP tools

docker_stage_files

docker_session_exec

docker_export_file

docker_switch_distro

docker_destroy_session

docker_run_test

Token-Saving Linux Workflows (Do NOT cat whole large files)

Locate & slice instead of dumping full files:

List files & sizes: ls -lh /workspace && wc -l /workspace/*.py 2>/dev/null

Search exact lines: grep -n "pattern" /workspace/file.py

Read only a line range: sed -n '1,40p' /workspace/file.py or nl -ba /workspace/file.py | sed -n '25,60p'

Targeted in-place edits & heredocs:

Single-line / regex fix: sed -i 's/old_expr/new_expr/g' /workspace/file.py

Delete or insert lines: sed -i '42d' /workspace/file.py

Multi-line block or new file via heredoc (EOF):
cat << 'EOF' > /workspace/app.py (or python3 - << 'EOF' for AST/scripted edits)

Chain verification in one call:

python3 -m py_compile /workspace/file.py && python3 /workspace/file.py

bash -n /workspace/script.sh && bash /workspace/script.sh

For a POSIX shell script, use `sh -n /workspace/script.sh` and invoke it as `sh /workspace/script.sh`; for Bash, use `bash -n /workspace/script.sh` and `bash /workspace/script.sh`. Do not require executable permission or run a script by its path. Read the script first, and run only a dry-run or explicit self-test when normal execution could change system state.

Export finished files back to the user:

Always call docker_export_file(container_path="/workspace/<filename>") after fixing/creating a file so the user gets a downloadable /api/outputs/... link.

Reset workspace only when cluttered/broken:

Call docker_destroy_session only when /workspace needs a clean slate; otherwise keep hina-workplace running 24/7.

Guards

Every current user attachment is copied once from outputs/ into `/workspace/<same filename>` before planning; the original remains in outputs/. The exact current filenames are included in the request. Do not call docker_stage_files again for those files, and do not infer paths from older workspace contents.

For source files and archive members, work directly through `docker_session_exec`. Confirm names with `ls`/`find`, locate the requested function or error with `rg -n`/`grep -n`, and inspect only the needed line range with `sed -n`. For ZIPs, list with `unzip -l`, extract into a known workspace directory, then inspect confirmed members. Do not send `/workspace` paths or archive member names to `read_any_file`; that tool only reads host-side outputs/uploads. Use document readers only for the original uploaded PDF/Office document when necessary.

Containers run with --network bridge (unless HINA_DOCKER_NETWORK=none), --memory 512m, --cpus 1, --pids-limit 128.

Never claim a fix works unless exit_code == 0 in docker_session_exec.

Never create fake/stub binaries (e.g. echo 'Mock pacman') to bypass dependency checks. If a script targets Arch Linux (pacman, pacman-key), call docker_switch_distro(distro='arch').
