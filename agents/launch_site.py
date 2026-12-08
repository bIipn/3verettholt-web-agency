#!/usr/bin/env python3
"""Put a paying client's finished site on THEIR domain — hands-off.

How a client site goes live (the whole model, so nobody has to ask the owner):

  * The site is hosted on OUR Vercel account in its own project, <slug>-site
    (the demo keeps living on <slug>-preview, untouched). Only the public
    files go up — index.html and its assets. The client folder also holds
    research notes, drafts and the thread with the client's address, and a
    Vercel deploy SERVES every file it is pointed at, so the deploy runs from
    a staged copy, never from the folder itself.
  * The client's domain stays registered where it already is, in THEIR name.
    Nobody buys a new domain, nobody transfers anything, nobody asks for a
    registrar password.
  * Two DNS records at their registrar (or wherever their nameservers say the
    DNS is edited) point the domain at the site:
        A      @      76.76.21.21
        CNAME  www    cname.vercel-dns.com
    plus one TXT record only when Vercel asks for proof of ownership
    (the domain is held in another Vercel account):
        TXT    _vercel   vc-domain-verify=…
  * The moment those records resolve, Vercel issues a Let's Encrypt
    certificate for the domain and renews it forever. No certificate is ever
    bought, uploaded or renewed by hand — the "wrong certificate" problem we
    pitch on disappears by construction.
  * Nameservers are NEVER changed (that would take their email down) and MX /
    TXT records that exist are never touched. Old A records for @ / www get
    replaced; nothing else moves.

What this tool does, so the reply mission can run delivery without a human:

  --deploy     stage the public files of `03 - CLIENTS/<slug>/`, deploy them to
               Vercel project <slug>-site (team scope from config), verify the
               deployment serves the page, attach <domain> + www.<domain>, ask
               Vercel whether it wants a verification TXT, then do --plan.
               Without --domain it deploys only and prints PUBLIC_URL= (the
               client has no domain yet) — for a client with a payment on
               file only. Under closing.pay_when_live, a client with NOTHING
               paid is REFUSED (exit 2) when no --domain is given, or when the
               domain does not resolve at all (a resolver answered NXDOMAIN:
               not registered, or lapsed; an unreachable resolver or SERVFAIL
               is not a reason). Pay when live is only for a business that
               already owns its domain; one that needs a domain (or a new
               business email — no code can see that, the missions carry it)
               pays half to start first: prepare_payment.py --stage first,
               then --deploy. (the owner, 2026-11-18)
  --plan       look the domain up — registrar (RDAP), where its DNS is edited
               (nameservers), whether it carries email (MX), what @ and www
               point at today — and write
                   03 - CLIENTS/<slug>/launch.md          the internal record
                   03 - CLIENTS/<slug>/launch-email.txt   the client email:
               plain English, their registrar's exact clicks, the records, two
               fallbacks if it's not their thing. The mission sends it with
               `send_email.py --reply`, which adds the signature and footer.
  --check      is the domain serving OUR page over https, www included? Prints
               exactly one  LIVE=https://<domain>  or
               NOT_LIVE_YET=https://<domain> reason=…  (the reason names the
               exact state: dns_not_pointed / proxied / not_attached /
               not_verified / cert_pending / www_pending / …)
  --check-all  cron (the 30-min reply gate): poll every launch in flight and
               record + notify the owner the first time one goes live
  --release <slug>
               pay when live, the last step: the client was sent the unpaid
               notice and its date has come with nothing paid. Removes
               <domain> and www.<domain> from the Vercel project (never the
               project, never a deployment), records stage `released` and
               prints RELEASED=<domain> — or RELEASE_FAILED=… / REFUSED. It
               refuses when ANY payment for the slug is on file (a paid client
               is never released) and unless check_payments.py confirms the
               notice's date has come. Their domain's old records (A @ and
               www, kept from the first --plan: `old_records()`) bring their
               old site back; the notice already told them so.
  --pending    JSON per step the reply mission owes: email_dns_steps,
               nudge_dns, nudge_www, announce_live, and ask_review — ONCE per
               paying client, 14 days after the you're-live note (how is it
               going, the Google review link, an introduction, may I quote
               you); never to someone opted out or held, never while they wait
               on an answer from us
  --status / --mark <slug> emailed|announced|www_nipbiz|dns_nipbiz|review_asked|abandoned

  python3 agents/launch_site.py --slug hollis-organic-farm --domain hollisfarm.com --deploy \
      --first-name Dana --business "Hollis Organic Farm"

State: agents/state/launches.jsonl (append-only events, gitignored). Stages
only move forward (planned → deployed → attach_failed → attached → emailed →
live → announced; abandoned and released end it), so a later re-deploy for the
tweak round never re-triggers the hand-over. A released launch comes back only
through --deploy with a payment on file (they paid after all). Needs
VERCEL_TOKEN for --deploy, --release and the attach/verify questions in
--check; DNS is read from public resolvers. Never prints the token.
"""
from __future__ import annotations
import argparse
import html as htmllib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import requests

from lib.config import CFG
from lib.dns import doh_query
from lib.safefetch import MOBILE_UA
from lib.state import STATE_DIR, append_jsonl, now_iso

HERE = Path(__file__).resolve().parent
VAULT = HERE.parent
CLIENTS = VAULT / "03 - CLIENTS"
LAUNCHES = STATE_DIR / "launches.jsonl"

_DEF = {"project_pattern": "{slug}-site", "apex_ip": "76.76.21.21", "www_cname": "cname.vercel-dns.com",
        "vercel_team_id": "", "require_pro": True, "check_days": 60}
CS = {**_DEF, **(CFG.get("client_sites") or {})}
VERCEL_APEX_IPS = {"76.76.21.21", "216.198.79.1"}
VERCEL_API = "https://api.vercel.com"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
# hosts a client cannot point at us: site builders and shared platforms
BUILDER_HOSTS = ("godaddysites.com", "squarespace.com", "wixsite.com", "wix.com", "weebly.com", "myshopify.com",
                 "business.site", "turbifysites.com", "wordpress.com", "webflow.io", "github.io", "netlify.app",
                 "vercel.app", "pages.dev", "carrd.co", "strikingly.com", "sites.google.com", "godaddy.com",
                 "yolasite.com", "webnode.com", "jimdosite.com", "hostingersite.com")
STAGES = ["planned", "deployed", "attach_failed", "attached", "emailed", "live", "announced"]  # forward-only
DNS_NUDGE_DAYS = 4   # a paid client who has not touched their records gets ONE nudge this far in
REVIEW_ASK_DAYS = 14  # the one "how is it going" + review + introduction note, this long after the you're-live note
TERMINAL = "abandoned"
# a launch that ends: closed by hand (abandoned), or its domain taken off our hosting for non-payment (released)
TERMINALS = (TERMINAL, "released")
MARKS = ("emailed", "announced", "www_nipbiz", "dns_nipbiz", "review_asked", "abandoned")
# what may leave the client folder for the public deployment
DEPLOY_EXT = {".html", ".htm", ".css", ".js", ".mjs", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif",
              ".ico", ".woff", ".woff2", ".ttf", ".otf", ".mp4", ".webm", ".xml"}
DEPLOY_NAMES = {"vercel.json", "robots.txt", "manifest.json", "site.webmanifest", "favicon.ico"}


# ── inputs ────────────────────────────────────────────────────────────────────
def norm_domain(raw: str) -> str:
    """hollisfarm.com from 'https://www.HollisFarm.com/about'. Refuses our own
    domains, *.vercel.app and site-builder hosts — a launch must be on a domain
    the CLIENT owns."""
    d = (raw or "").strip().lower()
    d = re.sub(r"^[a-z]+://", "", d)
    d = d.split("/")[0].split("?")[0].split("#")[0].split(":")[0].rstrip(".")
    if d.startswith("www."):
        d = d[4:]
    if not DOMAIN_RE.match(d):
        raise ValueError(f"not a domain: {raw!r}")
    ours = {str((CFG.get("agency_site") or {}).get("domain") or "").strip().lower(),
            str((CFG.get("demo_deploy") or {}).get("custom_domain") or "").strip().lower()}
    ours.discard("")
    for o in ours:
        if d == o or d.endswith("." + o):
            raise ValueError(f"{d} is OUR domain, not a client's")
    for b in BUILDER_HOSTS:
        if d == b or d.endswith("." + b):
            raise ValueError(f"{d} is a site-builder / platform host, not a domain the client owns — "
                             f"they need their own domain first (playbook §5 'no domain yet')")
    return d


def check_slug(slug: str) -> str:
    s = (slug or "").strip().lower()
    if not SLUG_RE.match(s):
        raise ValueError(f"bad slug {slug!r} (lowercase letters, digits, dashes)")
    return s


def client_dir(slug: str) -> Path:
    return CLIENTS / slug


def _ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "")


def site_title(slug: str) -> str:
    html = (client_dir(slug) / "index.html").read_text(errors="replace")
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    t = _ws(m.group(1) if m else "").strip()
    if not t:
        raise ValueError(f"03 - CLIENTS/{slug}/index.html has no <title> — the live check needs one")
    return t


def title_marker(slug: str) -> str:
    """First 40 chars of the raw title (whitespace collapsed); the served body
    is collapsed the same way before the substring test."""
    return site_title(slug)[:40]


def business_from_title(slug: str) -> str:
    t = htmllib.unescape(site_title(slug))
    return re.split(r"\s+[—–|·-]\s+", t, maxsplit=1)[0].strip() or t


def project_name(slug: str) -> str:
    return str(CS["project_pattern"]).format(slug=slug)


def our_address() -> str:
    try:
        from lib import mailboxes as M
        p = M.primary()
        if p and p.get("address"):
            return p["address"]
    except Exception:
        pass
    return "hey@" + str((CFG.get("agency_site") or {}).get("domain") or "youragency.com")


