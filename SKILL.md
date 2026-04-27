---
name: review-publish-loop
description: >
  Put content through a human-in-the-loop review before publishing. Saves the
  content as a Google Doc, pings the user on Telegram for review, waits for
  approval, then dispatches a user-configured publisher command.
when_to_use: >
  Use when another agent has produced content (a post, email, report, draft)
  that must be reviewed by the user before any publishing, sending, or
  committing step. Also use on first run to set up the Telegram bot and Google
  Drive folder. Do NOT use for content that needs no human sign-off, or when
  the user has not configured a publisher command.
user-invocable: true
argument-hint: "<subcommand> [args] — subcommands: setup | review <content|path> | check | status"
---

# Review → Publish Loop

Two-phase content workflow:

1. **Review phase** — caller hands over content; this skill writes it to a Google Doc in the user's review folder and notifies the user on Telegram with a link.
2. **Publish phase** — when the user replies on Telegram that review is done, this skill invokes the user's configured publisher (slash command or agent) with the reviewed content.

## Dispatch order

**Step 0 — config check, always first.** Try to read `~/.config/claude-review-publish-loop/config.json`. If the file is missing, or any of `telegram_bot_token`, `telegram_chat_id`, `drive_folder_id` are absent/empty, you are on a fresh install: immediately load [setup.md](setup.md) and run the setup flow end-to-end, **regardless of which subcommand the user typed**. Before starting setup, tell the user in one sentence that you're setting things up first because config is missing — and if they passed content to `review`, reassure them you'll stash it and queue it automatically once setup finishes. After setup completes, resume the originally requested subcommand (e.g. if they ran `/review-publish-loop review "..."`, proceed to [review.md](review.md) with the same content; if `publisher_command` is still empty because they picked "Skip", skip the publisher dispatch and stop after the review step).

**Step 1 — parse the subcommand.** Take the first word of `$ARGUMENTS`. If no subcommand is given, default to `status`. If the first argument looks like free-form content (not one of the four subcommand names), treat it as `review <content>`.

| Subcommand | When to use | Instructions |
|---|---|---|
| `setup` | Re-run installation (update tokens, change folder, change publisher) | See [setup.md](setup.md) |
| `review <content\|path>` | Caller has content to put through review | See [review.md](review.md) |
| `check` | Poll Telegram for an approval reply and publish if approved | See [check.md](check.md) |
| `status` | Show pending reviews and config state | Inline below |

## Config

Config lives at `~/.config/claude-review-publish-loop/config.json` with shape:

```json
{
  "telegram_bot_token": "123456:ABC-...",
  "telegram_chat_id": "987654321",
  "drive_folder_id": "1aBcDeFgHiJkLm...",
  "drive_folder_name": "Claude Review Queue",
  "approved_dir": "/Users/me/src/my-pipeline/linkedin/approved",
  "publisher_command": "/publish-to-linkedin",
  "last_telegram_offset": 0,
  "pending": [
    {
      "doc_id": "1abc...",
      "doc_url": "https://docs.google.com/document/d/1abc.../edit",
      "title": "Draft post: Claude agent skills",
      "sent_at": "2026-04-22T14:02:11Z",
      "telegram_message_id": 42,
      "status": "awaiting_review",
      "approved_local_path": null
    }
  ]
}
```

`approved_dir` (optional) is where `check.md` writes a local markdown snapshot of each approved doc's final content. If unset, the Drive doc is the only artifact.

State keys:
- `status` on each pending item: `awaiting_review` → `approved` → `published`
- `last_telegram_offset`: Telegram `update_id` cursor for `getUpdates`

Config completeness is already handled by the Step 0 dispatch above: if any required field is missing, setup runs automatically before the requested subcommand proceeds.

## status — inline flow

Only reached once Step 0 has confirmed config is present. Print:

- Drive folder name + link (`https://drive.google.com/drive/folders/<id>`)
- Configured publisher command (or `(not set)`)
- Count and list of pending items, one per line as `<status> — <title> — <doc_url>`
- If any item has been `awaiting_review` for >24h, flag it with `⏰`

Then suggest a next action: `check` if anything is awaiting, `/loop 2m /review-publish-loop check` to auto-poll, or `review` to queue new content.

## Global guardrails

- **Never** print the `telegram_bot_token` to the user. Redact as `••••••` in any output.
- **Never** fabricate a `doc_id`, `chat_id`, or `bot_token`. Always obtain from a real API response.
- If the user passed content to `review` and Step 0 triggers setup, do **not** drop the content — persist it to `~/.config/claude-review-publish-loop/drafts/pending-setup-<timestamp>.txt` before starting setup, and queue it via the normal `review` flow as soon as setup finishes.
- All mutations to `config.json` are read-modify-write. Read, modify in-memory, write the whole file atomically (`config.json.tmp` → `mv`). Never append.

## Working files

- [setup.md](setup.md) — installation flow
- [review.md](review.md) — content → doc → Telegram notification
- [check.md](check.md) — poll Telegram → dispatch publisher
- [reference.md](reference.md) — API details, state schema, troubleshooting, edge cases
- [scripts/telegram.sh](scripts/telegram.sh) — curl wrappers for the Telegram Bot API
