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

The goal: upload a real `.docx` so Drive converts it into a native Google Doc with proper formatting (headings, tables, lists, bold) — not raw markdown shown as plain text.

**2a. Convert content to docx locally with pandoc.** Write the draft text to a temp `.md` file and run:

```sh
TMPDIR=$(mktemp -d)
printf '%s' "$CONTENT" > "$TMPDIR/draft.md"
pandoc "$TMPDIR/draft.md" -f gfm -o "$TMPDIR/draft.docx"
```

Use `-f gfm` (GitHub-Flavored Markdown) so tables and task lists render. If the input doesn't look like markdown (no `#`, `*`, `|`, backticks in the first 500 chars), pass `-f markdown` instead — pandoc still produces a clean docx of paragraphs.

If `pandoc` is not installed, fail with: `pandoc is required for docx conversion. Install with: brew install pandoc` — do **not** silently fall back to text/plain (loses formatting).

**2b. Upload the docx via `scripts/drive.py` (streams raw bytes — no base64).**

Preconditions: `~/.config/claude-review-publish-loop/drive.json` must hold `client_id`, `client_secret`, and `refresh_token`. Setup step 3 writes these. Quick sanity check before uploading:

```sh
python3 scripts/drive.py whoami
```

If `whoami` fails with `missing config` or `no refresh_token`, abort with this exact message and do **not** delete the draft:

```
drive.py is not authorized. Re-run /review-publish-loop setup (step 3) to register the OAuth client and complete the browser auth.
```

The MCP tool `mcp__claude_ai_Google_Drive__create_file` is **deprecated for this skill** — it required base64 bodies which the user's policy blocks. Do not fall back to it. Any older instructions mentioning `rclone` are also obsolete.

Upload and convert to a native Google Doc in one call:

```sh
UPLOAD_JSON=$(python3 scripts/drive.py upload \
  "$DRIVE_FOLDER_ID" "$TITLE" "$TMPDIR/draft.docx")
DOC_ID=$(printf '%s' "$UPLOAD_JSON" | jq -r '.id')
DOC_URL=$(printf '%s' "$UPLOAD_JSON" | jq -r '.webViewLink')
```

`drive.py upload` POSTs `multipart/related` to `/upload/drive/v3/files?uploadType=multipart` with metadata `{mimeType: application/vnd.google-apps.document, parents: [folder_id]}` — Drive stores it as a native Google Doc, no post-processing needed. `$DOC_URL` is Drive's returned `webViewLink` (e.g. `https://docs.google.com/document/d/<id>/edit?usp=drivesdk`). You may also build `https://docs.google.com/document/d/${DOC_ID}/edit` if you prefer a cleaner URL — both resolve to the same doc.

Clean up the temp dir: `rm -rf "$TMPDIR"`.

If `drive.py upload` exits non-zero, inspect the stderr:
- `HTTP 401` / `Invalid Credentials` → refresh token was revoked. Tell the user to re-run `python3 scripts/drive.py auth`; do not delete the draft.
- `HTTP 403` with `rateLimitExceeded` → transient. Retry once after 5s, then fail loudly.
- `HTTP 403` with `Google Drive API has not been used` → Drive API disabled on the credentials' project. Link them to the activation URL in the error body; retry after they enable it.
- `HTTP 404` on the folder → `drive_folder_id` in `config.json` is stale; re-run setup step 3e.
- Any other non-zero exit → surface the stderr verbatim.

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