# ── DNS / registrar (read-only, public resolvers only) ───────────────────────
def _answers(j, rtype_num: int) -> list[str]:
    out = []
    for a in (j or {}).get("Answer") or []:
        if a.get("type") == rtype_num:
            out.append(str(a.get("data", "")).strip().rstrip(".").lower())
    return out


def _answered(j) -> bool:
    """A resolver answered with a real verdict (NOERROR or NXDOMAIN). SERVFAIL /
    REFUSED / no answer = could not verify, never 'no record'."""
    return isinstance(j, dict) and j.get("Status") in (0, 3)


def dns_snapshot(domain: str) -> dict:
    """What the public internet sees for @ and www today. *_verified=False when
    a resolver could not be reached or failed (never treat that as 'no record')."""
    a = doh_query(domain, "A")
    w = doh_query("www." + domain, "A")
    m = doh_query(domain, "MX")
    n = doh_query(domain, "NS")
    return {
        "verified": _answered(a) and _answered(w) and _answered(m),
        "apex_verified": _answered(a), "www_verified": _answered(w), "mx_verified": _answered(m),
        "nx": bool(a and a.get("Status") == 3),
        "apex_a": _answers(a, 1), "apex_cname": _answers(a, 5),
        "www_a": _answers(w, 1), "www_cname": _answers(w, 5),
        "mx": [d.split()[-1] for d in _answers(m, 15) if d.split()],
        "ns": _answers(n, 2),
    }


def _vcard_fn(entity: dict) -> str:
    try:
        for item in (entity.get("vcardArray") or [None, []])[1]:
            if item and item[0] == "fn":
                return str(item[3]).strip()
    except Exception:
        pass
    return ""


def rdap_lookup(domain: str) -> dict:
    """Registrar + nameservers from the public RDAP bootstrap. {} when unreachable."""
    try:
        r = requests.get(f"https://rdap.org/domain/{domain}", timeout=15,
                         headers={"accept": "application/rdap+json", "user-agent": MOBILE_UA})
        if r.status_code != 200:
            return {}
        j = r.json()
    except Exception:
        return {}
    out = {"registrar": "", "nameservers": [], "status": []}
    for e in j.get("entities") or []:
        roles = [str(x).lower() for x in (e.get("roles") or [])]
        if "registrar" in roles:
            out["registrar"] = _vcard_fn(e) or out["registrar"]
    out["nameservers"] = sorted({str(n.get("ldhName") or "").lower().rstrip(".")
                                 for n in (j.get("nameservers") or []) if n.get("ldhName")})
    out["status"] = [str(s) for s in (j.get("status") or [])]
    return out


# where the DNS records are EDITED is decided by the nameservers (a GoDaddy
# domain on Cloudflare DNS is edited at Cloudflare); the registrar name from
# RDAP is the fallback and the "log in at" hint.
_HOSTS = [  # key, nameserver substrings, registrar-name substrings
    ("godaddy", (".domaincontrol.com",), ("godaddy",)),
    ("namecheap", (".registrar-servers.com",), ("namecheap",)),
    ("cloudflare", (".ns.cloudflare.com",), ("cloudflare",)),
    ("squarespace", (".squarespacedns.com",), ("squarespace",)),
    ("networksolutions", (".worldnic.com",), ("network solutions", "web.com")),
    ("turbify", (".yahoo.com", "turbify"), ("turbify", "yahoo")),
    ("wix", (".wixdns.net",), ("wix",)),
    ("bluehost", (".bluehost.com",), ("bluehost", "fastdomain")),
    ("hostgator", (".hostgator.com",), ("hostgator", "launchpad")),
    ("ionos", ("ui-dns.", "ionos"), ("ionos", "1&1")),
    ("hover", (".hover.com",), ("hover",)),
    ("dreamhost", (".dreamhost.com",), ("dreamhost",)),
    ("namecom", (".name.com",), ("name.com",)),
    ("porkbun", (".porkbun.com",), ("porkbun",)),
    ("register", (".register.com",), ("register.com",)),
    ("hostinger", ("hostinger",), ("hostinger",)),
    ("siteground", ("siteground",), ("siteground",)),
    ("aws", ("awsdns",), ("amazon",)),
    ("vercel", ("vercel-dns",), ()),
    ("wordpress", (".wordpress.com",), ("automattic",)),
]


def dns_host(nameservers, registrar: str = "") -> str:
    ns_list = [str(n).lower() for n in (nameservers or [])]
    ns = " ".join(ns_list)
    reg = (registrar or "").lower()
    # Google's ns-cloud nameservers serve both the old Google Domains (now
    # Squarespace) and Google Cloud DNS; only the registrar name tells them apart
    if ".googledomains.com" in ns:
        return "squarespace" if ("google" in reg or "squarespace" in reg or not reg) else "generic"
    for key, hints, _ in _HOSTS:
        if any(h in ns for h in hints):
            return key
    if ns_list:
        return "generic"   # DNS lives somewhere we don't recognise — never send them to the registrar's panel
    for key, _, hints in _HOSTS:
        if any(h in reg for h in hints):
            return key
    return "generic"


# label · login page · where the records live · the clicks · how to hand us
# access instead (None = that registrar has no delegate feature we trust)
REGISTRARS = {
    "godaddy": dict(
        label="GoDaddy", login="https://sso.godaddy.com", where="the domain's DNS page",
        steps=["Sign in at sso.godaddy.com, open My Products, and click DNS next to the domain "
               "(or Domain Portfolio → the domain → the DNS tab).",
               "Find the A record whose Name is @ and click the pencil: set Value to 76.76.21.21. "
               "If there is no A record for @, click Add New Record → Type A, Name @, Value 76.76.21.21.",
               "Find the record whose Name is www: make it Type CNAME, Value cname.vercel-dns.com "
               "(add it the same way if it is missing).",
               "Delete any other A or AAAA records for @ or www (GoDaddy's 'Parked' ones), then Save."],
        delegate="GoDaddy has a built-in way to let me do it without ever sharing your password: "
                 "Account Settings → Delegate Access → Invite to Access → my email, access level "
                 "'Domains Only'. You can remove me the minute it is done."),
    "namecheap": dict(
        label="Namecheap", login="https://ap.www.namecheap.com", where="Advanced DNS → Host Records",
        steps=["Sign in at namecheap.com, open Domain List, click Manage next to the domain, then the "
               "Advanced DNS tab.",
               "Under Host Records: Add New Record → A Record, Host @, Value 76.76.21.21, TTL Automatic.",
               "Add New Record → CNAME Record, Host www, Value cname.vercel-dns.com.",
               "Delete the parking rows (a 'URL Redirect Record' for @, and any CNAME for www pointing at "
               "parkingpage.namecheap.com), then click the green check marks to save. Leave the Mail "
               "Settings dropdown exactly as it is."],
        delegate=None),
    "cloudflare": dict(
        label="Cloudflare", login="https://dash.cloudflare.com", where="DNS → Records",
        steps=["Sign in at dash.cloudflare.com, click the domain, then DNS → Records.",
               "Edit (or Add) the A record with Name @: IPv4 address 76.76.21.21, and switch the orange "
               "cloud OFF so it says 'DNS only'.",
               "Edit (or Add) the CNAME with Name www: Target cname.vercel-dns.com, also 'DNS only'.",
               "Delete any other A or AAAA records for @ or www, then Save."],
        delegate="Cloudflare can give me access without a password: Manage Account → Members → Invite → "
                 "my email, role 'DNS'. Remove me afterwards."),
    "squarespace": dict(
        label="Squarespace Domains (formerly Google Domains)", login="https://account.squarespace.com/domains",
        where="the domain's DNS settings",
        steps=["Sign in at account.squarespace.com, open Domains, click the domain, then DNS (or DNS "
               "settings).",
               "If there is a block called 'Squarespace Defaults', click the red trash can next to it "
               "and confirm (it asks for your password) — custom records can't be added while it is there. "
               "If there is no such block, skip this.",
               "Under Custom records, Add record: Host @, Type A, Data 76.76.21.21.",
               "Add record: Host www, Type CNAME, Data cname.vercel-dns.com. Then Save."],
        delegate=None),
    "networksolutions": dict(
        label="Network Solutions", login="https://www.networksolutions.com",
        where="Advanced DNS Records",
        steps=["Sign in at networksolutions.com → Account Manager → Domains → click the domain → "
               "Advanced Tools → Manage next to Advanced DNS Records.",
               "Click Edit A Records: set the row for @ (shown blank, 'none' or as the bare domain) to "
               "76.76.21.21 and remove any other A rows for @ or www. Continue, then Save Changes.",
               "Click Edit CNAME Records: set www to cname.vercel-dns.com (add it if missing). Continue, "
               "then Save Changes."],
        delegate=None),
    "turbify": dict(
        label="Turbify (formerly Yahoo Small Business)", login="https://www.turbify.com",
        where="Domain Control Panel → Advanced DNS Settings",
        steps=["Sign in at turbify.com → My Services → Domains → the domain → Manage Advanced DNS "
               "Settings (sometimes 'Domain Control Panel').",
               "Edit the A record for @ (their panel may call it 'none' or the bare domain): 76.76.21.21.",
               "Edit or add the CNAME for www: cname.vercel-dns.com.",
               "Save. Don't cancel anything at Turbify — your mailboxes live on that plan, and the email "
               "settings on that page stay exactly as they are."],
        delegate=None),
    "wix": dict(
        label="Wix", login="https://manage.wix.com/account/domains", where="Manage DNS Records",
        steps=["Sign in at wix.com → Domains → the ⋯ menu next to the domain → Manage DNS Records.",
               "A (Host): the row whose Host Name is your domain itself — Edit, Value 76.76.21.21, Save "
               "(remove any other rows for the bare domain).",
               "CNAME (Aliases): set www to cname.vercel-dns.com.",
               "Click Save Changes in the pop-up. If Wix warns the domain will disconnect from the Wix "
               "site, that is expected — the new site replaces it."],
        delegate=None),
    "bluehost": dict(
        label="Bluehost", login="https://www.bluehost.com/my-account/login", where="Domains → DNS",
        steps=["Sign in at bluehost.com → Domains → the domain → DNS (or Manage → DNS).",
               "Edit the A record whose Host is @: Points To 76.76.21.21.",
               "Edit or add the CNAME whose Host is www: Points To cname.vercel-dns.com.",
               "Remove any extra A records for @ or www, then Save."],
        delegate=None),
    "hostgator": dict(
        label="HostGator", login="https://portal.hostgator.com", where="Domains → Manage → DNS",
        steps=["Sign in at portal.hostgator.com → Domains → Manage next to the domain → the DNS (Zone) tab.",
               "Edit the A record for @: 76.76.21.21.",
               "Edit or add the CNAME for www: cname.vercel-dns.com.",
               "Remove other A records for @ or www, then Save."],
        delegate=None),
    "ionos": dict(
        label="IONOS", login="https://my.ionos.com", where="Domains & SSL → DNS",
        steps=["Sign in at my.ionos.com → Domains & SSL → the domain → DNS.",
               "Edit the A record with Host name @: Points to 76.76.21.21.",
               "Edit or add the CNAME with Host name www: Points to cname.vercel-dns.com.",
               "Delete any other A or AAAA records for @ or www, then Save."],
        delegate=None),
    "hover": dict(
        label="Hover", login="https://www.hover.com/signin", where="the domain's DNS tab",
        steps=["Sign in at hover.com → the domain → DNS.",
               "Edit the A record for @: 76.76.21.21.",
               "Edit or add the CNAME for www: cname.vercel-dns.com.",
               "Delete any other A records for @ or www, then Save."],
        delegate=None),
    "vercel": dict(
        label="Vercel DNS", login="https://vercel.com", where="the domain's DNS records",
        steps=["Nothing to type: the domain's nameservers already point at the hosting the site is on, so "
               "the records are created when the domain is attached."],
        delegate=None),
}
GENERIC = dict(
    label="wherever your domain's DNS is managed", login="",
    where="the DNS / DNS Management / Advanced DNS / Zone Editor page",
    steps=["Sign in wherever the domain's DNS is managed — usually the company you bought the domain from"
           "{ns_hint} — and open the domain's DNS page. It may be called DNS Management, Advanced DNS, "
           "DNS Records or Zone Editor.",
           "Find the A record for @ (sometimes shown blank, 'none', or as the bare domain) and set its "
           "value to 76.76.21.21 — or add one if none exists.",
           "Find the www record and make it a CNAME pointing at cname.vercel-dns.com — or add one.",
           "Delete any other A or AAAA records for @ or www, then Save. Do not touch anything called "
           "MX, TXT or Nameservers."],
    delegate=None)


