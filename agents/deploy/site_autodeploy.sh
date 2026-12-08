#!/usr/bin/env bash
# The agency's own site (site/<domain>) deploys itself: when the committed site/ folder is not the one
# this box last deployed, run deploy_site.sh and remember what went out. run_mission.sh calls this after
# every successful pull, so a pushed edit of the site is live on the next cron fire with no paste.
#
#   agents/deploy/site_autodeploy.sh [run-name]   # deploy if site/ changed since this box's last deploy
#   agents/deploy/site_autodeploy.sh --now        # deploy the committed site/ now, whatever the try counter says
#   agents/deploy/site_autodeploy.sh --status     # what is committed vs deployed; never deploys
#
# Why a marker of the deployed tree, not "did this pull touch site/" (the 2026-11-11 hook): the run that
# pulls a new wrapper still executes the old one, so the push that added the hook was never deployed; and a
# deploy that failed (no token, Vercel down) was forgotten, because the next pull no longer touched site/.
# The marker is the git tree id of site/ at HEAD (agents/state/site_deployed.tree, gitignored): it changes
# exactly when a committed file under site/ changes.
#
# What the marker is allowed to mean: "the domain serves this commit's site/". So the deploy is told to
# stage from the COMMIT (SITE_DEPLOY_FROM_COMMIT=1 — a hand edit or a dead run's leftovers in the checkout
# never go live under a commit's name) and to exit 0 only when the domain serves every staged file byte for
# byte (SITE_DEPLOY_STRICT=1 — the CLI returning 0 is not proof: a blocked deployment or a domain parked
# elsewhere also "succeeds"). The marker is written only after that.
#
# A tree that keeps failing is tried 3 times (one per run), then left alone until site/ changes again —
# with one Telegram line saying so; --now is the hand retry, and it clears that state when it succeeds.
# A mission run always gets exit 0: the site must never cost a mission its run. --now exits with the deploy's code.
set -uo pipefail
DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"; AGENTS_DIR="$(dirname "$DEPLOY_DIR")"; VAULT_DIR="$(dirname "$AGENTS_DIR")"
cd "$VAULT_DIR" || exit 0
STATE="$AGENTS_DIR/state"; MARK="$STATE/site_deployed.tree"; TRIES_F="$STATE/site_deploy.attempts"
MAX_TRIES=3
ts() { date -u +%FT%TZ; }

MODE=run; NAME=site
case "${1:-}" in
  --status) MODE=status ;;
  --now)    MODE=now; NAME="${2:-by hand}" ;;
  -*)       # deploy_site.sh's no-deploy flag is --check: a guessed flag here must never mean "deploy"
            echo "usage: site_autodeploy.sh [run-name] | --now | --status   (unknown option $1 — nothing was deployed)"; exit 0 ;;
  "")       ;;
  *)        NAME="$1" ;;
esac

