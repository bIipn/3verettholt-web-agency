#!/usr/bin/env bash
# ONE-COMMAND GO-LIVE for the web-design agency on the VPS.
#
#   agents/deploy/install_live.sh          # verify everything, install cron
#   agents/deploy/install_live.sh --now    # ...and fire the first daily mission immediately
#   agents/deploy/install_live.sh --no-smoke   # skip the live Claude smoke test
#
# What it does, in order — and it does NOT claim success unless each step proved out:
#   1. checks clawbot.env, python deps, the claude CLI, and subscription auth
#   2. SMOKE TEST: a real headless claude run must WebSearch + write a file
#      (this is the exact thing that used to fail through the gateway)
#   3. removes the old web-design-agency PM2 bot (the gateway path) so two
#      drivers never race
#   4. installs the cron schedule (idempotent, marker-fenced):
#        - daily pipeline  (MISSION.md)        on the sending weekdays at the hours in config.yaml
#          (outreach.ramp.run_hours_utc on send_window_utc.weekdays — the sending days and hours in config)
#        - night prospecting (PROSPECT_MISSION.md) daily at outreach.prospecting.run_hours_utc
#        - reply gate      (run_reply_check.sh) every 30 min, python-only unless
#          a prospect is actually waiting
set -uo pipefail

DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"
AGENTS_DIR_LOCAL="$(dirname "$DEPLOY_DIR")"
VAULT_DIR="$(dirname "$AGENTS_DIR_LOCAL")"
cd "$VAULT_DIR"

DO_SMOKE=1; DO_NOW=0
for a in "$@"; do
  case "$a" in
    --no-smoke) DO_SMOKE=0;;
    --now) DO_NOW=1;;
    *) echo "unknown flag: $a"; exit 1;;
  esac
done

fail() { echo "❌ $1"; exit 1; }
ok()   { echo "✅ $1"; }

echo "── Clawbot agency go-live ── vault: $VAULT_DIR"

# 1. secrets + deps -----------------------------------------------------------
[[ -f "$DEPLOY_DIR/clawbot.env" ]] || fail "missing $DEPLOY_DIR/clawbot.env — copy clawbot.env.example and fill it in"
set -a; source "$DEPLOY_DIR/clawbot.env"; set +a
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN   # hard rule: claude CLI runs on the Max subscription, never a metered key

python3 -c "import yaml, requests" 2>/dev/null || fail "python3 with pyyaml+requests required (pip3 install -r agents/requirements.txt)"
command -v flock >/dev/null || fail "flock not found (util-linux)"
for v in SMTP_PASSWORD VERCEL_TOKEN STRIPE_SECRET_KEY; do
  [[ -n "${!v:-}" ]] || echo "⚠️  $v not set in clawbot.env — that leg of the pipeline will refuse until it is"
done
ok "env + python deps"

CLAUDE_BIN="${CLAUDE_BIN:-$(command -v claude || true)}"
if [[ -z "$CLAUDE_BIN" ]]; then
  for c in "$HOME/.claude/local/claude" "$HOME/.local/bin/claude" \
           "$HOME/.npm-global/bin/claude" /usr/local/bin/claude \
           "$HOME"/.nvm/versions/node/*/bin/claude; do
    [[ -x "$c" ]] && { CLAUDE_BIN="$c"; break; }
  done
fi
[[ -n "$CLAUDE_BIN" ]] || fail "claude CLI not found — install it or set CLAUDE_BIN"
ok "claude CLI: $CLAUDE_BIN ($("$CLAUDE_BIN" --version 2>/dev/null | head -1))"

# 2. auth + tool smoke --------------------------------------------------------
if [[ $DO_SMOKE -eq 1 ]]; then
  echo "→ auth check (subscription login, no API key)..."
  AUTH_OUT="$(timeout 180 "$CLAUDE_BIN" -p "Reply with exactly: AUTH-OK" 2>&1)" || true
  grep -q "AUTH-OK" <<<"$AUTH_OUT" || { echo "$AUTH_OUT" | tail -5; fail "claude auth failed — run: claude setup-token, then bash agents/deploy/save_claude_token.sh (a one-year Max token), or claude /login (lasts weeks)"; }
  ok "subscription auth"

  echo "→ headless tool smoke (WebSearch + file write — the old permission wall)..."
  SMOKE_FILE="$AGENTS_DIR_LOCAL/state/smoke_test.txt"
  rm -f "$SMOKE_FILE"
  SMOKE_OUT="$(timeout 420 "$CLAUDE_BIN" --permission-mode acceptEdits \
      --settings "$DEPLOY_DIR/claude-settings.agency.json" \
      -p "Use the WebSearch tool to search for: Sutter Creek California news. Then write the title of the top result and the current date into the file agents/state/smoke_test.txt using the Write tool. Then reply with exactly: SMOKE-OK" 2>&1)" || true
  if [[ -s "$SMOKE_FILE" ]] && grep -q "SMOKE-OK" <<<"$SMOKE_OUT"; then
    ok "headless run can search the web AND write files — autonomy path is open"
    rm -f "$SMOKE_FILE"
  else
    echo "$SMOKE_OUT" | tail -8
    fail "smoke test failed — headless tools still gated; do NOT go live until this passes"
  fi
fi

# 3. retire the gateway-driven agency bot ------------------------------------
if command -v pm2 >/dev/null 2>&1 && pm2 jlist 2>/dev/null | grep -q '"name":"web-design-agency"'; then
  pm2 delete web-design-agency >/dev/null 2>&1 && pm2 save >/dev/null 2>&1 || true
  ok "removed PM2 web-design-agency (cron owns the agency now; other fleet bots untouched)"
else
  ok "no PM2 web-design-agency app running (nothing to retire)"
fi

# 4. cron ---------------------------------------------------------------------
# the hours come from config.yaml — ONE source for the crontab, ramp.py's budget split, run_mission.sh's
# hard stop and health_check.sh's drift row. deploy/sync_cron.sh writes the marker-fenced block from config;
# run_mission.sh calls it after every pull, so a schedule change needs no hand-run installer
"$DEPLOY_DIR/sync_cron.sh" --force || fail "could not install crontab (sync_cron.sh)"
ok "cron installed from config (crontab -l to inspect):"
crontab -l 2>/dev/null | awk '/CLAWBOT-AGENCY \(managed/{p=1} p{print} /<<< CLAWBOT-AGENCY <<</{p=0}' | sed 's/^/    /'

echo
echo "LIVE. Watch it work:"
echo "    tail -f $AGENTS_DIR_LOCAL/state/mission_runs/*.log"
echo "Status any time:      $DEPLOY_DIR/health_check.sh"
echo "the owner's pickup file: $VAULT_DIR/03 - CLIENTS/NEEDS-OWNER.md"

if [[ $DO_NOW -eq 1 ]]; then
  echo "→ firing the first daily mission now (background)..."
  nohup "$DEPLOY_DIR/run_mission.sh" MISSION.md daily >/dev/null 2>&1 &
  ok "mission launched — tail the log above to watch it"
else
  echo "Fire the first run now with:  nohup $DEPLOY_DIR/run_mission.sh MISSION.md daily >/dev/null 2>&1 &"
fi
