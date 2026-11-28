# Conversation memory skill

## Goal
Find prior conversation details when asked and save only durable facts the user clearly asks Hina to remember.

## Required MCP tools
- `search_past_chats`
- `search_saved_memories`
- `save_memory_note`

## Execution steps
1. For a memory question, search with two or three distinct topic keywords.
2. Check the matching conversation date and surrounding context before answering.
3. For an explicit remember request, save the short fact with useful tags.

## Output format
Give the matching date and a concise explanation. Say when no reliable match is found.

## Guards
Do not save passwords, API keys, financial credentials, or sensitive personal details. Do not save one-time requests or infer durable preferences from one task.
