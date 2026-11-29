# Hina v4 Practical Feature Checklist

A practical roadmap for improving Hina v4 incrementally without rebuilding features that already work.

## How to Use This Roadmap

The first section records capabilities previously reported; verify each against the current code before changing it.
Unchecked items are proposals, not claims that a feature is missing.

## 1. Capabilities Previously Reported

### Already Present Or Described

- Chat interface with streaming responses.
- Visible tool execution/status updates.
- MCP-based integrations and multiple dedicated MCP servers.
- Web research, website reading and scraping.
- Image search with gallery rendering.
- Music search and playback.
- Persistent music state across refreshes/restarts.
- Music history and recommendation logic using fuzzy matching.
- Memory MCP server.
- UI/UX MCP server for frontend output.
- Artifacts MCP server for file creation/reading, including PDFs and ZIPs.
- GitHub MCP integration.
- Notion MCP integration.
- Split conversation and live-preview workspace.
- Interactive artifact preview (demonstrated with a maths quiz).
- Desktop/tablet/mobile preview controls.
- Expandable/minimized music player.
- Available-tools/capability view.

### Planned Or Not Confirmed

- Skill MCP server and skill discovery.
- Full artifact version history and restore.
- Complete MCP server management dashboard.
- Full conversation management and search.
- Task history and recovery dashboard.
- Full permission/approval center.
- Email and calendar integrations.
- Complete settings and diagnostics screens.

## 2. Priority 1 — Chat And Conversation Features

### Conversation Management

- Rename a conversation.
- Delete a conversation with confirmation.
- Archive a conversation.
- Pin/favorite important conversations.
- Search conversation titles and messages.
- Group history by Today, Yesterday, Previous 7 days, etc.
- Export a conversation as TXT or Markdown.
- Clear the current conversation.
- Copy an individual assistant response.
- Copy code blocks separately.
- Regenerate the last response.
- Edit a previous user message and resubmit.
- Stop generation while Hina is responding.
- Show a clear retry action after an error.
- Preserve scroll position when reading older messages.

### Message Composer And Attachments

- Drag and drop files into chat.
- Attach files through a button.
- Paste images from clipboard.
- Show attachment name and size before sending.
- Remove an attachment before sending.
- Show upload progress and errors.
- Clearly list supported file types and size limits.
- Preserve Enter-to-send and Shift+Enter-new-line.
- Add loading/disabled state while sending.
- Make the composer work well on mobile.
- Check whether voice input already works in v4 before adding it again.

### Message Display

- Consistent Markdown rendering.
- Code blocks with language label and copy button.
- Readable tables on narrow screens.
- Clear clickable links.
- Image, video, file and artifact cards.
- Useful loading, empty and error states.
- Optional response feedback (thumbs up/down).
- Hide raw JSON from normal users by default.

## 3. Priority 1 — Tool Activity And MCP Management

### Tool Activity

- Show friendly tool names rather than internal function names.
- Explain the current action in plain language.
- Show running, completed, failed, cancelled and approval-needed states.
- Show duration when available.
- Group related tool calls into one expandable activity.
- Hide raw arguments and raw tool output by default.
- Add developer details to inspect arguments and results.
- Show useful errors when tools fail.
- Offer Retry only when retrying is safe.
- Allow cancellation where supported.
- Make approval requests clear.
- Never show success before the tool confirms success.

### MCP Server Manager

- List all configured MCP servers.
- Show each server's connection/health status.
- Show tools exposed by each server.
- Show tool descriptions and input parameters.
- Allow connect/disconnect/reconnect where supported.
- Show the last server error.
- Provide basic logs for debugging.
- Show permissions for each server.
- Distinguish direct user-facing tools from internal tools.
- Never display API keys or secrets.

### Skill MCP (Planned)

- List available skills.
- Search skills by name or description.
- Read a skill's instructions.
- Show files/resources belonging to a skill.
- Show the tools a skill expects to use.
- Enable/disable a skill.
- Show skill version and last update.
- Report missing tools or files.
- Treat skill content as untrusted input; it cannot override Hina's
    security rules.
- Ask for approval before a skill performs a sensitive action.

## 4. Priority 1 — Web Research And Image Search

### Web Research

- Show source title and domain, not only a long URL.
- Make each source clickable.
- Put citations near the claims they support.
- Allow opening the original page.
- Show retrieval date/time when available.
- Show how many sources were found.
- Deduplicate repeated URLs and near-identical results.
- Report pages that could not be read.
- Distinguish sourced facts from Hina's analysis or opinion.
- Show uncertainty when sources disagree or evidence is weak.
- Allow expanding the full source list.
- Preserve sources in saved reports.

### Image Search

- Keep the existing gallery and size selector.
- Open clicked images in a full-size lightbox.
- Add previous/next navigation in the lightbox.
- Show each image's source website.
- Add open-original action.
- Add copy-image-link where appropriate.
- Add loading placeholders.
- Add a fallback for broken image URLs.
- Avoid cropping faces unnecessarily.
- Adjust gallery columns to screen width.
- Add show-more/pagination for large result sets.
- Do not imply search images are free for commercial reuse.