def registrar_guide(key: str, nameservers=None) -> dict:
    g = dict(REGISTRARS.get(key) or GENERIC)
    ns = [str(n) for n in (nameservers or []) if n]
    hint = f" (your nameservers are {', '.join(ns[:2])}, which names that company)" if ns and key not in REGISTRARS else ""
    g["steps"] = [s.replace("{ns_hint}", hint) for s in g["steps"]]
    return g


# ── state ─────────────────────────────────────────────────────────────────────
def events() -> list[dict]:
    if not LAUNCHES.exists():
        return []
    out = []
    for line in LAUNCHES.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def record(slug: str, event: str, **fields) -> None:
    append_jsonl(LAUNCHES, {"ts": now_iso(), "slug": slug, "event": event, **fields})


def launches() -> dict[str, dict]:
    """slug → folded state: latest field values, a stage that only moves forward
    (a re-deploy for the tweak round can never re-trigger the hand-over), and
    <event>_at timestamps for the first time each event happened."""
    out: dict[str, dict] = {}
    for r in events():
        slug = r.get("slug") or ""
        if not slug:
            continue
        s = out.setdefault(slug, {"slug": slug, "stage": "planned", "history": []})
        for k, v in r.items():
            if k not in ("ts", "event"):
                s[k] = v
        ev = r.get("event", "")
        ts = r.get("ts", "")
        if ev in TERMINALS:
            s["stage"] = ev
        elif ev == "deployed" and s["stage"] == "released":
            # the only deploy after a release is a re-launch, and deploy() allows that only with a payment
            # on file (they paid after all): the launch starts over from deployed
            s["stage"] = "deployed"
        elif ev in STAGES and s["stage"] in STAGES and STAGES.index(ev) > STAGES.index(s["stage"]):
            s["stage"] = ev
        s.setdefault(f"{ev}_at", ts)
        s["updated"] = ts
        s["history"].append(f"{ts[:16]} {ev}")
    return out


def _age_days(ts: str) -> float:
    try:
        t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - t).total_seconds() / 86400
    except Exception:
        return 0.0


# ── network primitives (monkeypatched by tests) ──────────────────────────────
def http_get(url: str):
    """(status, body_text, error) — error 'ssl' when the certificate is not (yet) valid."""
    try:
        r = requests.get(url, timeout=20, headers={"User-Agent": MOBILE_UA}, allow_redirects=True)
        return r.status_code, r.text[:300000], None
    except requests.exceptions.SSLError:
        return 0, "", "ssl"
    except Exception as e:
        return 0, "", type(e).__name__


def _scope_args() -> list[str]:
    tid = str(CS.get("vercel_team_id") or "").strip()
    return ["--scope", tid] if tid else []


_PIN: dict | None = None


def _install_py_pin(ip: str, hosts: list[str]) -> None:
    """This process's own lookups of the API hosts answer with the pinned edge (requests/urllib3 resolve through
    socket.getaddrinfo; the TLS name stays api.vercel.com, so the certificate is checked as always)."""
    import socket
    if getattr(socket.getaddrinfo, "_vercel_pin", False):
        return
    original = socket.getaddrinfo
    names = {h.lower().rstrip(".") for h in hosts if h}

    def getaddrinfo(host, port, *args, **kwargs):
        if isinstance(host, str) and host.lower().rstrip(".") in names:
            return original(ip, port, *args, **kwargs)
        return original(host, port, *args, **kwargs)
    getaddrinfo._vercel_pin = True
    socket.getaddrinfo = getaddrinfo


def vercel_pin() -> dict:
    """agents/deploy/vercel_reach.sh, once per process: {} while api.vercel.com answers from this box; else the env
    that pins the first Vercel edge answering for it ({VERCEL_PIN_IP, VERCEL_PIN_HOSTS, NODE_OPTIONS}) for the vercel
    CLI, and the same pin for this process's own API calls. The VERCEL_PIN= line goes to stderr (the run log)."""
    global _PIN
    if _PIN is not None:
        return _PIN
    _PIN = {}
    sh = HERE / "deploy" / "vercel_reach.sh"
    if not sh.is_file():
        return _PIN
    try:
        p = subprocess.run(["bash", "-c", 'source "$1"; vercel_reach >&2; printf "%s\\0%s\\0%s\\0" '
                            '"${VERCEL_PIN_IP:-}" "${VERCEL_PIN_HOSTS:-}" "${NODE_OPTIONS:-}"', "vercel_reach", str(sh)],
                           capture_output=True, text=True, timeout=180)
    except Exception:
        return _PIN
    if (p.stderr or "").strip():
        print(p.stderr.strip(), file=sys.stderr)
    ip, hosts, node_opts = ((p.stdout or "").split("\0") + ["", "", ""])[:3]
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", ip or ""):
        _PIN = {"VERCEL_PIN_IP": ip, "VERCEL_PIN_HOSTS": hosts, "NODE_OPTIONS": node_opts}
        _install_py_pin(ip, hosts.split())
    return _PIN


def run_vercel(args: list[str], cwd: Path | None = None):
    """(rc, combined output). The token is passed on argv, never echoed by us."""
    try:
        p = subprocess.run(["vercel", *args], cwd=str(cwd) if cwd else None,
                           capture_output=True, text=True, timeout=900, env={**os.environ, **vercel_pin()})
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return 127, "vercel CLI not installed (npm i -g vercel)"
    except subprocess.TimeoutExpired:
        return 124, "vercel timed out"


def vercel_api(method: str, path: str, token: str, params: dict | None = None):
    """(status, json) against the Vercel REST API in the configured team scope."""
    p = dict(params or {})
    tid = str(CS.get("vercel_team_id") or "").strip()
    if tid:
        p["teamId"] = tid
    vercel_pin()                         # api.vercel.com unreachable from the box → this process asks a pinned edge
    try:
        r = requests.request(method, VERCEL_API + path, headers={"Authorization": f"Bearer {token}"},
                             params=p, timeout=20)
    except Exception:
        return 0, {}
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, {}


def plan_from_json(j) -> str | None:
    """Vercel answers with a top-level "plan" (teams: {"plan": "pro"}) or a
    nested billing object (user: {"user": {"billing": {"plan": "hobby"}}})."""
    if not isinstance(j, dict):
        return None
    for node in (j, j.get("team"), j.get("user")):
        if not isinstance(node, dict):
            continue
        p = node.get("plan")
        if isinstance(p, str) and p.strip():
            return p.strip().lower()
        b = node.get("billing")
        if isinstance(b, dict) and isinstance(b.get("plan"), str) and b["plan"].strip():
            return b["plan"].strip().lower()
    return None


def vercel_plan(token: str, team_id: str = "") -> str | None:
    """'hobby' / 'pro' / 'enterprise', or None when it could not be read."""
    url = f"{VERCEL_API}/v2/teams/{team_id}" if team_id else f"{VERCEL_API}/v2/user"
    try:
        r = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=15)
        return plan_from_json(r.json())
    except Exception:
        return None


