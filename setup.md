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

Drive access goes through a tiny self-hosted client at `scripts/drive.py` (stdlib-only Python). The MCP `mcp__claude_ai_Google_Drive__*` tools are **deprecated for this skill** — they required base64 bodies which the user's policy blocks. Any earlier mention of `rclone` is also obsolete: that was an intermediate step, replaced because its shared OAuth client rate-limited.

**3a. Register an OAuth client under the user's Google account (one-time).**

Walk them through this in the browser — Google won't let us automate it:

1. Go to https://console.cloud.google.com/ → create (or pick) a project, e.g. `claude-review-loop`.
2. APIs & Services → Library → enable **Google Drive API**.
3. APIs & Services → OAuth consent screen → **External** → add the user's Gmail as a **Test user**. (No verification needed for single-user testing mode.)
4. APIs & Services → Credentials → Create Credentials → **OAuth client ID** → Application type: **Desktop app** → name `claude-review-loop`.
5. Copy the **Client ID** and **Client secret**.

Do **not** reuse a client from another project unless its consent screen already lists the user as a test user and Drive API is enabled on that project.

**3b. Store the credentials.**

```bash
mkdir -p ~/.config/claude-review-publish-loop
umask 077
cat > ~/.config/claude-review-publish-loop/drive.json <<EOF
{
  "client_id": "${CLIENT_ID}",
  "client_secret": "${CLIENT_SECRET}"
}
EOF
chmod 600 ~/.config/claude-review-publish-loop/drive.json
```

**3c. Run the one-time OAuth bootstrap.**

```bash
python3 "$(dirname "$0")/scripts/drive.py" auth
```

This opens a browser for the loopback OAuth flow. The user signs in, Google redirects to `http://127.0.0.1:<port>/`, the script exchanges the code for a `refresh_token` and writes it back into `drive.json`. Expected stdout: `{"ok": true, "authorized_as": "<email>"}`.

Common failures:
- `access_denied` → the signed-in account isn't on the test-users list. Have the user add it on the consent screen and retry.
- `Google Drive API has not been used in project ... or it is disabled` → enable the Drive API on the credentials' project, wait ~1 min, retry. The refresh_token may already be saved; no re-auth needed.

**3d. Pick the folder name.** Ask via `AskUserQuestion` with default `Claude Review Queue`.

**3e. Find or create the folder at the Drive root.**

```bash
NAME="<chosen name>"
FOLDER_ID=$(python3 scripts/drive.py find-folder "$NAME" | jq -r '.[0].id // empty')

if [ -z "$FOLDER_ID" ]; then
  FOLDER_ID=$(python3 scripts/drive.py mkdir "$NAME" | jq -r '.id')
fi

[ -n "$FOLDER_ID" ] || { echo "Failed to resolve folder ID"; exit 1; }
```

Edge case — multiple folders with the same name at the root: `find-folder` returns the full array. Use `AskUserQuestion` with each candidate's `modifiedTime` + `id` so the user can pick one; offer "create a new one" as a fallback.

**3f. Confirm and save.**

Save `FOLDER_ID` as `drive_folder_id` and `NAME` as `drive_folder_name` in `config.json`, then tell the user:

> Folder ready: `<NAME>` → `https://drive.google.com/drive/folders/<id>`

## 4. Configure the approved-snapshot directory

Ask the user, via `AskUserQuestion`:

> Where should approved reviews be saved locally? (Enter a path, or Skip to keep the Drive doc as the only artifact.)

Rationale: when a review is approved, `check.md` exports the reviewer's final edited text from Google Docs and writes it as a markdown file with frontmatter into this directory. Downstream skills / humans pick up from there — e.g. a `/publish-to-linkedin` skill can watch `<repo>/linkedin/approved/` for new files.

Options:
- A path under the current project (e.g. `<cwd>/linkedin/approved/` if a `linkedin/` directory already exists — detect and suggest).
- `~/Documents/claude-approved/`
- `Skip — no local snapshot`

Save the chosen absolute path as `approved_dir` in `config.json`. If Skip, leave `approved_dir` as an empty string. Create the directory up-front if it doesn't exist (so the first approval doesn't fail).

## 5. Configure the publisher

Ask the user, via `AskUserQuestion`:

> Which command should run to publish an approved doc?

Options to present (first three as concrete choices, always offer "Other" via the tool's built-in):
- `/publish-to-linkedin` — *(if the user has this skill, approved docs get posted to LinkedIn)*
- `/publish-to-blog`
- `Skip — configure later`

If the user picks "Skip", leave `publisher_command` as an empty string but let them continue; the `check` subcommand will still snapshot approved content to `approved_dir` (if set), but won't dispatch anything. You can set one later by re-running `setup` or editing `~/.config/claude-review-publish-loop/config.json`. If set, the publisher receives the full doc text (or the snapshot path) as its argument and is expected to handle posting.

## 6. Final check

Print a compact summary the user can verify:

```
✅ Setup complete
  Telegram bot:     @<username>  (••••••)
  Chat ID:          <chat_id>
  Drive folder:     <folder_name>  →  <folder_url>
  Approved dir:     <approved_dir or "(not set — Drive doc is the only artifact)">
  Publisher:        <publisher_command or "(not set — run setup again to configure)">

Try it:
  /review-publish-loop review "Short test content to review"
```

Mark `setup` done. Do not leave any pending reviews in place from prior runs — this command should not wipe them, but it should surface them: if `pending` has items, list them with one line each so the user isn't surprised later.
