#!/usr/bin/env python3
"""Sweep a directory vein — grade hundreds of sites and pull their contact
emails in minutes, so prospecting keeps ahead of a budget that grows daily.

The agent finds the vein (a trade association member list, a farm directory,
a chamber roster) and hands the site URLs to this script. It grades every one
with grade_site.py (mobile UA, https-first, stub-following, public-DNS
NXDOMAIN cross-check), pulls emails and phones off the page and off an obvious
contact/about page, and prints the qualified ones first: verified-down sites,
then C-or-worse grades that have an email. The agent then RCPT-verifies the
emails (verify_mailbox.py), researches the hook, and writes to the backlog.

  python3 agents/sweep.py --urls urls.txt [--concurrency 4] [--limit 300] [--out results.jsonl] [--verify]
  python3 agents/sweep.py --url https://somebusiness.com

urls.txt: one URL or bare domain per line; # comments allowed. --verify runs
an SMTP RCPT probe on each email found (slower; only when the list is short).
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import grade_site  # noqa: E402
from lib.safefetch import safe_get, MOBILE_UA  # noqa: E402

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Deliberate obfuscation only: an explicit [at]/(at)/{at} token, or a bare " at "
# when the domain is ALSO obfuscated with [dot]/(dot)/" dot ". Plain prose like
# "find us at yelp.com" or "located at Sonora. We open" never matches.
OBF_TOKEN_RE = re.compile(r"([A-Za-z0-9._%+-]+)\s*(?:\[at\]|\(at\)|\{at\})\s*([A-Za-z0-9-]+(?:\s*(?:\[dot\]|\(dot\)|\{dot\}| dot |\.)\s*[A-Za-z0-9-]+)+)", re.I)
OBF_WORD_RE = re.compile(r"([A-Za-z0-9._%+-]+)\s+at\s+([A-Za-z0-9-]+(?:\s*(?:\[dot\]|\(dot\)|\{dot\}| dot )\s*[A-Za-z0-9-]+)+)", re.I)
PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?([2-9]\d{2})\)?[\s.-]?(\d{3})[\s.-]?(\d{4})(?!\d)")
JUNK_EMAIL = re.compile(r"\.(png|jpe?g|gif|svg|webp|css|js|woff2?)$|@(example|wixpress|wix|squarespace|godaddy|"
                        r"weebly|shopify|domain|email|yourdomain)\b|sentry\.io|ingest\.|^(noreply|no-reply|donotreply)@|@2x|"
                        r"^[0-9a-f]{24,}@", re.I)
ROLE_LOCAL = ("info", "contact", "hello", "office", "admin", "sales", "orders", "booking", "reservations", "inquiries", "enquiries")
CONTACT_HINT = re.compile(r"contact|about|reach|visit|find-us|location", re.I)
ASSET_RE = re.compile(r"\.(css|js|png|jpe?g|gif|svg|webp|ico|woff2?|pdf|xml|json)(\?|$)|/wp-content/|/wp-includes/|/plugins/|/assets/|/static/", re.I)


def _host(url: str) -> str:
    return re.sub(r"^www\.", "", (urlparse(url).netloc or "").lower())


def extract_contacts(html: str, base_url: str) -> dict:
    """{emails: [...], phones: [...], contact_links: [...]} from one page."""
    from urllib.parse import unquote
    emails, seen = [], set()
    for m in re.finditer(r'href\s*=\s*["\']mailto:([^"\'?]+)', html, re.I):
        for e in unquote(m.group(1)).split(","):
            e = e.strip().lower()
            if EMAIL_RE.fullmatch(e) and e not in seen and not JUNK_EMAIL.search(e):
                seen.add(e); emails.append(e)
    text = re.sub(r"<[^>]+>", " ", html)
    for e in EMAIL_RE.findall(text):
        e = e.strip(".").lower()
        if e not in seen and not JUNK_EMAIL.search(e):
            seen.add(e); emails.append(e)
    for rx in (OBF_TOKEN_RE, OBF_WORD_RE):
        for m in rx.finditer(text):
            dom = re.sub(r"\s*(?:\[dot\]|\(dot\)|\{dot\}| dot )\s*", ".", m.group(2), flags=re.I).replace(" ", "")
            e = f"{m.group(1)}@{dom}".lower()
            if e not in seen and not JUNK_EMAIL.search(e) and EMAIL_RE.fullmatch(e):
                seen.add(e); emails.append(e)
    phones, pseen = [], set()
    for m in re.finditer(r'href\s*=\s*["\']tel:([^"\']+)', html, re.I):
        d = re.sub(r"\D", "", m.group(1))[-10:]
        if len(d) == 10 and d not in pseen:
            pseen.add(d); phones.append(f"{d[:3]}-{d[3:6]}-{d[6:]}")
    for a, b, c in PHONE_RE.findall(text):
        d = a + b + c
        if d not in pseen:
            pseen.add(d); phones.append(f"{a}-{b}-{c}")
    links = []
    for m in re.finditer(r'href\s*=\s*["\']([^"\'#]+)', html, re.I):
        href = m.group(1).strip()
        if not CONTACT_HINT.search(href) or href.lower().startswith(("mailto:", "tel:", "javascript:")) or ASSET_RE.search(href):
            continue
        full = urljoin(base_url, href)
        if _host(full) == _host(base_url) and full not in links:
            links.append(full)
    return {"emails": emails, "phones": phones[:3], "contact_links": links[:3]}


def _fetch_text(url: str) -> str:
    try:
        _, content, ctype = safe_get(url, max_bytes=2_000_000, wall_seconds=15, ua=MOBILE_UA)
        return content.decode("utf-8", errors="replace") if ctype.startswith("text/") else ""
    except Exception:
        return ""


def rank_row(r: dict):
    """Who to write to first: a real business whose once-paid-for site aged out
    (vintage), then an established business with a broken site, then the
    verified-down list, then everything else by score. An email beats a phone,
    and an email on an operator the targeting rail allows (google) beats one
    the rail refuses — those rows sink to the bottom with a SKIP tag."""
    return (1 if r.get("targeting") == "skip" else 0,
            0 if r.get("vintage") else 1 if r.get("established") else 2 if r.get("verified_down") else 3,
            0 if r.get("emails") else 1,
            r.get("score") if isinstance(r.get("score"), int) else 101)


def annotate_operators(results: list[dict], resolve: bool = True, limit: int = 150) -> None:
    """Who runs the mail behind every email a qualified row carries (ramp's MX
    cache, filled on public DNS for up to `limit` new domains), and the
    targeting verdict for the row: 'ok' when some email is on an allowed
    operator (or unknown), 'skip' when every email is on one the rail refuses.
    Done AFTER the sweep, single-threaded: resolve_operators rewrites the cache
    file and must not race the worker pool."""
    import ramp
    doms = []
    for r in results:
        if r.get("qualified"):
            for e in r.get("emails", []):
                d = e.rsplit("@", 1)[-1].lower()
                if d and d not in doms:
                    doms.append(d)
    if resolve and doms:
        try:
            ramp.resolve_operators(doms, limit=limit)
        except Exception as e:
            print(f"(operator lookups skipped: {type(e).__name__})", file=sys.stderr)
    allowed = ramp.targeting_operators()
    for r in results:
        if not r.get("emails"):
            continue
        ops = {e: ramp.operator_for(e) for e in r["emails"]}
        r["operators"] = ops
        if allowed:
            fine = [e for e, op in ops.items() if op in allowed or op.startswith("unresolved")]
            r["targeting"] = "ok" if fine else "skip"
            r["emails_allowed"] = fine
        else:
            r.pop("targeting", None); r.pop("emails_allowed", None)


def sweep_one(url: str, verify: bool = False) -> dict:
    url = url.strip()
    if not url:
        return {}
    g = grade_site.grade(url, keep_html=True)
    html = g.pop("html", "") or ""
    base = g.get("page_url") or g.get("url") or url   # the page the HTML came from (after any stub)
    c = extract_contacts(html, base) if html else {"emails": [], "phones": [], "contact_links": []}
    if not c["emails"] and c["contact_links"]:
        for link in c["contact_links"][:2]:
            more = extract_contacts(_fetch_text(link), link)
            for e in more["emails"]:
                if e not in c["emails"]:
                    c["emails"].append(e)
            for p in more["phones"]:
                if p not in c["phones"]:
                    c["phones"].append(p)
            if c["emails"]:
                c["contact_page"] = link
                break
    reachable_grade = g.get("grade") in ("C", "D", "F")
    g.update({"input": url, "emails": c["emails"][:5], "phones": c["phones"][:3],
              "contact_page": c.get("contact_page", ""),
              "role_emails": [e for e in c["emails"][:5] if e.split("@")[0] in ROLE_LOCAL],
              "qualified": bool(g.get("verified_down")) or (bool(g.get("reachable")) and reachable_grade),
              "email_reachable": bool(c["emails"])})
    if verify and c["emails"]:
        try:
            import verify_mailbox
            g["rcpt"] = {e: verify_mailbox.probe(e)["verdict"] for e in c["emails"][:3]}
        except Exception as e:
            g["rcpt"] = {"error": str(e)[:80]}
    g.pop("findings_full", None)
    return g


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--urls", help="file with one URL/domain per line")
    ap.add_argument("--url", help="a single URL")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--limit", type=int, default=300)
    ap.add_argument("--out", help="write JSON lines here (default: agents/state/out/sweep-<stamp>.jsonl)")
    ap.add_argument("--verify", action="store_true", help="RCPT-probe each email found (slow)")
    ap.add_argument("--no-operators", action="store_true",
                    help="skip the MX lookups that name who runs each email's mail (the targeting rail reads them)")
    a = ap.parse_args()
    urls = []
    if a.url:
        urls = [a.url]
    elif a.urls:
        for line in Path(a.urls).read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                urls.append(line)
    if not urls:
        print("need --url or --urls"); return 1
    seen, uniq = set(), []
    for u in urls:
        key = re.sub(r"^https?://", "", u.lower()).rstrip("/")
        if key not in seen:
            seen.add(key); uniq.append(u)
    if len(uniq) > a.limit:
        print(f"(limiting to the first {a.limit} of {len(uniq)} URLs — raise --limit to sweep more)", file=sys.stderr)
        uniq = uniq[:a.limit]
    if not a.out:
        from datetime import datetime, timezone
        from lib.state import STATE_DIR
        (STATE_DIR / "out").mkdir(parents=True, exist_ok=True)
        a.out = str(STATE_DIR / "out" / f"sweep-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.jsonl")
    results = []
    with ThreadPoolExecutor(max_workers=max(1, a.concurrency)) as ex, open(a.out, "w") as fh:
        futs = {ex.submit(sweep_one, u, a.verify): u for u in uniq}
        for n, f in enumerate(as_completed(futs), 1):
            try:
                r = f.result()
            except Exception as e:
                r = {"input": futs[f], "error": f"{type(e).__name__}: {str(e)[:100]}", "qualified": False}
            if r:
                results.append(r)
                fh.write(json.dumps(r, ensure_ascii=False) + "\n"); fh.flush()
                print(f"  [{n}/{len(uniq)}] {r.get('input', '')[:50]:<50} {('DOWN' if r.get('verified_down') else r.get('grade', '?')):<4} {len(r.get('emails', []))} email(s)", file=sys.stderr)
    # who runs each email's mail — the targeting rail (outreach.targeting.operators)
    # decides from it, so the agent sees SKIP here instead of at send time
    if not a.no_operators:
        annotate_operators(results)
        with open(a.out, "w") as fh:
            for r in results:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"results: {a.out}")
    # summary: the ones worth a human minute, best first
    q = sorted([r for r in results if r.get("qualified")], key=rank_row)
    skipped = sum(1 for r in q if r.get("targeting") == "skip")
    print(f"\nSWEPT {len(results)} · qualified {len(q)} · with email {sum(1 for r in q if r.get('emails'))} · "
          f"vintage {sum(1 for r in q if r.get('vintage'))} · established {sum(1 for r in q if r.get('established'))} · "
          f"verified-down {sum(1 for r in q if r.get('verified_down'))} · unverifiable '?' {sum(1 for r in results if r.get('grade') == '?')}"
          + (f" · SKIP (operator not targeted) {skipped}" if skipped else ""))
    for r in q[:60]:
        tag = "DOWN" if r.get("verified_down") else r.get("grade", "?")
        who = "VINTAGE" if r.get("vintage") else "estab." if r.get("established") else ""
        ops = r.get("operators") or {}
        shown = ", ".join(f"{e} ({ops[e].split(' (')[0]})" if e in ops else e for e in r.get("emails", [])[:2])
        print(f"  {tag:<4} {str(r.get('score', '-')):>3} {who:<7} {r.get('input', '')[:44]:<44} "
              f"{shown or ('☎ ' + ', '.join(r.get('phones', [])[:1]) if r.get('phones') else '(no contact found)')}"
              + (f"  [{r['since']}]" if r.get("since") else "")
              + ("  SKIP: no email on a targeted operator" if r.get("targeting") == "skip" else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
