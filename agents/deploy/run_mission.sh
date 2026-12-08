#!/usr/bin/env bash
# Run one agency mission as a RAW headless Claude Code process — the only path
# that has actually worked for autonomous multi-hour runs (WebSearch, file
# writes, deploys). Deliberately NOT via the OpenClaw gateway / PM2 fleet,
# which gates tools at the session level and leaves the agent doing nothing.
#
#   run_mission.sh MISSION.md daily          # the full daily pipeline
#   run_mission.sh REPLY_MISSION.md reply    # answer pending replies
#
# Called by cron (see install_live.sh). Run by hand in the background with:
#   nohup agents/deploy/run_mission.sh MISSION.md daily >/dev/null 2>&1 &
#
# All missions serialize on ONE lock so a reply run can never race the daily
# run into double-answering the same prospect.
set -uo pipefail
T0=$(date +%s)   # the cron fire (or the hand start): the run's clock runs from here, not from when the lock frees

MISSION_ARG="${1:?usage: run_mission.sh <mission-file under agents/> [logname]}"
NAME="${2:-$(basename "${MISSION_ARG%.md}" | tr '[:upper:]' '[:lower:]')}"

DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"
AGENTS_DIR_LOCAL="$(dirname "$DEPLOY_DIR")"
VAULT_DIR="$(dirname "$AGENTS_DIR_LOCAL")"
cd "$VAULT_DIR"

MISSION="$AGENTS_DIR_LOCAL/$(basename "$MISSION_ARG")"
[[ -f "$MISSION" ]] || { echo "mission file not found: $MISSION" >&2; exit 1; }

# Secrets for the python tools (SMTP/IMAP/Stripe/Vercel/GitHub).
[[ -f "$DEPLOY_DIR/clawbot.env" ]] && { set -a; source "$DEPLOY_DIR/clawbot.env"; set +a; }

# HARD RULE: the claude CLI must run on the Max subscription (OAuth login), not
# the metered API. A stray ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN silently
# overrides the login. The subscription credential is the one-year token from
# `claude setup-token` (CLAUDE_CODE_OAUTH_TOKEN in clawbot.env, saved with
# deploy/save_claude_token.sh) when set, else the `claude /login` sign-in.
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN

# Missions commit + push the vault at the end. The workspace clone may have no
# push credentials of its own, so hand git the token the sanctioned way — via
# header env config (never embedded in URLs; never echoed).
if [[ -n "${GITHUB_TOKEN:-}" ]]; then
  export GIT_CONFIG_COUNT=1
  export GIT_CONFIG_KEY_0="http.https://github.com/.extraheader"
  export GIT_CONFIG_VALUE_0="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$GITHUB_TOKEN" | base64 | tr -d '\n')"
fi

LOG_DIR="$AGENTS_DIR_LOCAL/state/mission_runs"   # gitignored — may contain prospect PII
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/$NAME-$(date -u +%Y%m%d).log"

# Resolve the claude binary (cron PATH is minimal). Override with CLAUDE_BIN.
CLAUDE_BIN="${CLAUDE_BIN:-}"
if [[ -z "$CLAUDE_BIN" ]]; then
  CLAUDE_BIN="$(command -v claude || true)"
