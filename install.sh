#!/usr/bin/env bash
# One-command installer for the review-publish-loop Claude Code skill.
#
# Usage (remote, curl | bash):
#   curl -fsSL https://raw.githubusercontent.com/vmysla/agent-skill-review-publish-loop/main/install.sh | bash
#
# Usage (local, after git clone):
#   ./install.sh
#
# What it does:
#   1. Clones (or updates) the skill into ~/.claude/skills/review-publish-loop
#      — or, if run from inside an existing checkout, symlinks that checkout.
#   2. Verifies curl + jq are installed.
#   3. Prints the next step: "/review-publish-loop" in Claude Code — which will
#      auto-start the guided setup (Telegram bot + Google Drive folder + publisher).

set -euo pipefail

REPO_URL="https://github.com/vmysla/agent-skill-review-publish-loop.git"
SKILL_NAME="review-publish-loop"
TARGET="$HOME/.claude/skills/$SKILL_NAME"
SKILLS_DIR="$HOME/.claude/skills"

log() { printf '\033[36m==>\033[0m %s\n' "$*"; }
ok()  { printf '\033[32m ✓\033[0m %s\n' "$*"; }
warn(){ printf '\033[33m !\033[0m %s\n' "$*" >&2; }
die() { printf '\033[31m ✗\033[0m %s\n' "$*" >&2; exit 1; }

# 1. Dependencies
command -v git >/dev/null || die "git not found — install git first"
command -v curl >/dev/null || warn "curl not found — the skill's Telegram helper needs it (install with: brew install curl)"
command -v jq   >/dev/null || warn "jq not found — the skill's Telegram helper needs it (install with: brew install jq)"

# 2. Figure out the install mode
mkdir -p "$SKILLS_DIR"

script_dir=""
if [[ -n "${BASH_SOURCE[0]:-}" && -f "${BASH_SOURCE[0]}" ]]; then
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi

running_from_checkout=false
if [[ -n "$script_dir" && -f "$script_dir/SKILL.md" && -d "$script_dir/.git" ]]; then
  running_from_checkout=true
fi

# 3. Install / update
if [[ -L "$TARGET" ]]; then
  # Existing symlink — check where it points
  current="$(readlink "$TARGET")"
  if $running_from_checkout && [[ "$current" == "$script_dir" ]]; then
    ok "Already symlinked: $TARGET -> $current"
  else
    log "Replacing existing symlink at $TARGET (was -> $current)"
    rm "$TARGET"
    if $running_from_checkout; then
      ln -s "$script_dir" "$TARGET"
      ok "Symlinked $TARGET -> $script_dir"
    else
      git clone --depth 1 "$REPO_URL" "$TARGET"
      ok "Cloned into $TARGET"
    fi
  fi
elif [[ -d "$TARGET/.git" ]]; then
  log "Updating existing install at $TARGET"
  git -C "$TARGET" pull --ff-only
  ok "Updated $TARGET"
elif [[ -e "$TARGET" ]]; then
  die "$TARGET exists and is not a symlink or a git checkout — refusing to overwrite. Move it aside and re-run."
else
  if $running_from_checkout; then
    ln -s "$script_dir" "$TARGET"
    ok "Symlinked $TARGET -> $script_dir (development mode — edits in $script_dir are live)"
  else
    git clone --depth 1 "$REPO_URL" "$TARGET"
    ok "Cloned into $TARGET"
  fi
fi

# 4. Sanity check
[[ -f "$TARGET/SKILL.md" ]] || die "Install finished but $TARGET/SKILL.md is missing — something went wrong."
chmod +x "$TARGET/scripts/telegram.sh" 2>/dev/null || true

# 5. Next steps
cat <<EOF

$(printf '\033[32m✅ Installed\033[0m') — skill is at $TARGET

Next step (inside Claude Code):

  /review-publish-loop

On first run with no config, the skill will walk you through:
  1. Creating a Telegram bot via @BotFather and pasting the token back
  2. Letting the bot see your chat ID by sending it a "hi"
  3. Creating (or reusing) a Google Drive folder for review drafts
  4. Choosing which slash command / agent publishes approved drafts

Requires Claude Code's Google Drive MCP connector to be enabled.

EOF
