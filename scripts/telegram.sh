#!/usr/bin/env bash
# Telegram Bot API helpers for the review-publish-loop skill.
# Usage:
#   telegram.sh get_me <TOKEN>
#   telegram.sh send_message <TOKEN> <CHAT_ID> <TEXT> [PARSE_MODE]
#   telegram.sh get_updates <TOKEN> [OFFSET]
#
# All commands print the Telegram JSON response to stdout and exit non-zero
# on HTTP or API errors. Callers (the skill agent) parse the JSON.

set -euo pipefail

cmd="${1:-}"
shift || true

die() { echo "telegram.sh: $*" >&2; exit 2; }
have_curl() { command -v curl >/dev/null || die "curl not found"; }
have_jq() { command -v jq >/dev/null || die "jq not found (brew install jq)"; }

api() {
  local token="$1" method="$2"; shift 2
  have_curl
  local url="https://api.telegram.org/bot${token}/${method}"
  local http_code body
  body="$(mktemp)"
  http_code="$(curl --silent --show-error --output "$body" --write-out '%{http_code}' "$@" "$url" || true)"
  cat "$body"
  rm -f "$body"
  if [[ -z "$http_code" || "$http_code" -ge 400 ]]; then
    echo >&2
    echo "telegram.sh: HTTP $http_code from $method" >&2
    exit 1
  fi
}

case "$cmd" in
  get_me)
    token="${1:-}"; [[ -n "$token" ]] || die "usage: get_me <TOKEN>"
    api "$token" getMe
    ;;

  send_message)
    token="${1:-}"; chat_id="${2:-}"; text="${3:-}"; parse_mode="${4:-}"
    [[ -n "$token" && -n "$chat_id" && -n "$text" ]] || die "usage: send_message <TOKEN> <CHAT_ID> <TEXT> [PARSE_MODE]"
    have_jq
    payload="$(jq -n --arg chat_id "$chat_id" --arg text "$text" --arg pm "$parse_mode" \
      'if $pm == "" then {chat_id: $chat_id, text: $text, disable_web_page_preview: false}
       else {chat_id: $chat_id, text: $text, parse_mode: $pm, disable_web_page_preview: false} end')"
    api "$token" sendMessage \
      --header "Content-Type: application/json" \
      --data "$payload"
    ;;

  get_updates)
    token="${1:-}"; offset="${2:-}"
    [[ -n "$token" ]] || die "usage: get_updates <TOKEN> [OFFSET]"
    have_jq
    if [[ -n "$offset" ]]; then
      payload="$(jq -n --argjson offset "$offset" '{offset: $offset, timeout: 0, allowed_updates: ["message"]}')"
    else
      payload='{"timeout": 0, "allowed_updates": ["message"]}'
    fi
    api "$token" getUpdates \
      --header "Content-Type: application/json" \
      --data "$payload"
    ;;

  ""|help|-h|--help)
    cat <<'EOF'
telegram.sh — Telegram Bot API helpers

Commands:
  get_me       <TOKEN>                                  Validate token, return bot info.
  send_message <TOKEN> <CHAT_ID> <TEXT> [PARSE_MODE]    Send a message; PARSE_MODE = HTML | MarkdownV2.
  get_updates  <TOKEN> [OFFSET]                         Pull new updates; OFFSET = last_update_id + 1.

Requires: curl, jq.
EOF
    ;;

  *)
    die "unknown command: $cmd (try: help)"
    ;;
esac