fi
if [[ -z "$CLAUDE_BIN" ]]; then
  for c in "$HOME/.claude/local/claude" "$HOME/.local/bin/claude" \
           "$HOME/.npm-global/bin/claude" /usr/local/bin/claude \
           "$HOME"/.nvm/versions/node/*/bin/claude; do
    [[ -x "$c" ]] && { CLAUDE_BIN="$c"; break; }
  done
fi
[[ -n "$CLAUDE_BIN" ]] || { echo "claude CLI not found (set CLAUDE_BIN)" | tee -a "$LOG" >&2; exit 1; }

# One lock for ALL missions: wait up to 2h for the current one to finish, then
# give up — and say so (a skipped day run is a third of the day's sends; until
# 2026-11-08 it was one log line nobody read). The next cron fire tries again.
LOCK="$AGENTS_DIR_LOCAL/state/agency.lock"
exec 9>"$LOCK"
if ! flock -w "${CLAWBOT_LOCK_WAIT_S:-7200}" 9; then
  echo "[$(date -u +%FT%TZ)] $NAME: another mission still running after 2h wait; skipping" >> "$LOG"
  python3 agents/notify.py --title "$NAME ⏭ skipped" \
    --text "Waited 2h on agency.lock and gave up: another mission overran its slot (a hung claude holds the lock). The next cron fire tries again. On the VPS: ps -ef | grep -c 'permission-mode acceptEdits'; tail agents/state/mission_runs/$(basename "$LOG")" || true
  exit 0
fi

# the vault out of step with origin is otherwise invisible (a conflicting pull is backed out, a rejected
# push "tries again" — every run, forever, with nothing pushed): say it once a day
SYNC_MARK="$AGENTS_DIR_LOCAL/state/sync_notified_$(date -u +%Y%m%d)"
sync_warn() {
  [[ -e "$SYNC_MARK" ]] && return 0
  touch "$SYNC_MARK" 2>/dev/null || true
  python3 agents/notify.py --title "$NAME ⚠️ vault out of sync" --text "$1" || true
}

# the newest code first: every fix pushed to this branch is live on the next run
# without a paste (the lock is held, so two runs never pull at once; a pull that
# cannot apply — a dead run's uncommitted edits — is logged and the run goes on
# with what is checked out)
BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "")"
if [[ -n "$BRANCH" && "$BRANCH" != "HEAD" ]]; then
  # a merge an earlier run left half-done (MERGE_HEAD) would make every pull fail
  # and the tree carry conflict markers: back out to the last commit first
  [[ -e "$(git rev-parse --git-path MERGE_HEAD 2>/dev/null)" ]] && git merge --abort >/dev/null 2>&1
  if PULL_OUT="$(git pull --no-rebase -q origin "$BRANCH" 2>&1)"; then
    echo "[$(date -u +%FT%TZ)] $NAME: code pulled ($BRANCH @ $(git log -1 --format=%h 2>/dev/null))" >> "$LOG"
    # the schedule lives in config.yaml; the crontab follows it here, so a pushed change to the run hours
    # is live on the next fire without a hand-run installer (speaks only when it changed something)
    "$DEPLOY_DIR/sync_cron.sh" --quiet >> "$LOG" 2>&1 || true
    # the agency's own site (site/youragency.com) deploys itself the same way: when the committed site/ is
    # not the tree this box last deployed, it goes to Vercel on this fire (site_autodeploy.sh → deploy_site.sh,
    # needs VERCEL_TOKEN in clawbot.env). A marker of the deployed tree, not "did this pull touch site/": the
    # run that pulls a new wrapper still executes the old one, and a deploy that failed must be tried again
    # — a diff of one pull forgets both. Read fresh from disk after the pull; never fatal to the run
    bash "$DEPLOY_DIR/site_autodeploy.sh" "$NAME" >> "$LOG" 2>&1 || true
  else
    # a CONFLICTING merge (a local commit that never pushed, the same hunk changed
    # upstream) stops with <<<<<<< markers in the tree and MERGE_HEAD set — the run
    # must never go on, nor commit, on that: undo it and run the checked-out code
    git merge --abort >/dev/null 2>&1 || true
    echo "[$(date -u +%FT%TZ)] $NAME: git pull failed — merge backed out, running the checked-out code: $(tail -1 <<<"$PULL_OUT")" >> "$LOG"
    if grep -qiE 'CONFLICT|Automatic merge failed|not possible to fast-forward|would be overwritten' <<<"$PULL_OUT"; then
      sync_warn "git pull on the VPS hit a conflict (a local commit that never pushed changed the same lines as the branch). The run went on with the checked-out code, and until it is resolved every run does the same and nothing it commits can push. In Termius: cd ~/agency && git status && git pull --no-rebase origin $BRANCH — resolve, commit, git push origin $BRANCH (never force). LIVE_OPS: 'Mission git push rejected'."
    fi
  fi
fi

# cold outreach off (config outreach.cold_outreach: false, the owner 2026-12-08): a day or night run that was
# already in the crontab when the switch landed stops here, after the pull and the cron re-sync above (which
# drop its line) — no Claude run. The reply mission (run_reply_check.sh) is not affected.
if [[ "$NAME" == daily || "$NAME" == prospect ]]; then
  COLD="$(python3 -c 'import yaml; o = yaml.safe_load(open("agents/config.yaml"))["outreach"]; print("off" if o.get("cold_outreach") is False else "on")' 2>/dev/null || echo on)"
  if [[ "$COLD" == off ]]; then
    echo "[$(date -u +%FT%TZ)] $NAME: cold outreach is OFF (outreach.cold_outreach: false) — no run" >> "$LOG"
    exit 0
  fi
fi

# the run marker: run_summary.py counts "sent in this run" from the ledger rows
# written after it (only the lock holder writes it, so it is always this run's)
printf '{"name":"%s","started":"%s"}\n' "$NAME" "$(date -u +%Y-%m-%dT%H:%M:%S+00:00)" \
  > "$AGENTS_DIR_LOCAL/state/current_run.json" 2>/dev/null || true

echo "===== $NAME start $(date -u +%FT%TZ) (mission: $(basename "$MISSION")) =====" >> "$LOG"

# dead-man's switch (optional): the moment a DAY run starts, ping a check that expects one every sending day
# (clawbot.env HEARTBEAT_URL — a healthchecks.io check on the schedule of the FIRST day run, "0 14 * * 1-4"
# as of 2026-11-08 (config run_hours_utc[0] on send_window_utc.weekdays), with a 2h grace and the Telegram
# integration, or any ping URL). The health watchdog runs on this same cron: a dead cron daemon,
# a stopped VPS or a wiped crontab silence it together with the missions, and only something off the box
# notices. Nothing is sent but a GET; a failed ping is a log line, never a failed run.
if [[ "$NAME" == daily && -n "${HEARTBEAT_URL:-}" ]]; then
  curl -fsS -m 10 --retry 3 "$HEARTBEAT_URL" >/dev/null 2>&1 || echo "[$(date -u +%FT%TZ)] $NAME: heartbeat ping failed" >> "$LOG"
fi

# The raw detached pattern that works: acceptEdits + mission-scoped permission
# allows (claude-settings.agency.json, loaded ONLY for these headless runs) =
# no headless permission wall. Interactive sessions keep normal prompting.
# Model: CLAWBOT_MODEL for every mission, CLAWBOT_MODEL_<LOGNAME> (e.g.
# CLAWBOT_MODEL_REPLY, CLAWBOT_MODEL_DAILY) to override one — both in clawbot.env.
# Unset = the claude CLI's own default. Full ids (claude-opus-5) or aliases (opus).
MODEL="${CLAWBOT_MODEL:-}"
MODEL_VAR="CLAWBOT_MODEL_$(printf '%s' "$NAME" | tr '[:lower:]-' '[:upper:]_')"
[[ -n "${!MODEL_VAR:-}" ]] && MODEL="${!MODEL_VAR}"
echo "[$NAME] model: ${MODEL:-cli default}" >> "$LOG"

# The run's clock. `-p` has no clock of its own: a run that works past its slot holds the lock, the next
# fire waits two hours and skips. So the prompt opens with the start time and the hard stop — the model
# checks `date -u` between prospects — and `timeout` is the backstop: SIGTERM to claude alone (--foreground:
# a send_email.py mid-SMTP finishes and writes its ledger row), KILL five minutes later. The clock runs from
# the cron fire, so a run that waited on the lock gets what is left of its slot, never a fresh one. The slot
# ends ten minutes before the NEXT fire of either schedule, both read from config.yaml (the day runs:
# outreach.ramp.run_hours_utc on send_window_utc.weekdays; the night runs: outreach.prospecting.run_hours_utc
# at cron_minute) — the same lists sync_cron.sh writes the crontab from — capped at CLAWBOT_MAX_MIN (165).
# The DAY mission has one boundary more: the send window's close (send_window_utc.end_hour, inclusive) on a
# sending day. Without it the 18:00 run ran to the 165 cap — 45 minutes past the last possible send, holding
# the lock the reply gate waits on (2026-11-08 review); with it the 18:00 run stops at 19:50 as config says.
NEXT_MIN="$(python3 - "$T0" "$NAME" <<'PY' 2>/dev/null || true
import sys, datetime as dt, yaml
t0 = dt.datetime.fromtimestamp(int(sys.argv[1]), dt.timezone.utc)
name = sys.argv[2] if len(sys.argv) > 2 else ""
o = (yaml.safe_load(open("agents/config.yaml")) or {}).get("outreach") or {}
day_h = [int(h) for h in ((o.get("ramp") or {}).get("run_hours_utc") or [])]
win = o.get("send_window_utc") or {}
days = [int(d) for d in (win.get("weekdays") or [0, 1, 2, 3, 4])]
end_h = 23 if win.get("end_hour") is None else int(win.get("end_hour"))   # a key left empty must not kill the whole clock
pro = o.get("prospecting") or {}
night_h = [int(h) for h in (pro.get("run_hours_utc") or [])]
nm = int(pro.get("cron_minute", 30) or 0)
fires = []
for d in range(0, 4):
    base = (t0 + dt.timedelta(days=d)).replace(hour=0, minute=0, second=0, microsecond=0)
    if base.weekday() in days:
        fires += [base.replace(hour=h) for h in day_h]
        if name == "daily":
            # the window closes at the top of the hour after end_hour (inclusive); end_hour 23 → the next midnight
            fires.append(base + dt.timedelta(hours=min(end_h, 23) + 1))
    fires += [base.replace(hour=h, minute=nm) for h in night_h]
nxt = min((f for f in fires if f > t0 + dt.timedelta(minutes=1)), default=None)
print(int((nxt - t0).total_seconds() // 60) if nxt else "")
PY
)"
MAX_MIN="${CLAWBOT_MAX_MIN:-165}"
if [[ -n "$NEXT_MIN" ]]; then
  SLOT=$(( NEXT_MIN - 10 )); (( SLOT < 20 )) && SLOT=20      # a fire minutes away still gets a working slot
  (( SLOT < MAX_MIN )) && MAX_MIN=$SLOT
fi
LEFT=$(( T0 + MAX_MIN * 60 - $(date +%s) ))
MIN_LEFT="${CLAWBOT_MIN_LEFT_S:-600}"
(( LEFT < MIN_LEFT )) && LEFT=$MIN_LEFT
STOP_UTC="$(date -u -d "@$(( $(date +%s) + LEFT ))" +%H:%M)"
CLOCK="RUN CLOCK: this run started at $(date -u +%H:%M) UTC and is killed at $STOP_UTC UTC ($(( LEFT / 60 )) minutes from now). Check \`date -u\` between prospects. Start nothing new in the last 15 minutes: commit what is done and exit — a half-built page at the kill is wasted, a queued one is tomorrow's send."

timeout --foreground -k 300 "${LEFT}s" "$CLAUDE_BIN" --permission-mode acceptEdits \
  --settings "$DEPLOY_DIR/claude-settings.agency.json" \
  ${MODEL:+--model "$MODEL"} \
  -p "$CLOCK"$'\n\n'"$(cat "$MISSION")" >> "$LOG" 2>&1
rc=$?

if [[ $rc -eq 124 ]]; then
  echo "[$NAME] hard stop: still working at the $MAX_MIN-minute limit, stopped at $STOP_UTC UTC so the next fire starts on time" >> "$LOG"
  python3 agents/notify.py --title "$NAME ⏱ hard stop" \
    --text "The run was still working at its $MAX_MIN-minute limit and was stopped so the next cron fire can start on time. Its vault edits are committed below; what it was doing is at the tail of agents/state/mission_runs/$(basename "$LOG") on the VPS. If this repeats, the mission is taking on more than a slot holds." || true
elif [[ $rc -ne 0 ]]; then
  # this run's lines only — the per-day log holds every run of the day, and `tail -40` of it classified a
  # later run's crash by the first run's usage-limit text (and hid a login failure behind it)
  CHUNK="$(awk '/^===== /{buf=""} {buf=buf $0 "\n"} END{printf "%s", buf}' "$LOG")"
  # a bare 429 matched any phone number or hash in the window; the status code counts only as the API prints it
  LIMIT_RE='rate.?limit|usage limit|limit (reached|exceeded)|overloaded|API Error: *429|rate_limit_error|hit your limit|out of (extra )?usage|quota'
  # the expired-login failure: every cron run dies in seconds, and "run failed
  # (rc=1), check the log" three times a day told the owner nothing he could act on
  # from a phone (2026-09-28: three days of no sends). Same pattern the health
  # check's auth row uses; said once a day, with the fix.
  AUTH_RE='failed to authenticate|oauth.*(expired|revoked)|login expired|please run /login|not logged in'
  AUTH_MARK="$AGENTS_DIR_LOCAL/state/auth_notified_$(date -u +%Y%m%d)"
  if grep -qiE "$LIMIT_RE" <<<"$CHUNK"; then
    echo "[$NAME] usage-limited; resting until the next scheduled fire" >> "$LOG"
    python3 agents/notify.py --title "$NAME 😴 usage-limited" \
      --text "Max plan window is tapped; skipped this run. Next cron fire resumes automatically." || true
  elif grep -qiE "$AUTH_RE" <<<"$CHUNK"; then
    echo "[$NAME] claude login expired — nothing runs until claude /login is done on the VPS" >> "$LOG"
    if [[ ! -e "$AUTH_MARK" ]]; then
      touch "$AUTH_MARK" 2>/dev/null || true
      python3 agents/notify.py --title "$NAME 🔑 Claude login expired" \
        --text "Every mission run is dying before it starts: the Claude Max login on the VPS has lapsed. Until it is renewed there are no cold sends, no demos and no replies. Lasting fix (5 min, good for a year), in Termius: cd ~/agency && claude setup-token — approve it with the Max account and copy the token it prints — then bash agents/deploy/save_claude_token.sh and paste it (it stays hidden and is checked on the spot). Quick fix (lasts weeks): claude /login. Then wait for the next cron fire, or run today's mission now: bash agents/deploy/run_mission.sh MISSION.md daily. The reply gate and health checks keep running meanwhile." || true
    fi
  else
    python3 agents/notify.py --title "$NAME ⚠️ run failed (rc=$rc)" \
      --text "Check agents/state/mission_runs/$(basename "$LOG") on the VPS." || true
  fi
fi

# the mission commits the vault at its last step; a run that died before it (a
# usage limit, a crash, the lock) leaves its sends and demos uncommitted, so the
# record is short and the next pull can trip on them — commit them here
if [[ -n "${BRANCH:-}" && "$BRANCH" != "HEAD" ]] && [[ -n "$(git status --porcelain -- '03 - CLIENTS' agents/tools 2>/dev/null)" ]]; then
  if git add -A -- '03 - CLIENTS' agents/tools >> "$LOG" 2>&1 \
     && git commit -q -m "$NAME: $(date -u +%F) run — vault auto-commit (the run ended before its own commit)" >> "$LOG" 2>&1; then
    echo "[$(date -u +%FT%TZ)] $NAME: committed what the run left uncommitted ($(git log -1 --format=%h))" >> "$LOG"
  else
    echo "[$(date -u +%FT%TZ)] $NAME: auto-commit failed — see above" >> "$LOG"
  fi
fi

# a vault commit the mission made but could not push (a flaky push, or a later
# run whose "git commit && git push" had nothing new to commit so the push never
# ran) would sit on the VPS unseen; if HEAD is ahead of origin, push it now
if [[ -n "${BRANCH:-}" && "$BRANCH" != "HEAD" ]] && [[ -n "$(git log --oneline "origin/$BRANCH..HEAD" 2>/dev/null)" ]]; then
  if git push -q origin "$BRANCH" >> "$LOG" 2>&1; then
    echo "[$(date -u +%FT%TZ)] $NAME: pushed the vault ($(git log -1 --format=%h))" >> "$LOG"
  else
    echo "[$(date -u +%FT%TZ)] $NAME: git push failed — the next run tries again" >> "$LOG"
    sync_warn "git push from the VPS was rejected: the run's vault commit sits there unseen and the next run tries again. If it repeats, in Termius: cd ~/agency && git pull --no-rebase origin $BRANCH && git push origin $BRANCH (never force). LIVE_OPS: 'Mission git push rejected'."
  fi
fi

echo "----- $NAME done rc=$rc $(date -u +%FT%TZ) -----" >> "$LOG"
exit 0
