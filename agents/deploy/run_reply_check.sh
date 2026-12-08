#!/usr/bin/env bash
# Cheap reply gate, fired every 30 min by cron. Costs ZERO Claude usage unless
# someone is actually waiting: plain python scans IMAP for replies, asks Stripe
# whether a payment link was paid, and checks whether a launched client domain
# came alive; only a count > 0 launches the Claude selling/delivery mission
# (REPLY_MISSION.md via run_mission.sh). Opt-outs are suppressed during the
# scan itself — no model needed for that.
set -uo pipefail

DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"
AGENTS_DIR_LOCAL="$(dirname "$DEPLOY_DIR")"
VAULT_DIR="$(dirname "$AGENTS_DIR_LOCAL")"
cd "$VAULT_DIR"

[[ -f "$DEPLOY_DIR/clawbot.env" ]] && { set -a; source "$DEPLOY_DIR/clawbot.env"; set +a; }

LOG_DIR="$AGENTS_DIR_LOCAL/state/mission_runs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/reply-gate-$(date -u +%Y%m%d).log"

# 1. Pull new replies off IMAP (logs them + flags opt-outs). An IMAP hiccup is
#    logged and retried next fire; the daily mission surfaces persistent errors.
if ! python3 agents/check_replies.py >> "$LOG" 2>&1; then
  echo "[$(date -u +%FT%TZ)] IMAP scan failed (retried next fire) — payments and launches still checked below" >> "$LOG"
fi

# 1b. Resolve any pending seed placement probes (cheap IMAP look; no-op when none,
#     and a no-login no-op while the probe is OFF by config — its one-line answer is
#     dropped from the log, like the warm-up's below)
python3 agents/seed_probe.py --check 2>&1 | grep -v '^seed probes OFF' >> "$LOG" || true

# 1b'. Warm-up: a young or spam-held mailbox sends one short note to a seed inbox
#     the owner owns (at most one per fire, a couple a day), and notes that landed
#     in spam get pulled into the inbox and answered from there — how a new
#     address earns the inbox. No-op when every mailbox is established, and OFF
#     by config since 2026-10-04 (outreach.warmup.enabled / outreach.seed.enabled:
#     no more test mail in the owner's inboxes) — the one-line "warm-up off" answer
#     is dropped from the log so it does not say so 48 times a day.
python3 agents/warmup.py --tick 2>&1 | grep -v -e '^WARMUP_SENT=0 WARMUP_TENDED=0$' -e '^warm-up off' >> "$LOG" || true

# 1c. Money and delivery, read-only and cheap: did a client pay a link? did a
#     launched client domain come alive? (both no-ops when nothing is in flight)
if [[ -n "${STRIPE_SECRET_KEY:-}" ]]; then
  python3 agents/check_payments.py 2>&1 | grep -v '^PAYMENTS_NEW=0 PAYMENTS_PENDING=0$' >> "$LOG" || true
fi
python3 agents/launch_site.py --check-all 2>&1 | grep -v '^LAUNCHES_NEWLY_LIVE=0$' >> "$LOG" || true

# 2. Anything waiting on the selling/delivery mission? A reply, a payment to
#    deliver on, a site attached but the client not yet sent the DNS steps, or
#    a site that just went live and needs its you're-live note.
PENDING="$(python3 agents/check_replies.py --pending --count 2>>"$LOG" || echo 0)"
PAID="$(python3 agents/check_payments.py --pending --count 2>>"$LOG" || echo 0)"
LAUNCH="$(python3 agents/launch_site.py --pending --count 2>>"$LOG" || echo 0)"
for v in PENDING PAID LAUNCH; do case "${!v}" in (''|*[!0-9]*) printf -v "$v" 0;; esac; done

if (( PENDING + PAID + LAUNCH > 0 )); then
  # a delivery can outlast the 30-min gate; while a mission holds the lock the
  # queues simply re-fire next time instead of stacking up a second run
  exec 9>"$AGENTS_DIR_LOCAL/state/agency.lock"
  if ! flock -n 9; then
    echo "[$(date -u +%FT%TZ)] $PENDING repl(y/ies), $PAID payment(s), $LAUNCH launch event(s) waiting — a mission is running, re-checked next fire" >> "$LOG"
    exit 0
  fi
  flock -u 9; exec 9>&-
  echo "[$(date -u +%FT%TZ)] $PENDING repl(y/ies), $PAID payment(s), $LAUNCH launch event(s) — launching REPLY_MISSION" >> "$LOG"
  exec "$DEPLOY_DIR/run_mission.sh" REPLY_MISSION.md reply
fi
exit 0
