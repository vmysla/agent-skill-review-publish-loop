# Setup — first-time installation

Walk the user through these four steps in order. Each step writes a portion of the config and is idempotent — if that section is already valid, confirm and skip.

Config path: `~/.config/claude-review-publish-loop/config.json`

## 0. Prepare config directory

```bash
mkdir -p ~/.config/claude-review-publish-loop
chmod 700 ~/.config/claude-review-publish-loop
```

If a config file already exists, read it first so later writes preserve existing fields. If it doesn't exist, start with `{}`.

## 1. Create the Telegram bot

Tell the user, verbatim:

> I'll walk you through creating a Telegram bot. This is a one-time setup.
>
> 1. Open Telegram and start a chat with **@BotFather** (https://t.me/BotFather).
> 2. Send `/newbot`.
> 3. Give it a display name (e.g. `Claude Review Bot`).
> 4. Give it a username ending in `bot` (e.g. `vlads_claude_review_bot`).
> 5. BotFather will reply with an HTTP API token that looks like `123456789:ABCdefGhIJKlmNoPQRstuVWxyz`.
> 6. Paste that token back to me.

Use `AskUserQuestion` only if the user seems stuck; otherwise just wait for the token in the next message.

When the user provides the token:

- Validate it by calling `https://api.telegram.org/bot<TOKEN>/getMe` (via `scripts/telegram.sh get_me <TOKEN>`). The response must have `ok: true` and include a bot username.
- If invalid, report the error and ask them to re-check the token from BotFather.
- If valid, save to config as `telegram_bot_token` and print `Bot @<username> verified`. Remember: redact the token in any echoed output.

## 2. Capture the user's chat ID

Tell the user:

> Now open a direct chat with your new bot (search for its username in Telegram and press **Start**). Send any message to it — `hi` is fine. Then tell me when you've done that.

When they confirm they sent a message, call `scripts/telegram.sh get_updates <TOKEN>` to pull updates. Look for an update of type `message` whose `chat.type` is `private`. Extract `chat.id`.

Edge cases:
- Multiple chats in the updates: prefer the one whose `from.username` or `from.first_name` looks like the current user. If ambiguous, use `AskUserQuestion` with up to 4 options showing each candidate's first/last name.
- No updates: tell the user the bot hasn't received their message — to retry sending `hi` in Telegram, then ask them to tell you to continue.
- `getUpdates` returning an empty list after the user claims to have sent a message, twice in a row: tell them to re-check they pressed Start and that they're messaging the correct bot username.

Save `telegram_chat_id` to config. Advance `last_telegram_offset` to `max(update_id) + 1` across all updates seen so far, so we don't re-process the setup "hi" as an approval later.

Send a test message: `scripts/telegram.sh send_message <TOKEN> <CHAT_ID> "✅ Claude Review Bot is connected. You'll get review requests here."`. If it fails, surface the error; otherwise confirm to the user.

## 3. Create the Google Drive folder

Use the MCP Google Drive tools (`mcp__claude_ai_Google_Drive__*`) — the user is already authenticated via claude.ai.

1. Ask the user (via `AskUserQuestion` with a default) what to name the folder. Default: `Claude Review Queue`. Allow custom.
2. Check whether a folder with that name already exists at the Drive root:
   ```
   mcp__claude_ai_Google_Drive__search_files with query:
     mimeType = 'application/vnd.google-apps.folder' and name = '<NAME>' and trashed = false
   ```
   - If exactly one match: reuse it. Save its `id` as `drive_folder_id` and name as `drive_folder_name`.
   - If multiple matches: ask the user which one via `AskUserQuestion` (show the last-modified date so they can tell them apart), or offer "create a new one".
   - If zero matches: create it via `mcp__claude_ai_Google_Drive__create_file` with `mimeType: 'application/vnd.google-apps.folder'` and `title: <NAME>` (no `parentId` → root). Save the returned file's `id`.
3. Confirm to the user:
   > Folder ready: <NAME> → https://drive.google.com/drive/folders/<id>

If the MCP Drive call fails with an auth error, stop and tell the user they need to connect Google Drive in Claude Code MCP settings. Do not fall back to a non-MCP auth flow silently.

## 4. Configure the publisher

Ask the user, via `AskUserQuestion`:

> Which command should run to publish an approved doc?

Options to present (first three as concrete choices, always offer "Other" via the tool's built-in):
- `/publish-to-linkedin` — *(if the user has this skill, approved docs get posted to LinkedIn)*
- `/publish-to-blog`
- `Skip — configure later`

If the user picks "Skip", leave `publisher_command` as an empty string but let them continue; the `check` subcommand will refuse to publish until they set one (either by re-running `setup` or editing `~/.config/claude-review-publish-loop/config.json`). If set, the publisher receives the full doc text as its argument and is expected to handle posting.

## 5. Final check

Print a compact summary the user can verify:

```
✅ Setup complete
  Telegram bot:     @<username>  (••••••)
  Chat ID:          <chat_id>
  Drive folder:     <folder_name>  →  <folder_url>
  Publisher:        <publisher_command or "(not set — run setup again to configure)">

Try it:
  /review-publish-loop review "Short test content to review"
```

Mark `setup` done. Do not leave any pending reviews in place from prior runs — this command should not wipe them, but it should surface them: if `pending` has items, list them with one line each so the user isn't surprised later.
