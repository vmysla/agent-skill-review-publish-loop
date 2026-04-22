# Review — stage content for human review

Called as `/review-publish-loop review <content-or-path>`. The argument is either:
- A file path (absolute, or relative to the current working directory) whose contents are the draft.
- Inline content (possibly long, possibly multi-line) — treat the entire remainder of `$ARGUMENTS` as the draft text.

Decide which: if the argument is a single line, no spaces, and resolves to a readable file, treat as path. Otherwise treat as inline.

## Preconditions

SKILL.md Step 0 has already verified config exists and auto-run setup if it didn't. Load `~/.config/claude-review-publish-loop/config.json` now — it will have `telegram_bot_token`, `telegram_chat_id`, `drive_folder_id`, and possibly `publisher_command`. Also check `~/.config/claude-review-publish-loop/drafts/` for any `pending-setup-*.txt` files (content stashed while setup was running): process each of those as an inline review in addition to the current invocation's content.

## Steps

### 1. Pick a title

- If the first non-empty line of the content starts with `# `, strip the `#` and use as title.
- Else if the first non-empty line is ≤80 chars, use it.
- Else synthesize a title from the first ~8 words of the content, appended with the current UTC date.

Always prefix the title with `[Review] ` so the user can tell review docs apart in Drive.

### 2. Create the Google Doc

Use `mcp__claude_ai_Google_Drive__create_file`:
- `title`: the title from step 1
- `mimeType`: `text/plain`  *(Drive auto-converts to `application/vnd.google-apps.document`; see reference.md if you need to disable conversion)*
- `content`: the draft text, base64-encoded
- `parentId`: `drive_folder_id` from config

Encode the body with `base64` (macOS/BSD: `base64` with no flags wraps; use `base64 | tr -d '\n'`).

Capture the returned file's `id` and build the doc URL:
`https://docs.google.com/document/d/<id>/edit`

If the create call fails:
- Auth error → tell user to reconnect Google Drive MCP; do not delete the draft.
- Quota / transient → retry once after 3s, then fail loudly.

### 3. Send the Telegram notification

Compose a message with formatting and emoji. Use Telegram's `parse_mode=HTML` (simpler escaping than Markdown):

```
📝 <b>Review request</b>

<b>Title:</b> <TITLE>
<b>Length:</b> <N> words · <N> chars

Open the doc, make edits inline, then reply here with <b>done</b> (or 👍 / ✅ / "publish") when ready.

🔗 <a href="<DOC_URL>">Open in Google Docs</a>
```

HTML-escape the title before substitution (`<` → `&lt;`, `>` → `&gt;`, `&` → `&amp;`).

Send via `scripts/telegram.sh send_message <TOKEN> <CHAT_ID> "<MESSAGE>" HTML`. Capture the returned `message_id`.

### 4. Persist the pending review

Append to `config.pending`:

```json
{
  "doc_id": "<id>",
  "doc_url": "<url>",
  "title": "<title without [Review] prefix>",
  "sent_at": "<ISO-8601 UTC, e.g. 2026-04-22T14:02:11Z>",
  "telegram_message_id": <msg_id>,
  "status": "awaiting_review"
}
```

Write the config back atomically: write to `config.json.tmp`, then `mv` onto `config.json`.

### 5. Report to the caller

Print a short, structured response:

```
📨 Queued for review
  Title:     <title>
  Doc:       <doc_url>
  Telegram:  sent to chat <chat_id>

To check for approval:
  /review-publish-loop check

Or poll automatically every 2 minutes:
  /loop 2m /review-publish-loop check
```

That's the end of the review flow — do not wait or poll synchronously here. The skill exits and the user comes back via `check` (or the `/loop`).

## Edge cases

- **Empty content**: refuse; print `Nothing to review — content is empty.`
- **Content > 1 MB**: truncate at 1 MB for the doc body, note the truncation in the Telegram message (`⚠️ Truncated at 1 MB; original stored in …`), and save the full content to `~/.config/claude-review-publish-loop/drafts/<doc_id>.txt` for recovery.
- **Duplicate titles**: don't block — Drive handles duplicates fine. The `doc_id` is the real identity.
- **Same content queued twice in a row** (same first 500 chars as a still-`awaiting_review` item): ask the user via `AskUserQuestion` whether to create a second copy, replace the previous draft (overwrite the existing doc's content), or cancel.