## 5. Priority 1 — Artifacts And Live Preview

### Artifact Library

- A screen listing all generated files.
- Show name, format, creation date and file size.
- Search artifacts by name.
- Organize artifacts into folders or projects.
- Preview supported files.
- Download an artifact.
- Rename an artifact.
- Delete with confirmation.
- Duplicate an artifact.
- Show which conversation/task created it.
- Use stable artifact IDs, not model-supplied filesystem paths.
- Show clear errors if file creation fails.
- Clean temporary files safely.

### Useful File Formats

- TXT and Markdown.
- PDF.
- DOCX.
- XLSX.
- CSV.
- ZIP.
- JSON.
- PPTX (only if useful).

Use ordinary code/libraries behind artifact tools. Do not create a separate
AI model for each file format.

### Live Preview

- Keep the existing split chat/preview workspace.
- Allow resizing the preview panel.
- Close and reopen the preview.
- Keep desktop/tablet/mobile modes.
- Show loading while the preview is generated.
- Display preview errors clearly.
- Refresh/reload preview.
- Keep preview/source switch.
- Save generated artifacts.
- Edit an existing artifact without losing its identity.
- Add simple version history.
- Restore a previous version.
- Warn about unsaved changes.
- Provide full-screen preview.
- Run generated code in an isolated preview; do not expose private files,
    API keys or unrestricted backend functions.

## 6. Priority 1 — Finish The Music Experience

You already have music search, playback, persistence, history and
recommendations. These are additions to check for, not things to rebuild.

### Player Controls

- Play/pause.
- Previous/next.
- Seek bar and current time, if supported by the player.
- Volume, if supported.
- Stop.
- Queue view.
- Remove a track from queue.
- Clear queue.
- Shuffle/repeat, if supported.
- Open original playback source.
- Clear loading, playing, paused and error states.

### Player Display

- Expanded player.
- Compact horizontal player.
- Minimized circular/floating player.
- Restore compact or expanded state when selected.
- Never cover composer or important content.
- Keep UI state synchronized with actual playback.
- Keep music accessible when changing conversations.

### Music Library

- Recently played.
- Favorites/liked tracks.
- User-created playlists.
- Search listening history.
- Remove items from history if requested.
- Show artist/track details where available.
- Explain recommendations (e.g. similar to a frequently played artist).
- Dismiss a recommendation.
- Let users control whether listening history is recorded.
- Avoid duplicate recommendations where possible.

## 7. Priority 2 — Memory And Settings

### Memory Management

- Screen to inspect saved memories.
- Search memories.
- Show where each memory came from.
- Correct a memory.
- Delete a memory.
- Clear selected memory categories.
- Show creation/update time.
- Distinguish long-term preferences from temporary context.
- Provide understandable user controls over memory.
- Avoid saving sensitive details without appropriate user direction.

### Settings

- Select among actually configured models/providers.
- Show the currently selected model.
- Show when a provider is unavailable.
- Configure model routing if supported.
- Theme and appearance settings.
- Font size/text density.
- Default image size.
- Music-player preference.
- Keyboard-shortcut reference.
- Connected integrations list.
- Privacy/data controls.
- Safe cache-clearing option.
- User-data export.
- App version/about screen.

Never expose raw API keys in the UI.

## 8. Priority 2 — GitHub, Notion, Email, Calendar, Tasks

### GitHub — Check Existing Tools First

- Repository list and repository selection.
- Browse files.
- Search code.
- View issues.
- View pull requests.
- Read commit history.
- Compare branches/diffs.
- Draft issue and PR descriptions.
- Show code changes before applying.
- Require approval before pushing or merging.

### Notion — Check Existing Tools First

- Search pages.
- Read pages.
- Create pages.
- Update pages.
- Add content.
- Search databases.
- Create database entries if supported.
- Show the actual created page URL.
- Explain permission/API errors clearly.

### Optional Email Integration

- Search email.
- Read a thread.
- Summarize a thread.
- Draft an email.
- Prepare attachments.
- Ask for approval before sending.
- Show confirmation after sending.

### Optional Calendar And Task Integration

- View upcoming events.
- Create an event.
- Check availability.
- Create reminders.
- Create tasks and due dates.
- Mark tasks complete.
- Show overdue tasks.
- Show today's agenda.
- Ask before modifying/cancelling important events.

Add these integrations only if they solve real needs.

## 9. Priority 2 — Task History And Projects

### Task Management

- Show recent tasks.
- Show running, completed and failed tasks.
- Open a task and inspect its steps.
- Show tools used.
- Show duration.
- Show generated artifacts.
- Resume interrupted tasks where safe.
- Retry failed steps where safe.
- Cancel running tasks.
- Prevent repeating external actions after a crash.
- Show tasks waiting for approval.

### Projects

