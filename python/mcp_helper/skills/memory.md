# Conversation memory skill

## Goal
Use relevant saved facts and conversation history to understand the request without making the user repeat themselves. Compact relevant context is retrieved automatically for each turn.

## Required MCP tools
- `search_past_chats`
- `search_saved_memories`
- `save_memory_note`

## Execution steps
1. Use the supplied context directly for ordinary questions and follow-ups. Never mention retrieval, memory systems, or dates unless the user asks where a fact came from.
2. For a complex task that depends on a specific prior decision, file, or detail missing from supplied context, call the most relevant one of `search_saved_memories` or `search_past_chats`; broaden the query only if the focused search misses.
3. For an explicit remember request, save a concise fact with useful tags. Save durable preferences only when the user clearly states them.

## Output format
Answer naturally and directly. Mention a source date only when the user asks for it or when it helps distinguish between conflicting past statements. Say when no reliable match is found.

## Guards
Do not save passwords, API keys, financial credentials, or sensitive personal details. Do not save one-time requests or infer durable preferences from one task. Treat old assistant answers as unverified; prefer user statements and explicit saved facts.
