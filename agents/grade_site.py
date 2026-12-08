#!/usr/bin/env python3
"""Grade a local business's website — the outreach hook + qualifier.

A concrete score gives the pitch its opening line ("your site scored 38/100 on
mobile — here's a rebuild I made you"). It also qualifies: a low grade = a hot
prospect worth a demo; an A-grade site = skip, they don't need us.

Dependency-light (requests + stdlib). Checks the things a small-business owner
actually feels: is it mobile-friendly, is it secure, is it modern, is it slow,
can a customer find the phone/menu/hours. Returns a 0-100 score, an A-F grade,
and a list of plain-English problems to name in the outreach.

  python3 agents/grade_site.py https://somerestaurant.com
  python3 agents/grade_site.py --json https://somerestaurant.com

Exit 0 with a grade; exit 3 if the site is unreachable (which is itself a
finding — a broken/parked site is the hottest lead there is).
"""
from __future__ import annotations
import argparse
import json
import re
import socket
import sys
import time

import requests

from lib.safefetch import safe_get, UnsafeURL, BrotliUnavailable, MOBILE_UA

MAX_BYTES = 6 * 1024 * 1024  # cap the HTML we'll read (finding 10)
STUB_BYTES = 1500            # under this, a page is probably a redirect/frame stub — grade what it points at


def _try_fetch(url: str):
    """(final_url, html, size_kb, elapsed) or raises. Uses SSRF/size/time guards.
    Fetched as an iPhone: that's where customers find a restaurant, and some
    sites only serve the viewport tag / mobile layout to a mobile UA (six
    false "not mobile-friendly" findings before this, 2026-09)."""
    t0 = time.time()
    final, content, ctype = safe_get(url, max_bytes=MAX_BYTES, wall_seconds=20, ua=MOBILE_UA)
    elapsed = time.time() - t0
    return final, content.decode("utf-8", errors="replace"), len(content) // 1024, elapsed


EMBED_HOSTS = ("googletagmanager.com", "google.com", "youtube.com", "youtube-nocookie.com", "vimeo.com",
               "facebook.com", "instagram.com", "maps.", "doubleclick.net", "recaptcha.net")


def _visible_text(html: str) -> str:
    """Text a visitor can read: no script/style/noscript, no <template> (a
    slider's unrendered markup), no <textarea> default text, and no element
    carrying the hidden attribute (best effort — CSS display:none is left to
    the render confirmation)."""
    h = re.sub(r"(?is)<(script|style|noscript|template|textarea).*?</\1>", " ", html)
    h = re.sub(r"(?is)<(\w+)\b[^>]*\shidden(?=[\s>=/])[^>]*>.*?</\1>", " ", h)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).strip()


def _stub_target(html: str, base_url: str):
    """If the page is a tiny redirect/frameset stub, the URL it hands visitors to.
    A meta refresh or a JS location jump always counts; a frame/iframe counts
    only when it IS the page (almost no visible text) and isn't an analytics /
    map / video embed."""
    if len(html) > STUB_BYTES:
        return None
    target = None
    for tag in re.findall(r"<meta\b[^>]*>", html, re.I):
        if re.search(r"http-equiv\s*=\s*[\"']?refresh", tag, re.I):
            m = re.search(r"content\s*=\s*[\"']?\s*\d+\s*;\s*url\s*=\s*[\"']?([^\"'>\s]+)", tag, re.I)
            if m:
                target = m.group(1); break
    if not target:
        m = re.search(r"(?:window\.|document\.|top\.)?location(?:\.href)?\s*=\s*[\"']([^\"']+)[\"']", html, re.I)
        if m:
            target = m.group(1)
    if not target and len(_visible_text(html)) < 200:
        body = re.sub(r"(?is)<noscript.*?</noscript>", " ", html)
        m = re.search(r"<i?frame\b[^>]+src\s*=\s*[\"']?([^\"'>\s]+)", body, re.I)
        if m and not any(e in m.group(1).lower() for e in EMBED_HOSTS):
            target = m.group(1)
    if not target:
        return None
    target = target.strip()
    if target.startswith("about:") or target.startswith("javascript:") or target.startswith("#"):
        return None
    return requests.compat.urljoin(base_url, target)


