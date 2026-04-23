# Reference

Deep details that shouldn't clutter the main flow files.

## Config schema (canonical)

Path: `~/.config/claude-review-publish-loop/config.json`
Permissions: `0600` (contains a bot token — treat as secret).

```json
{
  "telegram_bot_token": "string — from @BotFather",
  "telegram_bot_username": "string — for display only",
  "telegram_chat_id": "string — numeric, quoted to preserve precision",
  "drive_folder_id": "string",
  "drive_folder_name": "string",
  "publisher_command": "string — slash command like '/publish-to-linkedin' OR 'agent:<subagent_type>' OR ''",
  "last_telegram_offset": 0,
  "pending": [
    {
      "doc_id": "string",
      "doc_url": "string",
      "title": "string",
      "sent_at": "ISO-8601 UTC",
      "telegram_message_id": 0,
      "status": "awaiting_review | approved | published | rejected",
      "approved_at": "ISO-8601 UTC (optional)",
      "published_at": "ISO-8601 UTC (optional)",
      "rejected_at": "ISO-8601 UTC (optional)",
      "last_edit_comment": "string (optional) — user's most recent non-approval reply"
    }
  ]
}
```

## Telegram Bot API — endpoints we use

Base URL: `https://api.telegram.org/bot<TOKEN>`

| Method | Purpose | Key fields |
|---|---|---|
| `GET /getMe` | Validate token, fetch bot `username` | Response: `.result.username`, `.result.id` |
| `POST /sendMessage` | Send text to a chat | `chat_id`, `text`, `parse_mode` (`HTML` or `MarkdownV2`), `disable_web_page_preview` |
| `GET /getUpdates` | Long-poll for incoming messages | `offset` (int), `timeout` (use `0` for non-blocking), `allowed_updates=["message"]` |

**HTML parse mode** supported tags: `<b>`, `<i>`, `<u>`, `<s>`, `<code>`, `<pre>`, `<a href="...">`. All other `<` `>` `&` must be escaped.

**Offset semantics**: pass `offset = last_seen_update_id + 1`. Telegram confirms those updates and won't return them again. If you never advance the offset, you re-read the same updates forever.

**Rate limits**: 30 messages/sec globally, 1 message/sec per chat for outgoing. We're well under; don't worry unless bulk-notifying.

## Google Drive — MIME types & conversion

This skill uses its own Drive API client (`scripts/drive.py`) — stdlib-only Python, loopback OAuth, stored credentials at `~/.config/claude-review-publish-loop/drive.json`. The MCP `mcp__claude_ai_Google_Drive__*` tools are **not used**: they required base64 bodies regardless of mime type, which is blocked by the user's policy. `rclone` was an intermediate implementation but was dropped because its shared default OAuth client hits per-minute rate limits.

- **Preferred upload**: `application/vnd.openxmlformats-officedocument.wordprocessingml.document` (`.docx`) with metadata `mimeType: application/vnd.google-apps.document` → Drive converts on arrival into an editable Google Doc with proper formatting (headings, tables, lists, bold/italic). This is what `drive.py upload` does via `multipart/related` POST to `/upload/drive/v3/files?uploadType=multipart`.
- Folders: `application/vnd.google-apps.folder`; created via `drive.py mkdir <name>` (no content body).
- Reading a doc back after edits: GET `/drive/v3/files/<id>/export?mimeType=text/plain` for plain-text publisher input, or `text/html` if you need formatting preserved. Not yet wrapped as a `drive.py` subcommand — add one if `check.md` needs it.
- `drive.py` refreshes access tokens automatically when the cached one expires. Refresh token + access token are stored in `drive.json` (chmod 600).

## Approval keyword list (final)

```
done, approved, approve, publish, ready, ship, go, lgtm, ok, looks good, complete
```

Emoji-only approvals: 👍 ✅ 🚀 👌 ✔️

Rejections: `reject`, `no`, `cancel`, `stop`, `nope`; emoji ❌ 🛑.

Matching rules:
- Case-insensitive.
- Must be a *full-message match* after trimming punctuation — don't approve on the word "ok" appearing in a longer sentence like "ok so the title needs fixing". A reply-to-message context can override this (explicit reply signals intent).

## HTML escaping (for Telegram `parse_mode=HTML`)

```
&  →  &amp;
<  →  &lt;
>  →  &gt;
```

Do the `&amp;` substitution **first** to avoid double-escaping.

## Publisher dispatch — two shapes

1. **Slash command** — the publisher is a Claude Code skill the user has installed (e.g. `/publish-to-linkedin`). Skills cannot invoke each other directly, so the `check` subcommand emits a `NEXT_ACTION:` block that the surrounding conversation (Claude in the main thread) reads and then runs the slash command as its own next action. The user sees this too and can intervene.

2. **Agent spec** (`agent:<subagent_type>`) — the publisher is a named Agent subtype. `check` invokes it directly via the `Agent` tool. The prompt template:
   ```
   Publish the following reviewed content. The user has already approved it
   through a human-in-the-loop review. Do not re-ask for approval.

   Title: <title>
   Source doc: <doc_url>

   Content:
   ---
   <full doc content>
   ---
   ```

If `publisher_command` is set to something the agent can't interpret as either shape, `check` leaves the item as `approved` and reports the error.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `getMe` returns `{ok:false, error_code:401}` | Bot token wrong or revoked | Rerun `/review-publish-loop setup`; re-issue via @BotFather `/token` |
| `getUpdates` returns empty after user messages bot | User pressed the wrong bot / hasn't pressed Start | Confirm bot username, send `/start` in Telegram |
| Drive `create_file` fails auth | MCP Drive disconnected | Reconnect in Claude Code MCP settings |
| Doc created but shows as raw text, no rich editing | `disableConversionToGoogleType` was set true | Re-create without that flag |
| User says "done" and skill doesn't publish | Multiple items pending → ambiguity guard | Reply to the specific message, or include the title keyword |
| Config has `pending` items that never resolve | Offset never advanced past the "done" message | `check` always advances offset; re-run to unstick |

## Security posture

- **Bot token** is the only secret. Stored in `~/.config/claude-review-publish-loop/config.json` at `0600`.
- The bot can only message and receive messages from chats that have messaged it. It cannot browse other users.
- Anyone who knows the bot username can message the bot, but `check` filters to `chat_id == config.telegram_chat_id` — other senders are ignored.
- If the token leaks: revoke via @BotFather `/revoke`, then re-run `setup`.
