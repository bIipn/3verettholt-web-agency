#!/usr/bin/env bash
# Deploy a demo from `03 - CLIENTS/<slug>/` to Vercel project <slug>-preview —
# from a STAGED copy that holds only the public files (index.html + assets).
# The folder itself also carries outreach.md, thread.md, draft/reply .txt
# (our research and the prospect's address), and `vercel deploy` uploads and
# SERVES every file it is pointed at. Never deploy the folder directly.
#
#   agents/deploy/deploy_demo.sh <slug>     → DEPLOY_URL=https://….vercel.app  (verified 200 + page title)
#
# Needs VERCEL_TOKEN (clawbot.env). Team scope comes from config
# client_sites.vercel_team_id. Prints DEPLOY_FAILED=<why> otherwise; never
# prints the token.
set -uo pipefail
SLUG="${1:?slug}"
DEPLOY_DIR="$(cd "$(dirname "$0")" && pwd)"; VAULT_DIR="$(dirname "$(dirname "$DEPLOY_DIR")")"
cd "$VAULT_DIR"
[[ -f "$DEPLOY_DIR/clawbot.env" ]] && { set -a; source "$DEPLOY_DIR/clawbot.env"; set +a; }
[[ -n "${VERCEL_TOKEN:-}" ]] || { echo "DEPLOY_FAILED=VERCEL_TOKEN not set (agents/deploy/clawbot.env)"; exit 1; }
# api.vercel.com unreachable from the box (2026-11-12) → pin a Vercel edge for this run only (vercel_reach.sh)
if [[ -f "$DEPLOY_DIR/vercel_reach.sh" ]]; then source "$DEPLOY_DIR/vercel_reach.sh"
else vercel_reach() { :; }; vercel_fetch() { local o="$1" u="$2" c; shift 2; c="$(curl -sS -L -o "$o" -w '%{http_code}' "$@" "$u" 2>/dev/null)"; echo "${c:-000}"; }; fi
vercel_reach || true
SRC="03 - CLIENTS/$SLUG"
[[ -f "$SRC/index.html" ]] || { echo "DEPLOY_FAILED=$SRC/index.html missing"; exit 1; }
PROJECT="${SLUG}-preview"
SCOPE="$(python3 -c 'import yaml; print((yaml.safe_load(open("agents/config.yaml")).get("client_sites") or {}).get("vercel_team_id") or "")' 2>/dev/null || true)"
# the title's first 40 characters, spaces squeezed and trimmed: a short title ("Muwgpi") must not end in the space
# its newline became, or the served page — "<title>Muwgpi</title>" — never matches and a good deploy reads as failed
MARKER="$(grep -oE '<title>[^<]+' "$SRC/index.html" | head -1 | sed 's/<title>//' | tr -s ' \n\t' ' ' | cut -c1-40 | sed 's/^ *//; s/ *$//')"

STAGE="$(mktemp -d -t "demo-${SLUG}-XXXX")"; trap 'rm -rf "$STAGE"' EXIT
# public files only: html/css/js, images, fonts, vercel.json — never .md/.txt/.vercel
( cd "$SRC" && find . -type f \
    \( -name '*.html' -o -name '*.htm' -o -name '*.css' -o -name '*.js' -o -name '*.mjs' -o -name '*.svg' \
       -o -name '*.png' -o -name '*.jpg' -o -name '*.jpeg' -o -name '*.webp' -o -name '*.gif' -o -name '*.avif' \
       -o -name '*.ico' -o -name '*.woff' -o -name '*.woff2' -o -name '*.ttf' -o -name '*.otf' \
       -o -name '*.mp4' -o -name '*.webm' -o -name 'vercel.json' -o -name 'robots.txt' -o -name 'site.webmanifest' \) \
    -not -path '*/.*' -not -ipath './inbox/*' -not -ipath './notes/*' -not -ipath '*/notes/*' -print0 \
  | while IFS= read -r -d '' f; do mkdir -p "$STAGE/$(dirname "$f")"; cp "$f" "$STAGE/$f"; done )
# the 3D mark's runtime (three.js + logo3d.js) lives once in agents/logo3d, never in a client folder: a page that
# carries a mark gets it staged into 3d/ here, so every deploy is self-contained on its own domain
if grep -q 'data-mark3d=' "$STAGE/index.html" 2>/dev/null; then
  mkdir -p "$STAGE/3d" && cp "agents/logo3d/logo3d.js" "agents/logo3d/three.module.min.js" "$STAGE/3d/" \
    || { echo "DEPLOY_FAILED=the page has a 3D mark but agents/logo3d/ (logo3d.js, three.module.min.js) could not be staged"; exit 1; }
fi
N="$(find "$STAGE" -type f | wc -l)"
echo "== staging $SRC → $PROJECT ($N public files; notes, drafts and the thread stay home)"

cd "$STAGE"
vercel link --yes --project "$PROJECT" ${SCOPE:+--scope "$SCOPE"} --token "$VERCEL_TOKEN" >/dev/null 2>&1 \
  && OUT="$(vercel deploy --prod --yes ${SCOPE:+--scope "$SCOPE"} --token "$VERCEL_TOKEN" 2>&1)" \
  || OUT="$(vercel deploy --prod --yes --name "$PROJECT" ${SCOPE:+--scope "$SCOPE"} --token "$VERCEL_TOKEN" 2>&1)"
RC=$?
URL="$(echo "$OUT" | grep -oE 'https://[a-z0-9.-]+\.vercel\.app' | tail -1)"
cd "$VAULT_DIR"
if [[ $RC -ne 0 || -z "$URL" ]]; then
  echo "DEPLOY_FAILED=vercel rc=$RC: $(echo "$OUT" | tail -1 | sed "s#${VERCEL_TOKEN}#[token]#g" | cut -c1-160)"; exit 1
fi
for u in "$URL" "https://$PROJECT.vercel.app"; do
  BODY="$(mktemp)"; CODE="$(vercel_fetch "$BODY" "$u" --max-time 20 -A 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X)')"; [[ -n "$CODE" ]] || CODE=000
  if [[ "$CODE" == "200" ]] && tr -s ' \n\t' ' ' < "$BODY" | grep -qF "$MARKER"; then rm -f "$BODY"; echo "DEPLOY_URL=$u"; exit 0; fi
  rm -f "$BODY"
done
echo "DEPLOY_FAILED=$URL deployed but did not serve the page title (status $CODE) — do not email this link"
exit 1