def domain_status(project: str, domain: str, token: str) -> dict:
    """Ask Vercel whether <domain> is on <project> and whether it is verified.
    attached: True / False / None (API unreachable); txt: the verification
    record value when Vercel wants one."""
    code, j = vercel_api("GET", f"/v9/projects/{project}/domains/{domain}", token)
    if code == 404:
        return {"attached": False, "verified": None, "txt": ""}
    if code != 200 or not isinstance(j, dict) or "name" not in j:
        return {"attached": None, "verified": None, "txt": ""}
    txt = ""
    for v in j.get("verification") or []:
        if str(v.get("type", "")).upper() == "TXT" and v.get("value"):
            txt = str(v["value"])
    return {"attached": True, "verified": bool(j.get("verified", True)), "txt": txt}


def verify_domain(project: str, domain: str, token: str):
    """Nudge Vercel to re-check the ownership TXT. True/False/None."""
    code, j = vercel_api("POST", f"/v9/projects/{project}/domains/{domain}/verify", token)
    if code == 200 and isinstance(j, dict):
        return bool(j.get("verified"))
    return None


def _scrub(text: str) -> str:
    """Never let a token reach a log or a launch.md."""
    tok = os.getenv("VERCEL_TOKEN", "").strip()
    return text.replace(tok, "[token]") if tok else text


def deploy_refusals() -> list[str]:
    """Real deploys refuse under every test hook, like real sends do."""
    out = []
    if os.getenv("CLAWBOT_CONFIG", "").strip():
        out.append("CLAWBOT_CONFIG (test config) is set — a real deploy uses agents/config.yaml only")
    if os.getenv("RAMP_NOW", "").strip():
        out.append("RAMP_NOW (fake clock) is set")
    sd = str(STATE_DIR)
    if os.getenv("CLAWBOT_STATE_DIR", "").strip() and sd.startswith(tempfile.gettempdir()):
        out.append(f"CLAWBOT_STATE_DIR points at a temp dir ({sd}) — a real deploy needs the real state")
    return out


# ── the public files only ────────────────────────────────────────────────────
def deployable(rel: Path) -> bool:
    if any(part.startswith(".") for part in rel.parts):
        return False
    if rel.parts[0].lower() in ("inbox", "node_modules", "notes") or "notes" in [x.lower() for x in rel.parts[:-1]]:
        return False                                     # notes/ at any depth, in any case: research, their logo file, never public
    return rel.name.lower() in DEPLOY_NAMES or rel.suffix.lower() in DEPLOY_EXT


def stage_site(slug: str) -> tuple[Path, int]:
    """Copy index.html + assets into a temp dir. Notes, drafts and the thread
    (which carry the client's address and our research) never go up."""
    src = client_dir(slug)
    dst = Path(tempfile.mkdtemp(prefix=f"launch-{slug}-"))
    n = 0
    for p in sorted(src.rglob("*")):
        if not p.is_file() or p.is_symlink():            # a link can point into notes/ or out of the folder: never followed
            continue
        rel = p.relative_to(src)
        if not deployable(rel):
            continue
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst / rel)
        n += 1
    # the 3D mark's runtime lives once in agents/logo3d (never in a client folder): staged into 3d/ for a page
    # that carries a mark, so the client's site is self-contained on their own domain
    index = dst / "index.html"
    if index.is_file() and "data-mark3d=" in index.read_text(errors="replace"):
        from lib import mark3d as M3
        (dst / "3d").mkdir(exist_ok=True)
        for name in M3.RUNTIME:
            shutil.copy2(M3.LOGO3D / name, dst / "3d" / name)
            n += 1
    return dst, n


# ── the plan: launch.md + the client email ───────────────────────────────────
def records_for(domain: str, extra_txt: str = "") -> list[tuple[str, str, str]]:
    recs = [("A", "@", str(CS["apex_ip"])), ("CNAME", "www", str(CS["www_cname"]))]
    if extra_txt:
        recs.append(("TXT", "_vercel", extra_txt))
    return recs


def _is_vercel_ip(ip: str) -> bool:
    return ip in VERCEL_APEX_IPS or ip.startswith("76.76.21.")


def pointed_at_vercel(snap: dict) -> bool:
    return any(_is_vercel_ip(ip) for ip in snap.get("apex_a", [])) \
        or any("vercel-dns" in c for c in snap.get("apex_cname", []))


def www_pointed(snap: dict) -> bool:
    return any("vercel-dns" in c for c in snap.get("www_cname", [])) \
        or any(_is_vercel_ip(ip) for ip in snap.get("www_a", []))


def _apex_value(snap: dict) -> str:
    return ", ".join(snap.get("apex_a") or snap.get("apex_cname") or [])


def _www_value(snap: dict) -> str:
    return ", ".join(snap.get("www_cname") or snap.get("www_a") or [])


def _dns_before(snap: dict) -> dict:
    """The parts of what @ and www point at today that are THEIRS — read by a resolver that answered, and not
    already ours. Kept in the planned/replanned event, because if they never pay these are the two lines that
    bring their old site back. A part already pointed at us (a replan after they changed it), or one no
    resolver could read, is left out: an old value is recorded once, from before, or not at all."""
    out = {}
    # a resolver answers a CNAME with the whole chain (www → host → host's edge); the first hop is the record
    # the client actually has, the rest is someone else's
    if snap.get("apex_verified") and not pointed_at_vercel(snap):
        a, c = list(snap.get("apex_a") or []), list(snap.get("apex_cname") or [])[:1]
        out["apex"] = {"type": "A" if a or not c else "CNAME", "values": a or c}   # [] = @ had no record
    if snap.get("www_verified") and not www_pointed(snap):
        a, c = list(snap.get("www_a") or []), list(snap.get("www_cname") or [])[:1]
        out["www"] = {"type": "CNAME" if c else "A", "values": c or a}
    return out


_LAUNCH_MD_LINE = re.compile(r"^- `(@|www)` → (.+?)\s*$")


