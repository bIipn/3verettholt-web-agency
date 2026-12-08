#!/usr/bin/env bash
# Alias a Vercel deployment to a FIRST-PARTY demo hostname so the link in the
# cold email is on our own domain (spam filters distrust shared *.vercel.app
# links; a link that matches the From domain reads as a real business).
#
#   agents/deploy/alias_demo.sh <deployment-url> <slug>
#
# Prints exactly one FINAL_URL=... line the mission must use. If the alias or
# its certificate does not come up within ~90s, FINAL_URL falls back to the
# deployment URL and ALIAS_FAILED=<why> is printed — log that in the pickup
# file so the owner can check the DNS record:
#     Namecheap → Advanced DNS → CNAME  *.preview  →  cname.vercel-dns.com
set -uo pipefail
URL="${1:?deployment url}"; SLUG="${2:?slug}"
DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"; VAULT_DIR="$(dirname "$(dirname "$DEPLOY_DIR")")"
cd "$VAULT_DIR"
BASE="$(python3 -c 'import yaml; print((yaml.safe_load(open("agents/config.yaml")).get("demo_deploy") or {}).get("custom_domain") or "")')"
if [[ -z "$BASE" ]]; then echo "FINAL_URL=$URL"; echo "ALIAS_SKIPPED=no demo_deploy.custom_domain in config"; exit 0; fi
if [[ -z "${VERCEL_TOKEN:-}" ]]; then echo "FINAL_URL=$URL"; echo "ALIAS_FAILED=VERCEL_TOKEN not set"; exit 0; fi
# api.vercel.com unreachable from the box (2026-11-12) → pin a Vercel edge for this run only (vercel_reach.sh)
if [[ -f "$DEPLOY_DIR/vercel_reach.sh" ]]; then source "$DEPLOY_DIR/vercel_reach.sh"
else vercel_reach() { :; }; vercel_fetch() { local o="$1" u="$2" c; shift 2; c="$(curl -sS -L -o "$o" -w '%{http_code}' "$@" "$u" 2>/dev/null)"; echo "${c:-000}"; }; fi
vercel_reach || true
HOST="${SLUG}.${BASE}"
# the same team scope deploy_demo.sh deploys under — without it a token whose default scope differs
# aliases nothing, and FINAL_URL falls back to the shared *.vercel.app link
SCOPE="$(python3 -c 'import yaml; print((yaml.safe_load(open("agents/config.yaml")).get("client_sites") or {}).get("vercel_team_id") or "")' 2>/dev/null || true)"
OUT="$(vercel alias set "$URL" "$HOST" ${SCOPE:+--scope "$SCOPE"} --token "$VERCEL_TOKEN" 2>&1)"; RC=$?
if [[ $RC -ne 0 ]]; then
  echo "FINAL_URL=$URL"; echo "ALIAS_FAILED=vercel alias rc=$RC: $(echo "$OUT" | tail -1 | cut -c1-160)"; exit 0
fi
for i in 1 2 3 4 5 6 7 8 9; do
  CODE="$(vercel_fetch /dev/null "https://$HOST" --max-time 15)"
  if [[ "$CODE" == "200" ]]; then echo "FINAL_URL=https://$HOST"; echo "ALIAS_OK=$HOST"; exit 0; fi
  sleep 10
done
echo "FINAL_URL=$URL"; echo "ALIAS_FAILED=https://$HOST not serving 200 after 90s (DNS/cert still provisioning?)"
exit 0
