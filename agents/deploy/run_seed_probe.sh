#!/usr/bin/env bash
# Weekly seed placement probe (cron). Sends one realistic email per mailbox to
# the seed inboxes in SEED_INBOXES; run_reply_check.sh resolves where it landed.
# OFF by config since 2026-10-04 (outreach.seed.enabled: false — no more test
# mail in the owner's inboxes): seed_probe.py --send then prints one line and sends
# nothing, and this fire still does the two reads below that mail nobody.
set -uo pipefail
DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"
AGENTS_DIR_LOCAL="$(dirname "$DEPLOY_DIR")"
VAULT_DIR="$(dirname "$AGENTS_DIR_LOCAL")"
cd "$VAULT_DIR"
[[ -f "$DEPLOY_DIR/clawbot.env" ]] && { set -a; source "$DEPLOY_DIR/clawbot.env"; set +a; }
LOG_DIR="$AGENTS_DIR_LOCAL/state/mission_runs"; mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/seed-$(date -u +%Y%m%d).log"
echo "[$(date -u +%FT%TZ)] seed probe --send" >> "$LOG"
python3 agents/seed_probe.py --send >> "$LOG" 2>&1 || echo "[$(date -u +%FT%TZ)] seed send rc=$?" >> "$LOG"
# DMARC aggregate reports (Gmail / Yahoo / Microsoft mail one a day to the rua=
# mailbox): parse them into agents/state/dmarc_reports.jsonl and file the
# messages under a DMARC folder — how every REAL send authenticated, not just
# the probes. Read-only on prospects' mail; only report messages are moved.
# Can each of OUR addresses still receive at the domain's MX? (two mail hosts on one
# domain since 2026-09-18: an address unknown to the MX host bounces every reply)
echo "[$(date -u +%FT%TZ)] verify_mailbox --own" >> "$LOG"
python3 agents/verify_mailbox.py --own >> "$LOG" 2>&1 || echo "[$(date -u +%FT%TZ)] an address of ours cannot receive — see above" >> "$LOG"
echo "[$(date -u +%FT%TZ)] dmarc reports --scan" >> "$LOG"
python3 agents/dmarc_reports.py --scan >> "$LOG" 2>&1 || echo "[$(date -u +%FT%TZ)] dmarc scan rc=$?" >> "$LOG"
exit 0