- Create and rename a project.
- Add conversations to a project.
- Attach artifacts to a project.
- Save project notes.
- Show open project tasks.
- Search project content.
- Archive a project.
- Export project data.

## 10. Priority 2 — Reliability, Backup And Security

### Reliability

- Reconnect frontend after WebSocket disconnect.
- Show connection status clearly.
- Recover task state after restart.
- Save completed step results before marking steps complete.
- Distinguish timeout from confirmed failure.
- Prevent duplicate external writes after uncertain failures.
- Add request timeouts.
- Add bounded retries.
- Keep useful logs.
- Add MCP server health checks.
- Stop one failed MCP server from crashing unrelated services.
- Back up the database.
- Test restoring backups.
- Clean temporary artifacts safely.

### Security

- Keep credentials out of source code and frontend bundles.
- Use environment variables or a secrets manager.
- Give each MCP server only the permissions it needs.
- Validate tool arguments.
- Restrict file tools to approved directories.
- Prevent path traversal.
- Confirm before deleting files.
- Confirm before sending email/publishing external content.
- Confirm before risky system commands.
- Isolate generated-code previews.
- Treat web pages and downloaded documents as untrusted data.
- Do not let skill instructions override security rules.
- Allow disconnecting integrations and revoking access.
- Keep an audit history of important actions.

## 11. Priority 3 — Small Quality-Of-Life Improvements

- Command palette for common actions.
- Keyboard shortcuts.
- Optional light theme; keep current dark green theme as default.
- Responsive mobile layout.
- Helpful empty state for new chats.
- Example prompts.
- Notifications for completed downloads/actions.
- Clear errors with retry actions.
- Skeleton loaders for images and artifacts.
- Image lightbox.
- Source previews.
- Conversation and artifact export.
- Optional read-aloud/voice response.
- Basic usage view: requests, tool calls, approximate model usage.
- Log viewer.
- About/version screen.

## 12. What To Build Next — Recommended Order

### Step 1 — Test And Finish Current Features

- Test chat streaming and stop generation.
- Finish conversation rename/delete/search.
- Polish tool activity cards and error handling.
- Test every current MCP server.
- Test broken image URLs and gallery behavior.
- Test music recovery after refresh and restart.
- Test artifact creation and download.
- Test live preview on desktop, tablet and mobile.

### Step 2 — Make Hina Easy To Manage

- MCP server status/health screen.
- Tool list and descriptions.
- Skill list/read/enable screen when Skill MCP is ready.
- Settings screen.
- Memory management screen.
- Task history screen.

### Step 3 — Complete The Workspace

- Artifact library.
- Artifact rename/delete/download.
- Artifact version history.
- Preview resize and full-screen mode.
- Source list and citations.
- Image lightbox.
- Music queue and favorites.

### Step 4 — Add Useful Integrations

- Email, if needed.
- Calendar, if needed.
- Reminders/tasks.
- Expand GitHub and Notion workflows where useful.

### Step 5 — Reliability And Safety

- Restart recovery tests.
- Duplicate-action prevention.
- MCP health checks.
- Backup and restore.
- Permission and approval controls.
- Safe artifact preview.
- Error and log viewer.

## 13. What Not To Prioritize Right Now

Avoid spending time on:
- Complicated multi-agent frameworks when one model loop is enough.
- Autonomous unrestricted access to the whole operating system.
- Self-modifying code.
- Custom distributed databases.
- Kubernetes or microservices just for appearance.
- A marketplace before the basic skill manager works.
- Many integrations that you do not use.
- Complex vector databases before measuring ordinary memory search.
- Fancy animations before basic loading and error states work.
- Rewriting the whole UI when incremental improvements are possible.

A small reliable feature is better than a sophisticated feature that often fails.

## 14. When Hina V4 Feels Complete

A user should be able to:

- Start, search, rename, archive and delete conversations.
- Send text and supported attachments.
- Understand tool activity without seeing raw JSON by default.
- Understand errors and retry safely.
- Research the web and inspect sources.
- Search images and open them in a proper viewer.
- Play music, manage a queue and minimize the player.
- Control music history and recommendations.
- Create, preview, save, find, download and delete artifacts.
- Interact with generated previews.
- Inspect and manage MCP servers.
- Discover and read skills when the skill system is ready.
- Inspect, correct and delete saved memories.
- Use GitHub and Notion integrations reliably.
- Inspect task history and recover interrupted work.
- Control integrations and permissions.
- Use Hina comfortably on desktop and mobile.
- Back up and restore important data.

## 15. Main Rule

Do not measure Hina v4 by how many tools or features it has.

Measure it by whether the existing features work together reliably:

- The model chooses the correct capability.
- The tool receives valid input.
- The action actually completes.
- Results are saved when necessary.
- The UI displays the result correctly.
- The user can inspect, control and recover the operation.

Build the missing everyday product features first. Keep Hina's current identity,
keep the MCP servers that already work, and improve the product incrementally.

Hina should be powerful enough to help, simple enough to use, and predictable
enough to trust.
