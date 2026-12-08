#!/usr/bin/env bash
# Save a one-year Claude token for the cron runs — the lasting fix for the
# "🔑 Claude login expired" days (Aug 24-28, Sep 28, Oct 29: each one a day
# with no sends). A `claude /login` sign-in lapses every few weeks; `claude
# setup-token` mints a token on the SAME Max subscription (never the metered
# API) that lasts a year. run_mission.sh reads it from clawbot.env as
# CLAUDE_CODE_OAUTH_TOKEN, ahead of the /login sign-in.
#
#   claude setup-token                       # approve with the Max account; it prints the token
#   bash agents/deploy/save_claude_token.sh  # paste it at the hidden prompt
#
# The token is read without echo, written only to clawbot.env (gitignored,
# mode 600) and never printed. One tiny headless request then proves the cron
# runs sign in with it. CLAWBOT_ENV_FILE / CLAUDE_BIN / CLAWBOT_STATE_DIR override the paths (tests).
set -uo pipefail

DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"
AGENTS_DIR_LOCAL="$(dirname "$DEPLOY_DIR")"
ENV_FILE="${CLAWBOT_ENV_FILE:-$DEPLOY_DIR/clawbot.env}"
[[ -f "$ENV_FILE" ]] || { echo "❌ $ENV_FILE missing — copy clawbot.env.example and fill it in first"; exit 1; }

CB="${CLAUDE_BIN:-$(command -v claude || true)}"
if [[ -z "$CB" ]]; then
  for c in "$HOME/.claude/local/claude" "$HOME/.local/bin/claude" \
           "$HOME/.npm-global/bin/claude" /usr/local/bin/claude \
           "$HOME"/.nvm/versions/node/*/bin/claude; do
    [[ -x "$c" ]] && { CB="$c"; break; }
  done
fi
[[ -n "$CB" ]] || { echo "❌ claude CLI not found (set CLAUDE_BIN)"; exit 1; }

if [[ -t 0 ]]; then
  read -rsp "Paste the token claude setup-token printed, then Enter (it stays hidden): " TOKEN; echo
else
  read -r TOKEN
fi
TOKEN="$(printf '%s' "${TOKEN:-}" | tr -d '[:space:]')"
[[ -n "$TOKEN" ]] || { echo "❌ nothing pasted — nothing changed"; exit 1; }
case "$TOKEN" in
  sk-ant-api*)
    echo "❌ that is an API key (metered billing), not the Max-subscription token — nothing changed."
    echo "   Run claude setup-token and paste the token it prints."
    exit 1;;
esac
[[ "$TOKEN" =~ ^[A-Za-z0-9._~+/=-]{20,}$ ]] || { echo "❌ that does not look like a token (copy it again, whole) — nothing changed"; exit 1; }
[[ "$TOKEN" == sk-ant-oat* ]] || echo "⚠️  setup-token tokens usually start sk-ant-oat — saving it; the check below decides"

# replace any earlier token line, keep everything else, never widen the file's mode
TMP="$(mktemp "$ENV_FILE.XXXXXX")" || { echo "❌ cannot write next to $ENV_FILE"; exit 1; }
chmod 600 "$TMP"
grep -v -e '^CLAUDE_CODE_OAUTH_TOKEN=' -e '^CLAUDE_CODE_OAUTH_TOKEN_SAVED=' "$ENV_FILE" > "$TMP"
printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\nCLAUDE_CODE_OAUTH_TOKEN_SAVED=%s\n' "$TOKEN" "$(date -u +%F)" >> "$TMP"
mv "$TMP" "$ENV_FILE" || { rm -f "$TMP"; echo "❌ could not replace $ENV_FILE — nothing changed"; exit 1; }
unset TOKEN
STATE_DIR="${CLAWBOT_STATE_DIR:-$AGENTS_DIR_LOCAL/state}"
mkdir -p "$STATE_DIR" && touch "$STATE_DIR/claude_token_saved" 2>/dev/null || true   # health_check: a login death before this is fixed
echo "✅ saved in $(basename "$ENV_FILE") as CLAUDE_CODE_OAUTH_TOKEN (mode 600, never printed)"

# prove it the way cron will run: env sourced, no API keys, headless
echo "→ checking a headless run signs in with it (one tiny request on the Max plan)…"
OUT="$( set -a; source "$ENV_FILE" >/dev/null 2>&1; set +a
        unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
        timeout 180 "$CB" -p --max-turns 1 "Reply with exactly: TOKEN-OK" 2>&1 )"
if grep -q "TOKEN-OK" <<<"$OUT"; then
  METHOD="$( set -a; source "$ENV_FILE" >/dev/null 2>&1; set +a
             unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
             timeout 20 "$CB" auth status 2>/dev/null | python3 -c 'import json,sys
try: print(json.load(sys.stdin).get("authMethod") or "?")
except Exception: print("?")' 2>/dev/null )"
  echo "✅ cron runs sign in with the one-year token (auth: ${METHOD:-?}) — renew it around $(date -u -d '+11 months' +'%b %Y' 2>/dev/null || echo 'next year')"
  echo "   Next cron fire runs as normal; to run today's mission now: bash agents/deploy/run_mission.sh MISSION.md daily"
  exit 0
fi
echo "❌ the token did not sign in. What claude said:"
tail -3 <<<"$OUT" | sed -E 's/sk-ant-[A-Za-z0-9._~+\/=-]+/<token>/g'
echo "   Run claude setup-token again and paste the new token (the old line is replaced)."
exit 1
