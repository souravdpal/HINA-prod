# GitHub skill

## Goal
Inspect or update the requested repository when the GitHub server is connected.

## Required MCP tools
- Use only tools listed by the connected GitHub server in the runtime capability manifest.

## Execution steps
1. Identify the repository and relevant issue or pull request from search results.
2. Read current state before editing.
3. Make only the requested change and summarize affected records or files.

## Output format
Include a concise summary and links returned by GitHub.

## Guards
This skill does not create access to a disabled server. Do not claim a change unless the connected tools confirm it.
