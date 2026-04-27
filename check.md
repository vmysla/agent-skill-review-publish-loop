# Check — poll Telegram, publish approved drafts

Called as `/review-publish-loop check`. Safe to run repeatedly; safe to run when nothing is pending.

## Preconditions

SKILL.md Step 0 has already verified config exists and auto-run setup if it didn't. Just load the config and proceed.

## Steps

### 1. Short-circuit when nothing is pending

If `config.pending` is empty **and** no items in the last run are awaiting publish, exit with:

```
Nothing pending. Queue content with /review-publish-loop review <...>
```

Still poll `getUpdates` anyway to advance `last_telegram_offset` past any stray messages — that keeps future runs fast.

### 2. Poll Telegram for new messages

Call `scripts/telegram.sh get_updates <TOKEN> <OFFSET>`, where `<OFFSET>` is `config.last_telegram_offset`. Parse the JSON response.

For each update:
- Skip anything that isn't a `message` from the configured `chat_id`.
- Record `update_id`; we'll advance the offset past the max at the end.
- Extract `text` (if any), `message_id`, `reply_to_message.message_id` (if it's a reply), and `date`.

If Telegram returns an error (e.g. 401 invalid token, 409 conflict): surface to user and do not wipe state.

### 3. Match messages to pending reviews

For each pending item with `status == "awaiting_review"`:

Look for an approving message, in priority order:

1. **Reply match**: an update whose `reply_to_message.message_id == item.telegram_message_id` — any such reply counts as a response.
2. **Keyword match** after `item.sent_at`: a message whose text, lowercased and stripped, matches any of:
   - `done`, `approved`, `approve`, `publish`, `ready`, `ship`, `go`, `lgtm`, `ok`, `looks good`, `complete`
   - A lone emoji in `{👍, ✅, 🚀, 👌, ✔️}`
3. **Rejection match**: text matching `reject`, `no`, `cancel`, `stop`, `nope`, or `❌` / `🛑`. Mark that item's `status` as `rejected`. Do not publish.
4. **Edit request**: anything else that's a reply to the review message (non-approval, non-rejection). Leave as `awaiting_review` but remember the user's comment — include it in the status output so the user sees we noticed.

If the user has only one pending item, keyword matches anywhere in the polling window apply to that item. If there are multiple pending items, **require** a reply match (or an explicit mention like the doc title / first 20 chars) to disambiguate — otherwise leave the item `awaiting_review` and print an ambiguity warning.

### 4. For each approved item, snapshot then dispatch

For items whose status just flipped to `approved`:

1. Read the current doc content back from Drive:
   ```sh
   CONTENT=$(python3 scripts/drive.py export "$DOC_ID" text/plain)
   ```
   (This returns the possibly-edited text — not the original content we sent.) Use `text/html` instead of `text/plain` if the publisher needs formatting preserved. If the export call fails, log the error and leave the item `approved` — do not publish stale content.

2. **Snapshot the approved content to `approved_dir` (if configured).** This gives downstream skills / humans a durable local copy of the reviewer's final version, independent of Drive.

   If `config.approved_dir` is set and non-empty:
   - Ensure the directory exists: `mkdir -p "$approved_dir"`.
   - Derive a filename: `<YYYY-MM-DD>-<HHMM>-<slug>.md`, where timestamp is the approval time (UTC) and slug is the title lowercased, non-alphanumeric → `-`, collapsed, trimmed to ~80 chars. Strip the `[Review] ` prefix first.
   - Write a small YAML frontmatter followed by the exported content:
     ```
     ---
     status: approved
     approved_at: <ISO-8601 UTC>
     source_doc_id: <doc_id>
     source_doc_url: <doc_url>
     title: <title without [Review] prefix>
     ---

     <exported plain-text body>
     ```
   - Record the local path on the pending item as `approved_local_path`.

   If `approved_dir` is empty or unset: skip this step silently (the Drive doc remains the canonical artifact).

3. If `config.publisher_command` is empty: leave the item as `approved` (not `published`), send a Telegram note `✅ Approved but no publisher configured. Set one with /review-publish-loop setup.`, and continue. The snapshot from step 2 is still written (if `approved_dir` is set) so another tool can pick it up.
4. Otherwise: invoke the publisher. Two dispatch modes depending on the shape of `publisher_command`:
   - **Slash command** (starts with `/`): the skill itself cannot invoke another slash command directly. Instead, print an instruction to the orchestrator (the surrounding Claude conversation) to run it next, including the content. If step 2 wrote a local snapshot, reference that path instead of inlining the body:
     ```
     NEXT_ACTION: run the slash command `<command>` with the approved file at <approved_local_path>.
     ```
     Otherwise inline the content directly:
     ```
     NEXT_ACTION: run the slash command `<command>` with the following content as its argument:
     ---
     <doc content>
     ---
     ```
   - **Agent spec** (starts with `agent:`, e.g. `agent:general-purpose`): immediately dispatch via the `Agent` tool with `subagent_type=<name>` and a prompt that includes the doc content (or the snapshot path) and instructions to publish.
5. On successful dispatch (or successful handoff instruction): set the item's `status` to `published`, add `published_at` ISO timestamp.
6. Send a Telegram confirmation:
   ```
   🚀 <b>Published</b>: <title>
   ```

### 5. For each rejected item

- Set `status = "rejected"`, add `rejected_at`.
- Send a Telegram confirmation: `🚫 Skipped: <title>`.
- Leave the Drive doc in place (do not delete) — the user may want the draft.

### 6. Advance the Telegram offset

Set `config.last_telegram_offset = max(update_id) + 1` across all updates returned in step 2 (even those that didn't match any item). This prevents re-processing on the next `check`. If no updates, leave the offset unchanged.

### 7. Persist and report

Write config back atomically. Then print a summary:

```
✅ Checked at <ISO timestamp>
  New updates:   <N>
  Published:     <M>  [list titles]
  Rejected:      <K>  [list titles]
  Still waiting: <P>  [list titles; include hours-since-sent]
  Publisher:     <command or "(not set)">
```

If `P > 0`, remind the user they can run `/loop 2m /review-publish-loop check` to auto-poll, or just re-run `check` later.

## Edge cases

- **User approves then immediately edits the doc** (race): we always re-read the doc at dispatch time, so the latest edits win.
- **Telegram returns the same update twice**: shouldn't happen with correct offset advancement, but if a `message_id` matches one we've already processed (tracked in item history), ignore.
- **Publisher dispatch fails**: leave `status = "approved"`, do not mark `published`. Send a Telegram note with the error. Next `check` will retry *only* if the user replies again (e.g., "retry"); otherwise the item is quiescent.
- **Pending item older than 7 days**: flag in the status summary with `⏰ stale`, but do not auto-reject.
