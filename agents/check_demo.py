#!/usr/bin/env python3
"""Prove a deployed demo works before it goes in an email — every link, photo,
phone number and map on the LIVE page, the way the prospect will tap it
(the owner, 2026-10-30: "fully functional and clickable for them too, just like
it would be on their site").

  python3 agents/check_demo.py https://blue-oak.preview.youragency.com "03 - CLIENTS/blue-oak/demo.json"

Fetches the page on public DNS (lib/safefetch), then checks: it is HTML and
carries the business name; every #anchor has its section; every tel: is a full
number and every mailto: an address; every https link answers (no 4xx / 5xx,
no dead host); every photo and the map load; the page shows a phone or an
email, and the address when the spec has it (missing hours only warn); no section is a
blank spot (no words, no photo). Prints
DEMO_OK=<url> … or DEMO_BROKEN=<n> with one line per problem, and records the
verdict in agents/state/demo_checks.jsonl — send_email.py refuses a demo link
with no passing check in the last outreach.tiers.demo_check_hours (24), so
nothing unverified reaches a prospect. Email addresses are masked in the
output; the record keeps only the host.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from lib.state import STATE_DIR, now_iso  # noqa: E402

CHECKS_LOG = STATE_DIR / "demo_checks.jsonl"
PAGE_BYTES = 3 * 1024 * 1024
ASSET_BYTES = 12 * 1024 * 1024
LINK_BYTES = 256 * 1024          # enough to know a page answers; a bigger body is still an answer
MAX_LINKS = 40
ADDR_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
MASK = lambda s: ADDR_RE.sub("[address]", s)  # noqa: E731


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


# ── the fetch (public DNS, size and time guards; never this box's resolver) ───
def _get(url: str, max_bytes: int, prefixes=None, wall: int = 15):
    """(status, content_type, body|None, error). A body over max_bytes is still an
    answer (status 200, body None); 4xx/5xx come back as the status."""
    from lib.safefetch import safe_get, UnsafeURL
    try:
        final, data, ctype = safe_get(url, max_bytes=max_bytes, wall_seconds=wall, allowed_prefixes=prefixes)
        return 200, ctype, data, ""
    except UnsafeURL as e:
        msg = str(e)
        if "exceeds" in msg:
            return 200, "", None, ""
        if "content-type not allowed" in msg:
            return 200, msg.split(":")[-1].strip(), None, "wrong type"
        return 0, "", None, msg
    except Exception as e:
        resp = getattr(e, "response", None)
        code = getattr(resp, "status_code", None)
        if code:
            return int(code), "", None, f"HTTP {code}"
        return 0, "", None, f"{type(e).__name__}"


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []
        self.imgs: list[str] = []
        self.frames: list[str] = []
        self.styles: list[str] = []
        self.ids: set[str] = set()
        self.text: list[str] = []
        self.title = ""
        self._in_title = False
        self.marks: list[str] = []         # data-mark3d: the 3D mark's script, relative to the page
        self._code = 0                     # inside <script>/<style>: code and data, never the page's words
        self.sections: list[dict] = []     # {"id", "chars", "imgs"} — a blank spot is a section with neither
        self._open: list[int] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(a["id"])
        if a.get("data-mark3d"):
            self.marks.append(a["data-mark3d"].strip())
        if tag in ("script", "style"):
            self._code += 1
        if tag == "section":
            self.sections.append({"id": a.get("id") or "", "chars": 0, "imgs": 0})
            self._open.append(len(self.sections) - 1)
        if tag == "a" and a.get("href") is not None:
            self.links.append(a["href"].strip())
        elif tag == "img" and a.get("src"):
            self.imgs.append(a["src"].strip())
            if self._open:
                self.sections[self._open[-1]]["imgs"] += 1
        elif tag == "iframe" and a.get("src"):
            self.frames.append(a["src"].strip())
        elif tag == "link" and "stylesheet" in (a.get("rel") or "") and a.get("href"):
            self.styles.append(a["href"].strip())
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._code = max(0, self._code - 1)
        if tag == "title":
            self._in_title = False
        elif tag == "section" and self._open:
            self._open.pop()

    def handle_data(self, data):
        if self._code:
            return                         # a script's JSON or a stylesheet is not text a visitor reads
        if self._in_title:
            self.title += data
        self.text.append(data)
        if self._open:
            self.sections[self._open[-1]]["chars"] += len(data.strip())


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def _digits(s: str) -> str:
    d = re.sub(r"\D", "", s or "")
    return d[1:] if len(d) == 11 and d.startswith("1") else d


def check(url: str, spec_path: str | None = None) -> dict:
    """The verdict: {ok, url, host, problems, warnings, links, images, name}."""
    problems: list[str] = []
    warnings: list[str] = []
    spec = {}
    if spec_path:
        try:
            spec = json.loads(Path(spec_path).read_text())
        except Exception as e:
            problems.append(f"cannot read the spec {spec_path}: {type(e).__name__}")
    status, ctype, body, err = _get(url, PAGE_BYTES, ("text/html",), wall=25)
    if status != 200 or body is None:
        problems.append(f"the page did not answer with HTML ({err or ctype or 'empty'})")
        return {"ok": False, "url": url, "host": host_of(url), "problems": problems, "warnings": warnings,
                "links": 0, "images": 0, "name": str(spec.get("name") or "")}
    page = _Page()
    try:
        page.feed(body.decode("utf-8", errors="replace"))
    except Exception as e:
        problems.append(f"the page does not parse as HTML ({type(e).__name__})")
    text = _flat(" ".join(page.text))
    name = str(spec.get("name") or "").strip()
    if name and _flat(name) not in text and _flat(name) not in _flat(page.title):
        problems.append(f"the business name \"{name}\" is not on the page")
    if "[[" in text or "lorem ipsum" in text:
        problems.append("placeholder text is still on the page")

    # anchors, phones, emails, outside links
    seen: set[str] = set()
    n_links = 0
    for href in page.links:
        if href in seen:
            continue
        seen.add(href)
        n_links += 1
        if href.startswith("#"):
            tgt = href[1:]
            if tgt and tgt != "top" and tgt not in page.ids:
                problems.append(f"the link to #{tgt} goes nowhere (no section with that id)")
        elif href.lower().startswith("tel:"):
            if len(_digits(href[4:])) < 10:
                problems.append(f"a phone link is not a full number ({href[4:][:20]})")
        elif href.lower().startswith("mailto:"):
            if not ADDR_RE.fullmatch(href[7:].split("?")[0].strip()):
                problems.append("an email link does not hold a real address")
        elif href.lower().startswith(("http://", "https://")):
            if len(seen) > MAX_LINKS:
                warnings.append(f"more than {MAX_LINKS} links — the rest were not fetched")
                break
            st, _, _, e = _get(href, LINK_BYTES, None, wall=12)
            if st >= 400 or (st == 0 and e):
                problems.append(f"the link {MASK(href)[:90]} does not work ({e or 'HTTP ' + str(st)})")
        elif href in ("", "/"):
            continue
        else:
            problems.append(f"the link {MASK(href)[:60]} is neither a section, a phone, an email nor https")
    # photos, the map, the fonts
    n_imgs = 0
    for src in dict.fromkeys(page.imgs):
        n_imgs += 1
        full = urljoin(url, src)
        st, ct, _, e = _get(full, ASSET_BYTES, ("image/",), wall=20)
        if st != 200 or e:
            problems.append(f"the photo {src[:70]} does not load ({e or 'HTTP ' + str(st)})")
    for src in dict.fromkeys(page.frames):
        full = urljoin(url, src)
        st, _, _, e = _get(full, LINK_BYTES, None, wall=15)
        if st >= 400 or (st == 0 and e):
            problems.append(f"the map / embed {MASK(full)[:80]} does not load ({e or 'HTTP ' + str(st)})")
    for href in dict.fromkeys(page.styles):
        full = urljoin(url, href)
        st, _, _, e = _get(full, LINK_BYTES, None, wall=15)
        if st >= 400 or (st == 0 and e):
            problems.append(f"the stylesheet {full[:80]} does not load ({e or 'HTTP ' + str(st)})")
    # the 3D mark: its script and three.js beside it (deploy_demo.sh stages both into 3d/) — without them the
    # page still shows the flat mark, but the build promised the 3D one
    for src in dict.fromkeys(page.marks):
        for part in (src, urljoin(src, "three.module.min.js")):
            full = urljoin(url, part)
            st, ct, _, e = _get(full, ASSET_BYTES, None, wall=20)
            if st != 200 or e or "html" in (ct or "").lower():
                problems.append(f"the 3D mark's script {part[:60]} does not load ({e or ct or 'HTTP ' + str(st)}) — redeploy with "
                                f"agents/deploy/deploy_demo.sh (it stages agents/logo3d into 3d/)")

    # the facts a visitor needs, as the spec gives them
    tels = [_digits(h[4:]) for h in page.links if h.lower().startswith("tel:")]
    mails = [h for h in page.links if h.lower().startswith("mailto:")]
    if not tels and not mails:
        problems.append("no way to reach them on the page — no phone link, no email link")
    visit = next((s for s in (spec.get("sections") or []) if isinstance(s, dict) and s.get("type") == "visit"), {})
    if visit.get("phone") and _digits(str(visit["phone"])) not in tels:
        problems.append("the phone from the spec is not a tappable link on the page")
    if visit.get("address"):
        first = _flat(str(visit["address"]).split("\n")[0])
        if first and first not in text:
            problems.append("the address from the spec is not on the page")
        if not any("maps" in h for h in page.links) and not page.frames:
            warnings.append("an address but no map or directions link")
    elif spec:
        warnings.append("no address in the spec — if they have a storefront it belongs on the page; a service business can say its area in visit.extra")
    if spec and not visit.get("hours"):
        warnings.append("no hours in the spec — if they publish any, put them on the page")
    for sec in page.sections:
        if sec["chars"] < 40 and sec["imgs"] == 0:
            problems.append(f"the section #{sec['id'] or '?'} is a blank spot — no words and no photo; fill it with something real or leave it out")
    if n_imgs == 0:
        warnings.append("no photos on the page")
    return {"ok": not problems, "url": url, "host": host_of(url), "problems": problems, "warnings": warnings,
            "links": n_links, "images": n_imgs, "name": name}


def record(v: dict, spec_path: str | None) -> dict:
    rec = {"ts": now_iso(), "url": v["url"], "host": v["host"], "ok": v["ok"], "problems": [MASK(p) for p in v["problems"]],
           "links": v["links"], "images": v["images"], "spec": spec_path or ""}
    CHECKS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with CHECKS_LOG.open("a") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def newest_checks() -> dict[str, dict]:
    """The newest check record per host, whatever its age or verdict (send_queue.py uses it to
    keep a demo whose last check FAILED out of the queue until it passes again)."""
    out: dict[str, dict] = {}
    try:
        for line in CHECKS_LOG.read_text().splitlines():
            try:
                r = json.loads(line)
            except Exception:
                continue
            h = r.get("host")
            if h and (h not in out or str(r.get("ts", "")) > str(out[h].get("ts", ""))):
                out[h] = r
    except FileNotFoundError:
        pass
    return out


def latest_pass(url: str, hours: int) -> dict | None:
    """The NEWEST check of this demo's host inside `hours` — returned only if it
    passed. A failure after an earlier pass means the page broke since; the
    newest word is the one that counts."""
    host = host_of(url if "//" in url else "https://" + url)
    if not host:
        return None
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    newest = None
    try:
        for line in CHECKS_LOG.read_text().splitlines():
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("host") == host and str(r.get("ts", "")) >= cutoff and (newest is None or r["ts"] > newest["ts"]):
                newest = r
    except FileNotFoundError:
        return None
    return newest if newest and newest.get("ok") else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url", help="the deployed demo (FINAL_URL from alias_demo.sh)")
    ap.add_argument("spec", nargs="?", help="03 - CLIENTS/<slug>/demo.json — the facts the page must show")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    url = a.url.strip()
    if not re.match(r"^https?://", url):
        print("give the demo URL with https://")
        return 1
    v = check(url, a.spec)
    rec = record(v, a.spec)
    if a.json:
        print(json.dumps(rec, indent=2))
        return 0 if v["ok"] else 2
    for w in v["warnings"]:
        print(f"WARN: {MASK(w)}")
    if v["ok"]:
        print(f"DEMO_OK={url} links={v['links']} images={v['images']} — every link, photo, phone and map works; recorded for send_email.py")
        return 0
    for p in v["problems"]:
        print(f"BROKEN: {MASK(p)}")
    print(f"DEMO_BROKEN={len(v['problems'])} problem(s) at {url} — fix the spec or the deploy, redeploy, run this again; send_email.py refuses it until it passes")
    return 2


if __name__ == "__main__":
    sys.exit(main())
