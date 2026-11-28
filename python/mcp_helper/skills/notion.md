# Notion skill

## Goal
Read or update the user's Notion workspace when the Notion server is connected.

## Required MCP tools
- Use only tools listed by the connected Notion server in the runtime capability manifest.

## Execution steps
1. Find the target page or database using the available Notion search tools.
2. Confirm the returned title and link match the user's request.
3. Make the requested update and summarize the result with its link.

## Output format
Give a short completion summary and the returned Notion link.

## Guards
This skill does not create access to a disabled server. Do not claim an update unless the connected tools confirm it.
