# Conversation memory skill

## Goal
Always find the best matching prior conversations and saved memories when the user refers to past chats, earlier files, preferences, or decisions, and save durable facts when asked.

## Required MCP tools
- `search_past_chats`
- `search_saved_memories`
- `save_memory_note`

## Execution steps
1. Whenever a request could benefit from prior context, preferences, or earlier turns, call **both** `search_saved_memories` and `search_past_chats` using 2–3 clean topic keywords (omit filler words like "remember", "what did", or "tell me").
2. If the first search returns no useful hits, try a broader keyword or alternate term (such as a filename, project name, or main noun).
3. Check the matching conversation date and surrounding context before answering.
4. For an explicit remember request or clearly stated durable preference, call `save_memory_note` with concise, descriptive tags.

## Output format
Give the matching date and a concise explanation grounded in the retrieved memory or chat turn. Say when no reliable match is found.

## Guards
Do not save passwords, API keys, financial credentials, or sensitive personal details. Do not save one-time requests or infer durable preferences from one task.