# the committed site/, by content: empty when this is not a git checkout or the commit has no site/ folder
TREE="$(git rev-parse --verify -q HEAD:site 2>/dev/null || true)"
DEPLOYED=""; [[ -f "$MARK" ]] && DEPLOYED="$(tr -d '[:space:]' < "$MARK" 2>/dev/null | cut -c1-64 || true)"
TRIES=0
if [[ -n "$TREE" && -f "$TRIES_F" ]]; then
  T_TREE=""; T_N=""
  read -r T_TREE T_N < "$TRIES_F" 2>/dev/null || true
  # 10#: "08" passes a digits check and is not a number to bash
  [[ "$T_TREE" == "$TREE" && "$T_N" =~ ^[0-9]{1,3}$ ]] && TRIES=$((10#$T_N))
fi

if [[ $MODE == status ]]; then
  LAST="nothing yet"; [[ -n "$DEPLOYED" ]] && LAST="tree ${DEPLOYED:0:12}"
  if [[ -z "$TREE" ]]; then echo "site: no committed site/ folder here (not a git checkout, or nothing to deploy)"
  elif [[ "$DEPLOYED" == "$TREE" ]]; then echo "site: in step — this box last deployed the committed site/ (tree ${TREE:0:12})"
  elif (( TRIES >= MAX_TRIES )); then echo "site: NOT deployed — the committed site/ (tree ${TREE:0:12}) failed $TRIES deploys and waits for the next site edit; by hand: bash agents/deploy/site_autodeploy.sh --now"
  else echo "site: the committed site/ (tree ${TREE:0:12}) is not deployed from this box yet (last deployed: $LAST; failed tries on this tree: $TRIES) — the next run deploys it"
  fi
  exit 0
fi

if [[ -z "$TREE" ]]; then
  [[ $MODE == now ]] && echo "site: no committed site/ folder here (not a git checkout, or nothing to deploy)"
  exit 0
fi
if [[ $MODE == run ]]; then
  if [[ "$DEPLOYED" == "$TREE" ]]; then
    # a try counter while the box is in step is about a tree that is no longer committed (the edit was
    # reverted): drop it, or the same edit coming back later would find its three tries already spent
    [[ -f "$TRIES_F" ]] && rm -f "$TRIES_F"
    exit 0
  fi
  (( TRIES >= MAX_TRIES )) && exit 0
fi
mkdir -p "$STATE" 2>/dev/null || true

# one deploy at a time: a hand --now while a mission run is inside its deploy would deploy twice, lose a
# try or send the give-up line twice. fd 8 — fd 9 is the mission lock this process inherits from the wrapper
if command -v flock >/dev/null 2>&1 && { : >> "$STATE/site_deploy.lock"; } 2>/dev/null; then
  exec 8>>"$STATE/site_deploy.lock"
  flock -n 8 || { echo "[$(ts)] $NAME: a site deploy is already running on this box — skipped"; exit 0; }
fi

if [[ $MODE == now ]]; then echo "[$(ts)] $NAME: deploying the committed site/ now (tree ${TREE:0:12})"
else echo "[$(ts)] $NAME: site/ is not the tree this box last deployed — deploying the agency site (try $((TRIES + 1)) of $MAX_TRIES)"; fi
# 8>&-: the deploy's children must not hold the lock past this script
SITE_DEPLOY_FROM_COMMIT=1 SITE_DEPLOY_STRICT=1 timeout "${SITE_DEPLOY_TIMEOUT_S:-300}" bash "$DEPLOY_DIR/deploy_site.sh" 8>&-; RC=$?
if [[ $RC -eq 0 ]]; then
  if { printf '%s\n' "$TREE" > "$MARK.tmp" && mv -f "$MARK.tmp" "$MARK"; } 2>/dev/null; then
    rm -f "$TRIES_F"
    echo "[$(ts)] $NAME: agency site deployed (site tree ${TREE:0:12})"
  else
    echo "[$(ts)] $NAME: agency site deployed (site tree ${TREE:0:12}) but the marker $MARK could not be written — every run will deploy again until agents/state is writable by this user"
  fi
elif [[ $MODE == now ]]; then
  echo "[$(ts)] $NAME: deploy_site.sh failed (rc=$RC) — the site stays as it was; the lines above say why"
  exit "$RC"
else
  TRIES=$((TRIES + 1))
  { printf '%s %s\n' "$TREE" "$TRIES" > "$TRIES_F.tmp" && mv -f "$TRIES_F.tmp" "$TRIES_F"; } 2>/dev/null \
    || echo "[$(ts)] $NAME: the failed try could not be recorded in $TRIES_F — agents/state is not writable by this user, so this will be retried on every run"
  echo "[$(ts)] $NAME: deploy_site.sh failed (rc=$RC) — the site stays as it was (try $TRIES of $MAX_TRIES)"
  if (( TRIES >= MAX_TRIES )); then
    python3 agents/notify.py --title "agency site ⚠️ not deployed" \
      --text "The edit of site/ in the vault is NOT live: the deploy failed $MAX_TRIES runs in a row (last rc=$RC), and the box stops trying until site/ changes again. On the VPS, after fixing the cause: bash agents/deploy/site_autodeploy.sh --now — its output says why it fails (VERCEL_TOKEN missing or expired in agents/deploy/clawbot.env is the usual cause; rc=2 means it deployed but the domain does not serve it)." || true
  fi
fi
exit 0