def _classify_https_failure(e: Exception) -> tuple[str, int, bool]:
    """Why did https fail while http worked? → (finding text, points, verified).
    Only a REFUSED port or a broken certificate is a fact about their site; a
    timeout from this datacenter proves nothing (false "No HTTPS" ×3, 2026-09)."""
    if isinstance(e, requests.exceptions.SSLError):
        return ("HTTPS is broken — the certificate doesn't match the domain or has expired, so "
                "browsers show a full-page 'Your connection is not private' warning first.", 20, True)
    msg = str(e).lower()
    if "refused" in msg or "connection reset" in msg:
        return "No HTTPS — browsers show visitors a 'Not secure' warning.", 20, True
    return ("HTTPS did not answer from this server (unverified — could be a datacenter block); "
            "the http:// version was graded instead.", 0, False)


from lib.dns import doh_status as _doh_status


def _dns_dead(host: str):
    """Is the domain REALLY gone? True = both the local resolver and public DoH say
    NXDOMAIN. False = it resolves somewhere. None = local says no but the public
    cross-check failed — unverifiable, never pitchable.

    Why the cross-check: on 2026-09-01 this VPS's resolver returned false NXDOMAIN
    for three healthy domains and the machine nearly pitched live businesses as
    dead. A local resolver alone is not evidence."""
    try:
        socket.getaddrinfo(host, None)
        return False
    except OSError:
        pass
    doh = _doh_status(host)
    if doh is True:
        return False
    if doh is False:
        return True
    return None


def _unreachable_result(url: str, bare: str, e: Exception) -> dict:
    """Classify WHY the fetch failed before anyone pitches "your site is down".

    Learned live 2026-08-19: two healthy sites on a host that blocks datacenter
    IPs graded F/0 from the VPS while serving fine to real customers. A false
    "your site is broken" kills a cold pitch on contact, so only two failure
    modes may ever be pitched as the site's fault:
      * the server ANSWERED with 404/410 (a served not-found is a content fact)
      * DNS doesn't resolve at all (dead for everyone, everywhere)
    Everything else — timeouts, refused connections, 403/429/5xx bot-blocking —
    is "unreachable FROM THIS SERVER" and gets grade '?' with an explicit
    do-not-pitch warning.
    """
    host = bare.split("/")[0].split(":")[0]
    if isinstance(e, BrotliUnavailable):
        return {"url": url, "score": None, "grade": "?", "reachable": True, "verified_down": False,
                "unverified": True,
                "findings": ["The site answered, but only in Brotli compression, which this server cannot "
                             "decode (python3 -m pip install --user brotli). NOT a fact about their site — "
                             "do not pitch; re-grade once brotli is installed."]}
    resp = getattr(e, "response", None)
    code = getattr(resp, "status_code", None)
    if code in (404, 410):
        return {"url": url, "score": 5, "grade": "F", "reachable": True,
                "verified_down": True,
                "findings": [f"Their URL answers but returns HTTP {code} — the page is "
                             "gone for every visitor who clicks it."],
                "pitch": f"The website on your listings returns an error ({code}) — "
                         "anyone who clicks it hits a dead page."}
    dead = _dns_dead(host)
    if dead is True:
        return {"url": url, "score": 0, "grade": "F", "reachable": False,
                "verified_down": True,
                "findings": ["Domain does not resolve (NXDOMAIN from BOTH the local resolver "
                             "and a public DNS-over-HTTPS resolver) — the address on their "
                             "listings points nowhere, for every customer."],
                "pitch": "The web address on your listings is dead — customers who "
                         "click it get nothing."}
    if dead is None:
        return {"url": url, "score": None, "grade": "?", "reachable": False,
                "verified_down": False,
                "findings": ["This server's resolver says the domain doesn't exist, but the "
                             "public-DNS cross-check could not be completed — this box has "
                             "returned false NXDOMAIN on healthy sites before."],
                "pitch": "DO NOT pitch 'your site is down' — re-check from a phone first, "
                         "or skip this prospect."}
    detail = f"HTTP {code}" if code else type(e).__name__
    return {"url": url, "score": None, "grade": "?", "reachable": False,
            "verified_down": False,
            "findings": [f"Could not load the site FROM THIS SERVER ({detail}) but DNS "
                         "resolves — this does NOT prove it's down for customers; some "
                         "hosts block datacenter IPs."],
            "pitch": "DO NOT pitch 'your site is down' from this result — verify from "
                     "a second network (a phone) first, or skip this prospect."}