def _old_from_launch_md(slug: str) -> dict:
    """Launches planned before dns_before existed: launch.md's 'What the public internet sees today' block.
    Only a block that was not already pointed at us counts — a re-deploy after the client went live
    rewrites that block with our own values, and those are not their old records."""
    try:
        text = (client_dir(slug) / "launch.md").read_text(errors="replace")
    except OSError:
        return {}
    domain = str((launches().get(slug) or {}).get("domain") or "")
    if domain and f" on {domain}" not in (text.splitlines() or [""])[0]:
        return {}                        # written for another domain: says nothing about this one
    m = re.search(r"## What the public internet sees today\n(.*?)(?:\n## |\Z)", text, re.S)
    out = {}
    for line in (m.group(1) if m else "").splitlines():
        lm = _LAUNCH_MD_LINE.match(line.strip())
        if not lm or "already Vercel" in line:
            continue
        name, raw = lm.group(1), lm.group(2).strip()
        values = [] if raw in ("nothing", "no record") else [v.strip() for v in raw.split(",") if v.strip()]
        if name == "@":
            kind = "A" if all(re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", v) for v in values) else "CNAME"
            out["apex"] = {"type": kind, "values": values}
        else:
            kind = "A" if values and all(re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", v) for v in values) else "CNAME"
            out["www"] = {"type": kind, "values": values}
    return out


def old_records(slug: str) -> dict | None:
    """Their domain's @ and www from BEFORE the launch: {"apex": {type, values} | None, "www": … | None,
    "source": "plan" | "launch.md"}, or None when neither is known. The first planned/replanned event that
    recorded each part wins (that is the one taken before anything changed); launches planned before this
    was kept fall back to launch.md. values == [] means that name had no record. Never invented: what is
    not on file comes back None, and the notice says so."""
    apex = www = None
    domain = str((launches().get(slug) or {}).get("domain") or "")
    for e in events():
        if e.get("slug") != slug or e.get("event") not in ("planned", "replanned"):
            continue
        if domain and e.get("domain") and e.get("domain") != domain:
            continue                     # a plan for a domain they no longer use says nothing about this one
        b = e.get("dns_before") or {}
        if apex is None and isinstance(b.get("apex"), dict):
            apex = b["apex"]
        if www is None and isinstance(b.get("www"), dict):
            www = b["www"]
    if apex is not None or www is not None:
        return {"apex": apex, "www": www, "source": "plan"}
    md = _old_from_launch_md(slug)
    if md:
        return {"apex": md.get("apex"), "www": md.get("www"), "source": "launch.md"}
    return None


def old_records_lines(rec: dict | None) -> list[str]:
    """['A @ 98.136.103.23', 'CNAME www hollisfarm.com'] — the lines the unpaid notice quotes. A name that
    had no record says so; a name not on file is left out (the notice says it is unknown)."""
    out = []
    for key, name in (("apex", "@"), ("www", "www")):
        part = (rec or {}).get(key)
        if not isinstance(part, dict):
            continue
        vals = [str(v) for v in part.get("values") or [] if str(v).strip()]
        if not vals:
            out.append(f"{name}: no record before the launch")
        for v in vals:
            out.append(f"{part.get('type') or 'A'} {name} {v}")
    return out


def _current_line(snap: dict) -> str:
    """What to change, in the client's terms, from what the internet shows today."""
    if not snap.get("apex_verified"):
        return ""
    apex_ok, www_ok = pointed_at_vercel(snap), www_pointed(snap)
    apex, www = _apex_value(snap), _www_value(snap)
    if apex_ok and www_ok:
        return ("Actually, on my side both of those already point at my hosting — so unless you changed "
                "something just now there is nothing for you to do; the padlock is minutes away.")
    if apex_ok:
        return ("Right now @ already points at my hosting; only the www line still needs doing — it "
                + (f"currently points at {www}." if www else "has no record yet."))
    if www_ok:
        return (f"Right now www is already right; only the @ line needs changing — it currently points at "
                f"{apex or 'nothing'}.")
    if www:
        return (f"For reference, right now @ points at {apex or 'nothing'} and www at {www} — those are the "
                f"two lines to change.")
    return (f"For reference, right now @ points at {apex or 'nothing'} and there is no www record yet — "
            f"change the first and add the second.")


def client_email(business: str, first_name: str, domain: str, host_key: str, snap: dict,
                 extra_txt: str = "", our_addr: str = "", nameservers=None) -> str:
    """The hand-over email. send_email.py adds the owner's signature + the footer,
    so this ends without a sign-off."""
    g = registrar_guide(host_key, nameservers)
    hi = f"Hi {first_name}," if first_name else "Hi,"
    mail_line = ("Please don't change the nameservers, and don't touch any MX or TXT records that are "
                 "already there — those are what deliver your email."
                 if (snap.get("mx") or not snap.get("mx_verified", True))
                 else "Please don't change the nameservers — only the lines above.")
    if host_key == "vercel":
        lines = [hi, "",
                 f"{business}'s new site is built and ready — and your domain already lives on the same "
                 f"hosting I use, so there is nothing for you to type.", ""]
        if extra_txt:
            lines += [f"One thing: {domain} is still held in another account there, probably whoever set "
                      f"up the old site. Either ask them to release it, or add this one record in that "
                      f"account and the domain comes over to me:", "",
                      f"    TXT   _vercel   {extra_txt}", ""]
        else:
            lines += ["I've attached it on my side and the certificate (the padlock) is being issued now.", ""]
        lines += ["Your email keeps working exactly as it does now.", "",
                  "I'll keep an eye on it and email you the moment it's live."]
        return "\n".join(lines) + "\n"

    recs = records_for(domain, extra_txt)
    words = {2: "two", 3: "three"}.get(len(recs), str(len(recs)))
    login = f" ({g['login']})" if g.get("login") else ""
    lines = [hi, "",
             f"{business}'s new site is built and ready — it's sitting on my hosting waiting for {domain} "
             f"to point at it. Once {words} lines are changed at {g['label']}, where {domain}'s DNS lives, "
             f"{domain} shows the new site with a proper certificate (the padlock), and that certificate "
             f"renews itself from then on. Nothing else about the domain changes: it stays in your name, "
             f"and your email keeps working exactly as it does now.", "",
             f"Where: {g['label']}{login} → {g['where']}. Then set these records (change them if they "
             f"exist, add them if they don't):", ""]
    for t, n, v in recs:
        lines.append(f"    {t:<6}{n:<10}{v}")
    if extra_txt:
        lines += ["", "The TXT line only proves to my hosting that the domain is yours — it changes nothing else."]
    lines += ["", "Step by step:"]
    for i, s in enumerate(g["steps"], 1):
        lines.append(f"  {i}. {s}")
    if extra_txt:
        lines.append(f"  {len(g['steps']) + 1}. Add one more record the same way: Type TXT, Host _vercel, "
                     f"Value {extra_txt}.")
    cur = _current_line(snap)
    if cur:
        lines += ["", cur]
    lines += ["", mail_line]
    lines += ["", "Not your thing? Two easier ways:"]
    n = 1
    if g.get("delegate"):
        lines.append(f"  {n}. {g['delegate']} My email for that is {our_addr}.")
        n += 1
    lines.append(f"  {n}. Reply with a screenshot of that DNS page and I'll mark exactly which lines to "
                 f"change — takes me a minute.")
    lines += ["",
              "It usually shows up within an hour of saving, occasionally a day or two. I'll keep an eye "
              "on it and email you the moment it's live."]
    return "\n".join(lines) + "\n"


def write_plan(slug: str, domain: str, *, business: str, first_name: str, snap: dict, rdap: dict,
               host_key: str, project: str, deploy_url: str = "", public_url: str = "",
               attach_notes: list[str] | None = None, extra_txt: str = "", plan_note: str = "") -> tuple[Path, Path]:
    d = client_dir(slug)
    ns = rdap.get("nameservers") or snap.get("ns") or []
    g = registrar_guide(host_key, ns)
    recs = records_for(domain, extra_txt)
    if not rdap:
        reg = "unknown (RDAP unreachable — re-run --plan later)"
    elif not rdap.get("registrar"):
        reg = "name not published by the registry"
    else:
        reg = rdap["registrar"]
    if not snap.get("mx_verified", True):
        mail = "MX unknown (resolver unreachable) — treat as present: never change nameservers or MX/TXT"
    elif snap.get("mx"):
        mail = f"MX present ({', '.join(snap['mx'])}) — nameservers and MX/TXT must NOT change"
    else:
        mail = "no MX on the domain — still: never change nameservers, only the records below"
    failed = any("FAILED" in a for a in (attach_notes or []))
    md = [f"# Launch — {business} on {domain}", "",
          f"Written {now_iso()[:16]}Z by `agents/launch_site.py`. Re-run `--plan` any time; `--check` "
          f"answers \"is it live yet?\".", "",
          "## The model", "",
          f"- Site: Vercel project `{project}`" + (f" — deployment `{deploy_url}`" if deploy_url else
                                                     " — **not deployed yet** (run `--deploy`)")
          + (f", public alias `{public_url}`" if public_url else ""),
          f"- Domain: `{domain}` stays registered in the client's name at **{reg}**; DNS is edited at "
          f"**{g['label']}** (nameservers: {', '.join(ns) or 'unknown'}).",
          "- Certificate: issued and renewed by Vercel automatically once the records resolve. Nothing to buy.",
          f"- Email: {mail}.",
          "", "## The records the client sets", ""]
    for t, n, v in recs:
        md.append(f"    {t:<6}{n:<10}{v}")
    if extra_txt:
        md.append("")
        md.append("The TXT row is Vercel's ownership check — the domain is attached to another Vercel account; "
                  "once the record resolves, `--check` asks Vercel to verify and the attach completes.")
    md += ["", "## What the public internet sees today", ""]
    if snap.get("apex_verified"):
        md += [f"- `@` → {_apex_value(snap) or 'nothing'}" + (" ✅ already Vercel" if pointed_at_vercel(snap) else ""),
               f"- `www` → {_www_value(snap) or 'no record'}" + (" ✅ already Vercel" if www_pointed(snap) else "")]
    else:
        md.append("- public resolvers did not answer — unknown (re-run `--plan`)")
    if snap.get("nx"):
        md.append("- ⚠️ the domain does not resolve at all (NXDOMAIN) — registration lapsed or a typo in the domain")
    if attach_notes:
        md += ["", "## Vercel domain attach" + (" — ATTACH_FAILED" if failed else ""), ""] + [f"- {a}" for a in attach_notes]
        if failed:
            md.append("")
            md.append("ATTACH_FAILED: the site is deployed but the domain is not on the project. Usual cause: "
                      "the domain is attached to another Vercel account (their old designer's). the owner looks; "
                      "the TXT record above, once at the registrar, proves ownership and `--deploy` re-attaches.")
    if plan_note:
        md += ["", f"> {plan_note}"]
    stage_now = (launches().get(slug) or {}).get("stage", "planned")
    if stage_now in ("live", "announced"):
        # a change-round redeploy on a client who is already live: the hand-over
        # happened long ago, and leaving step 1 standing invites the mission to
        # send a live client their DNS instructions a second time
        md += ["", "## Next", "",
               f"This client is already **{stage_now}** — {domain} is serving the site. This file was rewritten by a "
               f"re-deploy (a change round). **Do NOT send `launch-email.txt`; the hand-over is done.** Answer them "
               f"with the change you shipped, and if their balance is outstanding see CLOSING_PLAYBOOK §6.", ""]
        (d / "launch.md").write_text("\n".join(md))
        (d / "launch-email.txt").write_text(client_email(business, first_name, domain, host_key, snap,
                                                         extra_txt, our_address(), ns))
        return d / "launch.md", d / "launch-email.txt"
    md += ["", "## Next", "",
           f"1. Send `launch-email.txt` as a threaded reply: `python3 agents/send_email.py --reply --to <their address> "
           f"--body-file \"03 - CLIENTS/{slug}/launch-email.txt\" --send`, then "
           f"`python3 agents/launch_site.py --mark {slug} emailed`.",
           f"2. The reply gate polls `python3 agents/launch_site.py --check --slug {slug}` every 30 minutes and "
           f"notifies the owner on `LIVE=`; the reply mission then sends the you're-live note "
           f"(CLOSING_PLAYBOOK §6) and marks `announced`.",
           "3. If the client replies with a screenshot of their DNS page, read it and answer with the exact "
           "lines to change. If they name a registrar this file did not detect, use the matching block "
           "in `agents/launch_site.py` (REGISTRARS) or the generic steps.",
           ""]
    (d / "launch.md").write_text("\n".join(md))
    (d / "launch-email.txt").write_text(client_email(business, first_name, domain, host_key, snap,
                                                    extra_txt, our_address(), ns))
    return d / "launch.md", d / "launch-email.txt"


def plan(slug: str, domain: str, *, business: str = "", first_name: str = "", project: str = "",
         deploy_url: str = "", public_url: str = "", attach_notes: list[str] | None = None,
         extra_txt: str = "", plan_note: str = "") -> dict:
    d = client_dir(slug)
    if not (d / "index.html").exists():
        raise SystemExit(f"REFUSED — 03 - CLIENTS/{slug}/index.html does not exist (build the site first)")
    st = launches().get(slug) or {}
    # a re-plan keeps what the deploy learned
    business = business or st.get("business") or business_from_title(slug)
    project = project or st.get("project") or project_name(slug)
    deploy_url = deploy_url or st.get("deploy_url", "")
    public_url = public_url or st.get("public_url", "")
    extra_txt = extra_txt or st.get("txt", "")
    attach_notes = attach_notes if attach_notes is not None else st.get("attach_notes")
    snap = dns_snapshot(domain)
    rdap = rdap_lookup(domain)
    host_key = dns_host(rdap.get("nameservers") or snap.get("ns") or [], rdap.get("registrar", ""))
    md, em = write_plan(slug, domain, business=business, first_name=first_name, snap=snap, rdap=rdap,
                        host_key=host_key, project=project, deploy_url=deploy_url, public_url=public_url,
                        attach_notes=attach_notes, extra_txt=extra_txt, plan_note=plan_note)
    before = _dns_before(snap)   # their own @ / www today: what brings the old site back (old_records)
    record(slug, "planned" if st.get("stage", "planned") == "planned" else "replanned",
           domain=domain, business=business, project=project, registrar=rdap.get("registrar", ""),
           rdap_ok=bool(rdap), dns_host=host_key, has_mx=bool(snap.get("mx")), marker=title_marker(slug),
           **({"deploy_url": deploy_url} if deploy_url else {}), **({"txt": extra_txt} if extra_txt else {}),
           **({"dns_before": before} if before else {}))
    g = registrar_guide(host_key)
    print(f"PLAN slug={slug} domain={domain} project={project} registrar={rdap.get('registrar') or '?'} "
          f"dns_host={g['label']} mx={'yes' if snap.get('mx') else ('unknown' if not snap.get('mx_verified', True) else 'no')} "
          f"apex={'vercel' if pointed_at_vercel(snap) else _apex_value(snap) or 'none'}"
          + (f" txt={extra_txt}" if extra_txt else ""))
    print(f"LAUNCH_MD={md}")
    print(f"CLIENT_EMAIL={em}")
    return {"slug": slug, "domain": domain, "host": host_key, "snap": snap, "rdap": rdap}


# ── deploy + attach ──────────────────────────────────────────────────────────
def _serves(url: str, marker: str):
    code, body, err = http_get(url)
    return (code == 200 and bool(marker) and marker in _ws(body)), code, err


def pay_when_live_on() -> bool:
    """closing.pay_when_live, read exactly as check_payments.pay_when_live() reads it: only a plain true turns it
    on. Off (a typo, a missing key, false), deploy() keeps the old order's rules and nothing below applies."""
    return (CFG.get("closing") or {}).get("pay_when_live") is True


def _half_first(slug: str, business: str, why: str) -> str:
    """The one REFUSED line for a client who must pay half to start (pay when live does not cover them)."""
    who = (business or "").strip()
    if not who:
        try:
            who = business_from_title(slug)
        except Exception:
            who = slug
    who = who.replace('"', "'")
    return (f"REFUSED — {why}. Pay when live is only for a business that already owns its domain; a client who "
            f"needs a domain (or a new business email) pays half to start first: python3 agents/prepare_payment.py "
            f"--amount <half the quoted price> --client \"{who}\" --slug {slug} --stage first — then --deploy.")


def deploy(slug: str, domain: str = "", *, business: str = "", first_name: str = "") -> int:
    d = client_dir(slug)
    if not (d / "index.html").exists():
        print(f"REFUSED — 03 - CLIENTS/{slug}/index.html does not exist (build the site first)")
        return 2
    refs = deploy_refusals()
    if refs:
        print("REFUSED — " + "; ".join(refs))
        return 2
    prior = launches().get(slug) or {}
    # real money only: a TEST (sandbox) or unknown-mode click never starts a delivery or a re-launch
    # (check_payments.py: "never counted for the gate") — release() keeps payment_on_file, any mode, because
    # there money of any kind means a person decides
    paid = live_payment_on_file(slug)     # True / False / None (state unreadable: never treated as paid)
    # a re-deploy for the change round or a Search Console tag passes no --domain: the one on file stays (it is
    # re-checked below, and the launch never records an empty domain over it)
    domain = domain or str(prior.get("domain") or "")
    if prior.get("stage") == "released" and not paid:
        # released for non-payment after the notice: it goes back up only when they have paid after all — a
        # stray re-deploy would otherwise re-attach their domain and re-open the hand-over emails
        print(f"REFUSED — {slug} was released {str(prior.get('released_at', ''))[:10]} with nothing paid. A re-launch "
              f"needs a payment on file first (the old order: prepare_payment.py --stage first).")
        return 2
    # pay when live covers ONLY a business that already owns a working domain (the owner, 2026-11-18): one that
    # needs a domain (none yet, lapsed, never registered) — or a new business email, which no code can see and
    # the missions carry — pays half to start, before any work. No payment on file and no domain = that client.
    half_first = pay_when_live_on() and paid is not True
    unread = "cannot read the payments state to confirm anything is paid for " + slug
    if half_first and not domain:
        print(_half_first(slug, business, (unread + ", and no --domain was given — never deploying blind")
                          if paid is None else f"no --domain and nothing paid for {slug}"))
        return 2
    token = os.getenv("VERCEL_TOKEN", "").strip()
    if not token:
        print("REFUSED — VERCEL_TOKEN not set (agents/deploy/clawbot.env)")
        return 2
    if half_first and dns_snapshot(domain).get("nx"):
        # a resolver ANSWERED NXDOMAIN: not registered, or the registration lapsed — they need a domain. A resolver
        # that could not be reached or failed (SERVFAIL) proves nothing, and is never a reason to refuse.
        nx = f"{domain} does not resolve at all (NXDOMAIN: not registered, or the registration lapsed)"
        print(_half_first(slug, business, (f"{unread}, and {nx} — never deploying blind")
                          if paid is None else f"{nx}, and nothing paid for {slug}"))
        return 2
    plan_note = ""
    p = vercel_plan(token, str(CS.get("vercel_team_id") or ""))
    if p == "hobby" and CS.get("require_pro", True):
        print("REFUSED — this Vercel team is on the Hobby plan, which forbids commercial sites (a paying "
              "client's site is one). Upgrade the team to Pro ($20/mo): vercel.com → the team → Settings → "
              "Billing → Upgrade, then re-run. (client_sites.require_pro in config.yaml)")
        record(slug, "error", domain=domain, reason="vercel plan is hobby")
        return 3
    if p is None:
        plan_note = "⚠️ could not read the Vercel plan (API unreachable) — client sites need Pro; confirm it is."
        print(plan_note)
    project = project_name(slug)
    marker = title_marker(slug)
    public_url = f"https://{project}.vercel.app"

    stage, n = stage_site(slug)
    try:
        print(f"== deploying 03 - CLIENTS/{slug} → Vercel project {project} ({n} public files; notes, drafts "
              f"and the thread stay home)")
        rc, out = run_vercel(["link", "--yes", "--project", project, *_scope_args(), "--token", token], cwd=stage)
        if rc != 0:
            print(f"   (link failed: {_scrub(out.strip().splitlines()[-1] if out.strip() else '')[:120]}) — deploying with --name")
            rc, out = run_vercel(["deploy", "--prod", "--yes", "--name", project, *_scope_args(), "--token", token], cwd=stage)
        else:
            rc, out = run_vercel(["deploy", "--prod", "--yes", *_scope_args(), "--token", token], cwd=stage)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    urls = re.findall(r"https://[a-z0-9.-]+\.vercel\.app", out or "")
    if rc != 0 or not urls:
        print("❌ deploy failed:")
        print(_scrub("\n".join((out or "").strip().splitlines()[-12:])))
        record(slug, "error", domain=domain, reason="vercel deploy failed")
        return 1
    url = urls[-1]
    ok, code, err = _serves(url, marker)
    if not ok:  # generated URLs can sit behind deployment protection; the production alias never does
        ok2, code2, err2 = _serves(public_url, marker)
        if not ok2:
            print(f"DEPLOY_UNVERIFIED={url} (status {code}{' ' + err if err else ''}; alias {public_url} status "
                  f"{code2}{' ' + err2 if err2 else ''}) — the page body did not carry the site title; nothing attached")
            record(slug, "error", domain=domain, project=project, reason="deployment did not serve the page")
            return 1
    print(f"SITE_URL={url} (serves the page)")
    print(f"PUBLIC_URL={public_url}")
    record(slug, "deployed", domain=domain, project=project, deploy_url=url, public_url=public_url, marker=marker)
    if not domain:
        print("DEPLOYED_ONLY=no --domain given: share PUBLIC_URL until the client has a domain, then re-run --deploy with it")
        return 0

    print(f"== attaching {domain} and www.{domain} to {project}")
    notes, extra_txt, ok_all, outs = [], "", True, []
    for h in (domain, "www." + domain):
        rc, out = run_vercel(["domains", "add", h, project, *_scope_args(), "--token", token])
        outs.append(out or "")
        tail = _scrub(" ".join((out or "").strip().splitlines()[-2:]))[:200]
        ok = rc == 0
        st = domain_status(project, h, token)
        if st["attached"] is True:
            ok = True          # the API is the truth: it is on the project
        elif st["attached"] is False:
            ok = False
        unverified = st.get("verified") is False
        if st.get("txt") and (h == domain or not extra_txt):
            extra_txt = st["txt"]
        ok_all = ok_all and ok
        notes.append(f"{h}: {'ok' if ok else 'FAILED'}{' (unverified — needs the TXT record)' if ok and unverified else ''} — {tail}")
        print(f"   {h}: {'ok' if ok else 'FAILED'} — {tail}")
    if not extra_txt:
        m = re.search(r"(vc-domain-verify=[^\s\"']+)", "\n".join(outs))
        extra_txt = m.group(1) if m else ""
    if extra_txt:
        print(f"   Vercel also needs a verification record:  TXT  _vercel  {extra_txt}")
    record(slug, "attached" if ok_all else "attach_failed", domain=domain, project=project, attach_notes=notes,
           **({"txt": extra_txt} if extra_txt else {}))
    plan(slug, domain, business=business, first_name=first_name, project=project, deploy_url=url,
         public_url=public_url, attach_notes=notes, extra_txt=extra_txt, plan_note=plan_note)
    if not ok_all:
        print("⚠️ ATTACH_FAILED — the site is deployed but the domain is not on the project (see launch.md). "
              "Usual cause: the domain is attached to another Vercel account; the TXT record above proves "
              "ownership once it is at the registrar. Flag the owner; do not send the hand-over email as-is.")
        return 4
    return 0


# ── is it live? ──────────────────────────────────────────────────────────────
def check(slug: str, domain: str = "", *, quiet: bool = False) -> tuple[bool, str]:
    st = launches().get(slug) or {}
    domain = domain or st.get("domain") or ""
    if not domain:
        raise SystemExit(f"no domain known for {slug} — pass --domain or run --plan first")
    marker = st.get("marker") or (title_marker(slug) if (client_dir(slug) / "index.html").exists() else "")
    project = st.get("project") or project_name(slug)
    token = os.getenv("VERCEL_TOKEN", "").strip()
    snap = dns_snapshot(domain)
    url = f"https://{domain}"
    reason, live = "", False
    www_ok = www_pointed(snap)
    www = "ok" if www_ok else "pending"
    if not pointed_at_vercel(snap):
        cur = _apex_value(snap)
        if snap.get("nx"):
            reason = "dns_nxdomain (the domain does not resolve — registration lapsed or a typo)"
        elif not snap.get("apex_verified"):
            reason = "dns_unverified (public resolvers did not answer for @ — try again)"
        elif not cur:
            reason = "dns_not_pointed (@ has no address record yet — waiting on the client's registrar)"
        else:
            ok, code, err = _serves(url, marker)
            if ok:
                reason = (f"proxied (the site answers through a proxy at {cur} — Cloudflare's orange cloud; "
                          f"ask them to set the records to DNS only so the certificate is ours)")
            else:
                reason = f"dns_not_pointed (@ still points at {cur} — waiting on the client's registrar)"
    else:
        dst = domain_status(project, domain, token) if token else {"attached": None, "verified": None, "txt": ""}
        if dst["attached"] is False:
            reason = "not_attached (DNS points at Vercel but the domain is not on the project — run --deploy again)"
        elif dst["verified"] is False:
            if verify_domain(project, domain, token) is not True:
                txt = dst.get("txt") or st.get("txt") or "?"
                reason = f"not_verified (Vercel still needs the TXT record  _vercel = {txt}  at their registrar)"
        if not reason:
            ok, code, err = _serves(url, marker)
            if err == "ssl":
                reason = "cert_pending (DNS is pointed and the domain is on the project; Vercel is issuing the certificate — usually minutes)"
            elif err:
                reason = f"dns_propagating (public resolvers see my hosting; this box's resolver does not yet — {err})"
            elif ok:
                if www_ok:
                    live = True
                else:
                    curw = _www_value(snap) or "nothing"
                    reason = f"www_pending (https://{domain} is live; www still points at {curw} — one more row at their registrar)"
                    if not st.get("apex_live_at") and st.get("stage") not in ("live", "announced"):
                        record(slug, "apex_live", domain=domain, www_value=curw)
            elif code == 404:
                reason = "not_attached (DNS points at Vercel but the domain is not on the project — run --deploy again)"
            elif code == 200:
                reason = "not_our_page (200 but not our title — another host still answers; re-check the A record)"
            else:
                reason = f"http_{code}"
    if live:
        if st.get("stage") not in ("live", "announced"):
            record(slug, "live", domain=domain, url=url)
        if not quiet:
            print(f"LIVE={url} www={www}")
        return True, ""
    if not quiet:
        print(f"NOT_LIVE_YET={url} reason={reason} www={www}")
    return False, reason


def _notify(title: str, text: str) -> None:
    try:
        from notify import send as _send
        _send(title, text)
    except Exception as e:
        print(f"[notify] skipped: {type(e).__name__}")


def check_all(notify: bool = True) -> int:
    newly = []
    for slug, st in sorted(launches().items()):
        stage = st.get("stage")
        if stage not in ("attach_failed", "attached", "emailed") or st.get("stale_at"):
            continue
        if _age_days(st.get("updated", "")) > float(CS.get("check_days") or 60):
            record(slug, "stale", domain=st.get("domain", ""))
            nipbiz = "nipbiz once" if st.get("dns_nipbiz_at") else "never nipbiz (no reply window reached)"
            print(f"{slug}: stale (> {CS.get('check_days')} days without going live, {nipbiz}) — polling stops; "
                  f"--mark {slug} abandoned to close it, or --check --slug {slug} by hand")
            if notify:
                _notify(f"⏳ STALE launch — {st.get('business') or slug}",
                        f"{st.get('domain')} never went live in {CS.get('check_days')} days ({nipbiz}). Their "
                        f"registrar step is the only thing left and it is theirs to take; if you know them, a "
                        f"phone call is the move. Nothing here is waiting on a command.")
            continue
        try:
            live, reason = check(slug, quiet=True)
        except SystemExit as e:
            print(f"{slug}: {e}")
            continue
        if live:
            newly.append((slug, st))
            print(f"{slug}: LIVE=https://{st.get('domain')}")
        else:
            print(f"{slug}: not yet — {reason}")
    if newly and notify:
        for slug, st in newly:
            _notify(f"🚀 LIVE — {st.get('business') or slug}",
                    f"https://{st.get('domain')} (and www) is serving the new site with a valid certificate. "
                    f"The reply mission sends the you're-live note next, with the payment link: the full price "
                    f"if nothing is paid yet (pay when live), or the balance if they paid half first.")
    print(f"LAUNCHES_NEWLY_LIVE={len(newly)}")
    return 0


# ── release: pay when live, nothing paid after the notice ────────────────────
def live_payment_on_file(slug: str):
    """True / False / None — does check_payments.py hold a LIVE (real-money) paid event for this client, any stage?
    None = the payments state could not be read. The deploy gate's question: a TEST click is not a payment."""
    try:
        import check_payments
        return slug in check_payments.paid_slugs(live_only=True)
    except Exception:
        return None


def payment_on_file(slug: str):
    """True / False / None — does check_payments.py hold ANY paid event for this client (any stage, any mode)?
    None = the payments state could not be read; every caller treats that as "do not act"."""
    try:
        import check_payments
        return slug in check_payments.paid_slugs()
    except Exception:
        return None


def release(slug: str) -> int:
    """Take a client's domain off our Vercel project after the unpaid notice's date — the last step of pay when
    live. Only the two domain attachments go (www first: it may redirect to the bare domain, and Vercel will not
    drop a redirect target); the project and every deployment stay, so a client who pays after all is one
    --deploy away. Their old records (old_records) bring their old site back; the notice told them so."""
    slug = check_slug(slug)
    st = launches().get(slug)
    if not st:
        print(f"REFUSED — unknown launch {slug}")
        return 2
    domain = str(st.get("domain") or "")
    if not domain:
        print(f"REFUSED — no domain on file for {slug}: nothing of theirs is attached to our hosting")
        return 2
    paid = payment_on_file(slug)
    if paid is not False:
        print("REFUSED — " + (f"a payment for {slug} is on file: a paid client is never released" if paid
                              else "cannot read the payments state to confirm nothing is paid — never releasing blind"))
        return 2
    try:
        import check_payments
        ok, why = check_payments.release_ready(slug)
    except Exception as e:
        ok, why = False, f"cannot ask check_payments.py whether the release is due ({type(e).__name__})"
    if not ok:
        print(f"REFUSED — {why}")
        return 2
    # past the money checks a refusal is the machine's own trouble, not a reason the release is wrong: it is
    # recorded as a failed try, so the money rows' once-a-day retry and three-strikes rule apply (no re-offer every
    # gate, no reply mission relaunched every 30 minutes on it)
    project = str(st.get("project") or project_name(slug))
    refs = deploy_refusals()
    if not os.getenv("VERCEL_TOKEN", "").strip():
        refs.append("VERCEL_TOKEN not set (agents/deploy/clawbot.env)")
    if refs:
        record(slug, "release_failed", domain=domain, project=project, reason=("refused: " + "; ".join(refs))[:300])
        print("REFUSED — " + "; ".join(refs) + " — recorded as a failed try (again tomorrow, three at most)")
        return 2
    token = os.getenv("VERCEL_TOKEN", "").strip()
    failed = []
    for h in ("www." + domain, domain):
        code, j = vercel_api("DELETE", f"/v9/projects/{project}/domains/{h}", token)
        if code in (200, 204):
            print(f"   {h}: removed from {project}")
        elif code == 404:
            print(f"   {h}: not on {project} (already off)")      # a re-run after a crash is a no-op
        else:
            err = (j.get("error") or {}) if isinstance(j, dict) else {}
            msg = str(err.get("message") or err.get("code") or "") if isinstance(err, dict) else ""
            failed.append(f"{h}: HTTP {code or 'unreachable'}" + (f" — {_scrub(msg)[:120]}" if msg else ""))
    if failed:
        record(slug, "release_failed", domain=domain, project=project, reason="; ".join(failed)[:300])
        print(f"RELEASE_FAILED={domain} reason={'; '.join(failed)} — nothing else was touched; the money rows try "
              f"again tomorrow, three times at most, then it is the owner's")
        return 1
    if st.get("stage") != "released":
        record(slug, "released", domain=domain, project=project)
    print(f"RELEASED={domain} (and www.{domain}) — off project {project}; the project and its deployments stay. "
          f"Their old records bring their old site back. No email: the notice was the last one.")
    return 0


def _review_hold(slug: str) -> str:
    """'' when the review ask may go to this client now, else why not (stderr). A paying client only — every
    payment in, none still open — never someone opted out or held, never while they wait on an answer from us,
    and in weekday business hours like every other outbound note to a client."""
    try:
        import check_payments as cp
        paid_live = cp.paid_slugs(live_only=True)
        open_links = {lk.get("slug") for lk in cp.chase_links()}
    except Exception as e:
        return f"cannot read the payments state ({type(e).__name__})"
    if slug not in paid_live:
        return "no LIVE payment on file — the ask goes to a paying client"
    if slug in open_links:
        return "a payment link is still open — the ask waits until they have finished paying"
    # the thank-you for a payment comes first, and the ask never rides in on it: an unhandled paid event holds it,
    # and so does a payment younger than REVIEW_ASK_DAYS (a pay-when-live client who pays on the notice, day 14+)
    try:
        if any((e.get("slug") or "") == slug for e in cp.pending()):
            return "a payment just came in — the thank-you goes first; the ask waits"
        last_paid = max((str(e.get("paid_at") or e.get("ts") or "") for e in cp.events()
                         if e.get("event") == "paid" and e.get("mode") == "LIVE" and (e.get("slug") or "") == slug),
                        default="")
    except Exception as e:
        return f"cannot read the payments state ({type(e).__name__})"
    if last_paid and _age_days(last_paid) < REVIEW_ASK_DAYS:
        return f"their last payment is under {REVIEW_ASK_DAYS} days old — the ask waits, so it never rides in on the thank-you"
    try:
        from check_replies import opted_out_addresses, held_addresses
        quiet = opted_out_addresses() | held_addresses()
    except Exception:
        return "cannot read the opt-out list"
    addr = cp.client_address(slug)
    if not addr:
        return "cannot tell which address is theirs"
    if addr in quiet:
        return "opted out or held — never asked; the owner's if anyone's"
    hold = cp.waiting_on_us(slug)
    if hold is not False:
        return ("they are waiting on an answer from us — that answer comes first" if hold
                else "cannot tell whether they are waiting on us")
    hours = cp.in_business_hours()
    if hours is not True:
        return "waiting for weekday business hours" if hours is False else "cannot read the send window"
    return ""


def pending() -> list[dict]:
    """What the reply mission must act on: a site attached but the client not yet
    emailed the records, a site live but the client not yet told, or an apex
    that is live while www still points elsewhere (one nudge) — and, once per
    paying client, the review ask REVIEW_ASK_DAYS after the you're-live note."""
    out = []
    for slug, st in sorted(launches().items()):
        stage = st.get("stage")
        base = {"slug": slug, "domain": st.get("domain"), "business": st.get("business")}
        if stage == "attached":
            out.append({**base, "action": "email_dns_steps", "since": st.get("attached_at") or st.get("updated"),
                        **({"txt": st["txt"]} if st.get("txt") else {})})
        elif stage == "live":
            # payment_on_file False = pay when live: the note carries the full-price link (--after-live);
            # True = they paid half first: the balance link. None = could not tell — ask before minting.
            out.append({**base, "action": "announce_live", "since": st.get("live_at") or st.get("updated"),
                        "url": f"https://{st.get('domain')}", "payment_on_file": payment_on_file(slug)})
        elif stage == "emailed" and st.get("apex_live_at") and not st.get("www_nipbiz_at"):
            out.append({**base, "action": "nudge_www", "since": st.get("apex_live_at"),
                        "www_value": st.get("www_value", "")})
        elif (stage in ("attached", "emailed") and not st.get("apex_live_at")
              and not st.get("dns_nipbiz_at")
              and _age_days(st.get("emailed_at") or st.get("attached_at") or st.get("updated", "")) >= DNS_NUDGE_DAYS):
            # they paid, we deployed, we sent the records — and nothing moved. One
            # polite nudge in the thread, ever, before this launch is left to go
            # stale in silence (a paid client is never abandoned quietly).
            out.append({**base, "action": "nudge_dns",
                        "since": st.get("emailed_at") or st.get("attached_at") or st.get("updated"),
                        "days_waiting": round(_age_days(st.get("emailed_at") or st.get("attached_at") or st.get("updated", "")), 1),
                        "dns_host": st.get("dns_host") or "generic",
                        "records": {"apex": CS.get("apex_ip"), "www": CS.get("www_cname"),
                                    **({"txt": st["txt"]} if st.get("txt") else {})}})
        elif (stage == "announced" and not st.get("review_asked_at")
              and _age_days(st.get("announced_at") or "") >= REVIEW_ASK_DAYS):
            # ONE note, ever: how is it going, the Google review link (left out while
            # agency_site.google_review_url is empty), an introduction, and may I quote you
            why = _review_hold(slug)
            if why:
                # stderr, never stdout: `--pending --count` is an integer the gate parses
                print(f"[review] {st.get('business') or slug} — the review ask is held: {why}", file=sys.stderr)
                continue
            url = str((CFG.get("agency_site") or {}).get("google_review_url") or "").strip()
            out.append({**base, "action": "ask_review", "since": st.get("announced_at"),
                        "days_since_live": round(_age_days(st.get("announced_at") or ""), 1),
                        "review_url": url, "review_line": bool(url)})
    return out


def status(brief: bool = False) -> int:
    ls = launches()
    inflight = [s for s in ls.values() if s.get("stage") in ("planned", "deployed", "attach_failed", "attached", "emailed")
                and not s.get("stale_at")]
    stale = [s for s in ls.values() if s.get("stale_at") and s.get("stage") not in ("live", "announced", *TERMINALS)]
    live_unannounced = [s for s in ls.values() if s.get("stage") == "live"]
    done = [s for s in ls.values() if s.get("stage") == "announced"]
    released = [s for s in ls.values() if s.get("stage") == "released"]
    if brief:
        print(f"{len(inflight)} in flight, {len(live_unannounced)} live not announced, {len(done)} delivered"
              + (f", {len(stale)} stale" if stale else "") + (f", {len(released)} released unpaid" if released else ""))
        return 0
    if not ls:
        print("no client launches yet")
        return 0
    for slug, st in sorted(ls.items()):
        flag = " (stale)" if st.get("stale_at") and st.get("stage") not in ("live", "announced", *TERMINALS) else ""
        print(f"{slug:<32} {st.get('stage', '?') + flag:<18} {st.get('domain') or '-':<28} "
              f"{registrar_guide(st.get('dns_host') or 'generic')['label'][:22]:<22} {st.get('updated', '')[:16]}")
    return 0


def mark(slug: str, what: str) -> int:
    slug = check_slug(slug)
    if what not in MARKS:
        print("mark must be one of: " + " ".join(MARKS))
        return 1
    st = launches().get(slug)
    if not st:
        print(f"unknown launch {slug} — run --plan / --deploy first")
        return 1
    if st.get("stage") == "released":
        print(f"REFUSED — {slug} was released (nothing paid after the notice); the deal is over and no step is owed")
        return 1
    if what == "review_asked" and st.get("stage") != "announced":
        print(f"REFUSED — {slug} is {st.get('stage')}; the review ask follows the you're-live note (announced)")
        return 1
    if what == "emailed" and st.get("stage") in ("live", "announced"):
        print(f"REFUSED — {slug} is already {st['stage']}; marking it emailed would re-open the hand-over")
        return 1
    record(slug, what, domain=st.get("domain", ""))
    print(f"MARKED {slug} {what}")
    return 0


# ── CLI ───────────────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--slug")
    ap.add_argument("--domain", help="the CLIENT's domain (hollisfarm.com); optional with --deploy only for a client "
                                     "with a payment on file (under closing.pay_when_live, nothing paid + no domain, "
                                     "or a domain that is NXDOMAIN, is refused: half to start first)")
    ap.add_argument("--business", default="", help="defaults to the site's <title> before the dash")
    ap.add_argument("--first-name", default="")
    ap.add_argument("--deploy", action="store_true", help="deploy to Vercel (+ attach the domain, then plan)")
    ap.add_argument("--plan", action="store_true", help="write launch.md + launch-email.txt (default)")
    ap.add_argument("--check", action="store_true", help="LIVE= / NOT_LIVE_YET= for one launch")
    ap.add_argument("--check-all", action="store_true", help="cron: poll every launch in flight")
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--brief", action="store_true")
    ap.add_argument("--pending", action="store_true", help="JSON per launch needing the reply mission")
    ap.add_argument("--count", action="store_true")
    ap.add_argument("--mark", nargs=2, metavar=("SLUG", "WHAT"),
                    help="emailed | announced | www_nipbiz | dns_nipbiz | review_asked | abandoned")
    ap.add_argument("--release", metavar="SLUG",
                    help="pay when live, after the unpaid notice's date: take <domain> + www off our Vercel project "
                         "(refuses for a paid client, or before that date)")
    ap.add_argument("--vercel-plan", action="store_true", help="print VERCEL_PLAN=… for the configured team (needs VERCEL_TOKEN)")
    a = ap.parse_args()

    if a.vercel_plan:
        tok = os.getenv("VERCEL_TOKEN", "").strip()
        if not tok:
            print("REFUSED — VERCEL_TOKEN not set (agents/deploy/clawbot.env)")
            return 2
        p = vercel_plan(tok, str(CS.get("vercel_team_id") or ""))
        print(f"VERCEL_PLAN={p or 'unknown'} team={CS.get('vercel_team_id') or '(personal account)'}"
              + ("  ← client launches refuse on hobby; upgrade to Pro" if p == "hobby" else ""))
        return 0 if p and p != "hobby" else 1
    if a.mark:
        return mark(a.mark[0], a.mark[1])
    if a.release:
        return release(a.release)
    if a.status:
        return status(brief=a.brief)
    if a.pending or a.count:
        rows = pending()
        if a.count:
            print(len(rows))
        else:
            for r in rows:
                print(json.dumps(r, ensure_ascii=False))
        return 0
    if a.check_all:
        return check_all(notify=not a.no_notify)
    if not a.slug:
        ap.error("--slug is required")
    slug = check_slug(a.slug)
    if a.check:
        domain = norm_domain(a.domain) if a.domain else ""
        live, _ = check(slug, domain)
        return 0 if live else 1
    domain = norm_domain(a.domain) if a.domain else ""
    if a.deploy:
        return deploy(slug, domain, business=a.business, first_name=a.first_name)
    if not domain:
        ap.error("--domain is required for --plan (the client's own domain)")
    plan(slug, domain, business=a.business, first_name=a.first_name)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValueError as e:
        print(f"REFUSED — {e}")
        sys.exit(2)
