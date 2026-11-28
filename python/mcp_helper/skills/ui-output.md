# Chat output skill

Use `ui_send` for structured chat output. Send complete HTML as an `artifact` with kind `html`, Markdown as kind `markdown`, and code as kind `code`. Reuse the same artifact id to update a preview. Send one final frame with `done=true`; include only the fields needed for the answer.