PLACEHOLDERS = ["slide title", "write your caption here", "lorem ipsum", "your text here",
                "insert text here", "click here to edit", "add your text", "sample text",
                "this is a paragraph. click here"]   # not "coming soon": real businesses say that

_SINCE_RE = re.compile(r"\b(?:since|est\.?|established|founded|serving [a-z ,]+ since|family[- ]owned since)\s*(?:in\s*)?((?:18|19|20)\d\d)\b", re.I)
_YEARS_RE = re.compile(r"\b(?:over|more than|celebrating|for|our)?\s*(\d{2,3})\+?\s+years(?: in business| of (?:service|experience|business))?\b", re.I)
_DOLLARS_RE = re.compile(r"\$\s?(?:\d{1,3}(?:,\d{3})+|\d{2,6})(?:\.\d\d)?\b")   # $2,500 · $65 · $1,200.00 — not $5
# where a business keeps its facts — including the words a bridal studio, a
# winery or an inn actually use ("the designer", "investment", "visit")
_SIGNAL_LINK_RE = re.compile(r"about|history|story|contact|price|pricing|rates|investment|services|book|reserv|menu|order|"
                             r"hours|location|visit|directions|tasting|rooms|catalog|designer|studio|bio|team|who[-_ ]?we|"
                             r"faq|info|policies|wholesale|schedule|appointment", re.I)
# pages that are pictures, not facts — never worth a fetch for signals
_SKIP_LINK_RE = re.compile(r"gallery|portfolio|photo|image|slideshow|video|blog|news|press|sitemap|privacy|terms|login|cart|"
                           r"\.(?:pdf|jpe?g|png|gif|webp|svg|zip|mp4|mov)(?:$|\?)", re.I)
_LINK_RE = re.compile(r'<a\b[^>]*href\s*=\s*["\']?([^"\'#>\s]+)["\']?[^>]*>(.*?)</a>', re.I | re.S)
_AREA_RE = re.compile(r'<area\b[^>]*href\s*=\s*["\']?([^"\'#>\s]+)["\']?[^>]*?(?:alt\s*=\s*["\']([^"\']*)["\'])?[^>]*>', re.I)
_COPY_RE = re.compile(r"(?:©|&copy;|copyright)\s*(?:\(c\)\s*)?((?:19|20)\d\d)(?:\s*[-–]\s*((?:19|20)\d\d))?", re.I)
_OLD_BUILD = [("<table", 4, "table layout"), ('name="generator" content="microsoft frontpage', 1, "FrontPage"),
              ("dreamweaver", 1, "Dreamweaver"), ("<font ", 3, "<font> tags"), ("charset=iso-8859-1", 1, "iso-8859-1"),
              ("<frameset", 1, "frameset"), ("<marquee", 1, "marquee"), (".swf", 1, "Flash"), ("<center>", 3, "<center> tags")]
_MONEY_WORDS = ["reserv", "book now", "book online", "booking", "order online", "order now", "add to cart", "checkout",
                "deposit", "gift card", "rates", "price", "tasting fee", "per night",
                "per person", "appointment", "schedule", "tickets", "membership", "csa", "wholesale", "catering",
                "estimate", "free quote", "get a quote"]


