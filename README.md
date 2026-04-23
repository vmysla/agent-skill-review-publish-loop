# review-publish-loop

A Claude Code skill that puts content through a human-in-the-loop review before publishing.

Another agent produces a draft → this skill saves it to a Google Doc, pings you on Telegram, and waits. You edit the doc inline in Google Docs, reply "done" on Telegram, and the skill dispatches your configured publisher command with the edited content.

## Install

One command:

```bash
curl -fsSL https://raw.githubusercontent.com/vmysla/agent-skill-review-publish-loop/main/install.sh | bash
```

This clones the skill into `~/.claude/skills/review-publish-loop`. Then, in Claude Code:

```
/review-publish-loop
```

On first run with no config, the skill **auto-starts a guided setup** and asks you:

1. To create a Telegram bot via @BotFather and paste the token back
2. To send your new bot a "hi" so it learns your chat ID
3. Which Google Drive folder to use (creates `Claude Review Queue` by default)
4. Which command publishes approved drafts (e.g. `/publish-to-linkedin`, or `agent:general-purpose`, or `Skip`)

Config ends up at `~/.config/claude-review-publish-loop/config.json` (mode `0600` — the bot token is a secret).

## Dev install

If you want to hack on the skill itself:

```bash
git clone https://github.com/vmysla/agent-skill-review-publish-loop.git
cd agent-skill-review-publish-loop
./install.sh
```

The installer detects it's running inside a checkout and **symlinks** your clone to `~/.claude/skills/review-publish-loop`, so your edits go live immediately.

## Requirements

- `python3` (3.8+) — for the bundled `scripts/drive.py` Google Drive client (stdlib only)
- `pandoc` — converts markdown drafts to `.docx` before upload (`brew install pandoc`)
- `curl` and `jq` — for Telegram Bot API calls and JSON parsing
- A Telegram account
- A Google account + a one-time OAuth client of your own (see setup step 3). The skill does **not** use Claude Code's Google Drive MCP connector, and does **not** depend on `rclone` — both were tried and discarded for the reasons documented in `reference.md`.

## Daily use

**Queue content for review** (either you or another agent in your Claude Code conversation):

```
/review-publish-loop review "Your draft content. Multi-line is fine."
```

Or pass a file path:

```
/review-publish-loop review /path/to/draft.md
```

You get a Telegram message with a link to the Google Doc. Edit the doc, then reply with `done` / 👍 / ✅ / `publish` / `lgtm`.

**Check for approvals and publish:**

```
/review-publish-loop check
```

Or set up auto-polling every 2 minutes:

```
/loop 2m /review-publish-loop check
```

**See pending reviews:**

```
/review-publish-loop status
```

## Publisher command

Set during `setup`. Two shapes:

- **Slash command** (e.g. `/publish-to-linkedin`) — the skill emits a `NEXT_ACTION:` handoff so the surrounding Claude conversation runs that command next with the reviewed content.
- **Agent spec** (e.g. `agent:general-purpose`) — the skill dispatches the Agent tool directly with the reviewed content.
- **Empty** — approved drafts get marked `approved` but nothing auto-publishes. Useful if you just want review tracking.

Change it any time by re-running `/review-publish-loop setup` (existing Telegram / Drive settings are preserved).

## Files

- [install.sh](install.sh) — one-command installer (clone/symlink + dependency check)
- [SKILL.md](SKILL.md) — entrypoint, subcommand routing, auto-setup on first run
- [setup.md](setup.md) — the guided install flow Claude walks you through
- [review.md](review.md) — content → Google Doc → Telegram notification
- [check.md](check.md) — poll Telegram → dispatch publisher
- [reference.md](reference.md) — config schema, Telegram API details, troubleshooting
- [scripts/telegram.sh](scripts/telegram.sh) — Telegram Bot API wrapper (curl + jq)