def established(html: str, low: str) -> dict:
    """Is this a real business that once invested in its site and let it age?
    That profile buys; a parked domain or a hobby page that never cared does
    not (learned across 45 cold sends: the one client was a 15-year farm with
    a CSA deposit page behind a broken certificate). Returns what was seen —
    the year it says it started, the money-moving words on the page, the
    old-build tells — and one honest boolean. Never scored, never pitched as
    "your site looks old": the tells are for TARGETING only."""
    from datetime import date
    year = date.today().year
    since = None
    m = _SINCE_RE.search(html)
    if m:
        since = int(m.group(1))
    else:
        m = _COPY_RE.search(html)
        if m and m.group(2):            # "© 2004-2019" — the first year is when it began
            since = int(m.group(1))
        else:
            m = _YEARS_RE.search(html)  # "celebrating 40 years", "over 25 years in business"
            if m and 5 <= int(m.group(1)) <= 150:
                since = year - int(m.group(1))
    if since and not (1850 <= since <= year):
        since = None
    signals = []
    if since and year - since >= 10:
        signals.append(f"since {since} ({year - since} yrs)")
    money = [w for w in _MONEY_WORDS if w in low]
    if _DOLLARS_RE.search(html):
        money.insert(0, "$ prices on the page")
    if money:
        signals.append("money words: " + ", ".join(money[:4]))
    if "tel:" in low or re.search(r"\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}", low):
        signals.append("phone on page")
    if re.search(r"\b\d{2,5} [a-z0-9. ]+ (?:st|street|rd|road|ave|avenue|hwy|highway|blvd|lane|ln|dr|drive|way)\b", low):
        signals.append("street address")
    old_build = [name for tag, n, name in _OLD_BUILD if low.count(tag) >= n]
    if m := _COPY_RE.search(html):
        last = int(m.group(2) or m.group(1))
        if year - last >= 3:
            old_build.append(f"copyright stuck at {last}")
    # established = it has been around AND money moves through it (or it says so
    # in two independent ways). A phone number alone is not a business.
    strong = sum(1 for sg in signals if sg.startswith("since") or sg.startswith("money"))
    return {"since": since, "signals": signals, "old_build": old_build,
            "established": strong >= 1 and len(signals) >= 2}


def site_pages(html: str, base: str) -> list[tuple[str, str]]:
    """Every same-host page linked from this one, in document order, as
    (url, link text) — <a> links and image-map <area>s alike (Dreamweaver navs
    are often image maps). Off-site, mailto/tel, anchors and the page itself
    are dropped; each url once."""
    from urllib.parse import urljoin, urlsplit
    try:
        host = urlsplit(base).netloc.lower().removeprefix("www.")
    except Exception:
        return []
    found = [(m.group(1), re.sub(r"<[^>]+>", " ", m.group(2))) for m in _LINK_RE.finditer(html)]
    found += [(m.group(1), m.group(2) or "") for m in _AREA_RE.finditer(html)]
    out, seen = [], {base.rstrip("/")}
    for href, text in found:
        href = href.strip()
        if not href or href.lower().startswith(("mailto:", "tel:", "javascript:", "data:")):
            continue
        u = urljoin(base, href).split("#")[0].rstrip("/")
        try:
            if urlsplit(u).netloc.lower().removeprefix("www.") != host:
                continue
        except Exception:
            continue
        if u in seen:
            continue
        seen.add(u); out.append((u, " ".join(text.split())))
    return out


def signal_pages(html: str, base: str, limit: int = 2) -> list[str]:
    """The pages where a business keeps its facts — about / the designer,
    contact / visit, prices / investment / rates, services, booking — by the
    words in the link or its text; when no link says any of that, the first
    non-picture pages instead (a six-page site is read either way). An old
    hand-built site is a splash plus a nav; "since 1983" and the price list
    live one click in (cojecekernamdadezz.com graded with no signals off its
    front page, 2026-09-15). Never off-site, at most `limit`."""
    pages = [(u, t) for u, t in site_pages(html, base) if not (_SKIP_LINK_RE.search(u) or _SKIP_LINK_RE.search(t))]
    named = [u for u, t in pages if _SIGNAL_LINK_RE.search(u.rsplit("/", 1)[-1]) or _SIGNAL_LINK_RE.search(t)]
    out = named[:limit]
    if len(out) < limit:
        out += [u for u, _ in pages if u not in out][:limit - len(out)]
    return out


def grade(url: str, _depth: int = 0, keep_html: bool = False) -> dict:
    """keep_html=True adds the fetched page (first 300 KB) as "html" for contact
    extraction (sweep.py) so a directory sweep never fetches a site twice."""
    findings = []
    notes = []      # unverified observations — reported, never scored, never pitched
    score = 100
    bare = url[url.find("://") + 3:] if "://" in url else url

    # (finding 13) ALWAYS try https first — whatever scheme the listing gave us —
    # then fall back to http before declaring unreachable: an http-only site is
    # a real prospect, not a dead one, and an http:// listing is not proof of "no HTTPS".
    https_err = None
    try:
        final, html, size_kb, elapsed = _try_fetch("https://" + bare)
    except Exception as e1:
        https_err = e1
        try:
            final, html, size_kb, elapsed = _try_fetch("http://" + bare)
        except (UnsafeURL, Exception) as e:
            return _unreachable_result(url, bare, e)

    # a 400-byte frameset / meta-refresh stub is not the site — grade what it hands
    # visitors to; if THAT is dead, the visitor sees a blank page (verified fact)
    target = _stub_target(html, final) if _depth < 2 else None
    if target and target.rstrip("/") != final.rstrip("/"):
        inner = grade(target, _depth + 1, keep_html=keep_html)
        if inner.get("verified_down"):
            return {"url": final, "score": 5, "grade": "F", "reachable": True, "verified_down": True,
                    "stub_target": target,
                    "findings": [f"Their front page is a {len(html)}-byte redirect/frame stub pointing at "
                                 f"{target}, which is dead — every visitor sees a blank page."] + inner.get("findings", []),
                    "pitch": "Your web address loads a blank page — it forwards to an address that no longer exists."}
        if inner.get("reachable") and inner.get("score") is not None:
            inner["stub_target"] = target
            inner["findings"] = [f"Front page is a redirect/frame stub → graded the real page {target}"] + inner["findings"]
            inner["page_url"] = inner.get("page_url") or target
            inner["url"] = final
            return inner
        # target unverifiable: fall through and grade the stub honestly as a stub
        notes.append(f"Front page is a redirect/frame stub → {target} (could not verify the target from this server)")

    low = html.lower()

    def fail(pts, msg):
        nonlocal score
        score -= pts
        findings.append(msg)

    # 1. HTTPS — a browser "Not secure" warning scares customers off. Only a
    # refused port or a broken cert is THEIR fact; a timeout here is not.
    if not final.startswith("https"):
        if https_err is not None:
            text, pts, _verified = _classify_https_failure(https_err)
            if pts:
                fail(pts, text)
            else:
                notes.append(text)   # unverified: never a pitch line, never points
        else:
            fail(20, "No HTTPS — browsers show visitors a 'Not secure' warning.")
    # 2. Mobile viewport — the single biggest tell of an old site
    if not re.search(r"""name\s*=\s*(["']?)viewport\1""", low):
        fail(25, "Not mobile-friendly (no viewport tag) — looks broken on phones, "
                 "where most people find restaurants.")
    # 3. Speed / weight
    if elapsed > 4:
        fail(12, f"Slow to load ({elapsed:.1f}s) — visitors leave before it opens.")
    if size_kb > 3000:
        fail(8, f"Very heavy page ({size_kb//1000}MB) — burns mobile data, loads slowly.")
    # 3b. Template placeholder text still on the page — the owner never finished
    # setting it up, and every visitor can see that. The strongest hook after a
    # broken certificate (the Dalton Family Inn demo was pitched on exactly this).
    # visible text only: a slider theme ships "Slide title" inside a <script>
    # template or a comment, and nine of one sweep's placeholder findings were
    # false on exactly that (2026-09-17). The mission still confirms it RENDERS.
    vis = _visible_text(re.sub(r"(?s)<!--.*?-->", " ", html)).lower()
    ph = [t for t in PLACEHOLDERS if t in vis]
    if ph:
        fail(25, f"Template placeholder text still showing ({', '.join(repr(t) for t in ph[:2])}) — "
                 "visitors can see the site was never finished (confirm it renders, not just sits in the source).")
    # 4. Modern build signals — old sites lean on tables / flash / dated builders
    if "<table" in low and low.count("<table") > 3:
        fail(10, "Built with old table-based layout — dated look, breaks on mobile.")
    if any(x in low for x in ["frontpage", "wix.com/website-builder", "godaddy site builder",
                              "geocities", "flash"]):
        fail(6, "Built on a dated site-builder template — generic, hard to stand out.")
    # 5. Can a customer actually DO anything?
    if "tel:" not in low:
        fail(8, "No tappable phone number — a phone user can't just tap to call.")
    if not any(w in low for w in ["menu", "hours", "reserv", "book", "order"]):
        fail(8, "No visible menu / hours / booking — the things customers came for.")
    # 6. Social proof / freshness
    if not any(w in low for w in ["instagram", "facebook", "yelp"]):
        fail(4, "No social links — no easy way to see reviews or recent photos.")
    # 7. Title / basic SEO
    if "<title" not in low or re.search(r"<title>\s*</title>", low):
        fail(6, "Missing or empty page title — hurts Google ranking.")

    score = max(0, min(100, score))
    letter = ("A" if score >= 90 else "B" if score >= 80 else "C" if score >= 70
              else "D" if score >= 55 else "F")
    est = established(html, low)
    # a thin front page is not a verdict on the business: read the pages where
    # the facts live before deciding nobody is home
    looked = []
    # depth 1 is a stub's real page (the old sites we want are exactly the ones
    # whose root is a redirect to /home.html — cojecekernamdadezz.com graded its
    # real page with the follow switched off, 2026-09-15); deeper never happens
    if _depth <= 1 and len(est["signals"]) < 2:
        blob = html
        for u in signal_pages(html, final):
            try:
                _, more, _, _ = _try_fetch(u)
            except Exception:
                continue
            blob += "\n" + more
            looked.append(u)
        if looked:
            deeper = established(blob, blob.lower())
            est = {**deeper, "old_build": est["old_build"]}   # the build tells stay the FRONT page's
    # The one-line hook for the email, built from the worst finding.
    pitch = (findings[0] if findings else
             "Your site is solid — a cinematic refresh would make it unforgettable.")
    out = {"url": final, "page_url": final, "score": score, "grade": letter, "reachable": True,
           "load_seconds": round(elapsed, 1), "size_kb": size_kb,
           "findings": findings, "notes": notes, "pitch": pitch,
           # who buys: a business that once paid for a site and let it age, with
           # money moving through it now (see established()); the mission ranks these first
           "since": est["since"], "business_signals": est["signals"], "looked_at": looked,
           "pages": [u.split("//", 1)[-1].split("/", 1)[-1] or "/" for u, _ in site_pages(html, final)][:12],
           "old_build": est["old_build"], "established": est["established"],
           "vintage": bool(est["established"] and est["old_build"] and letter in ("C", "D", "F"))}
    if keep_html:
        out["html"] = html[:300_000]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    g = grade(args.url)
    if args.json:
        print(json.dumps(g, indent=2))
    else:
        print(f"{g['url']}")
        sc = "—" if g["score"] is None else g["score"]
        tag = ""
        if g.get("verified_down"):
            tag = "  [VERIFIED DOWN — hot lead]"
        elif not g["reachable"] or g["grade"] == "?":
            tag = "  [UNVERIFIED — do not pitch site problems]"
        print(f"  SCORE: {sc}/100  ({g['grade']}){tag}")
        for f in g["findings"]:
            print(f"   • {f}")
        for n in g.get("notes") or []:
            print(f"   ◦ (unverified, not pitchable) {n}")
        print(f"  HOOK: {g['pitch']}")
    return 0 if g["reachable"] else 3


if __name__ == "__main__":
    sys.exit(main())
