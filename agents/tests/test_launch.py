#!/usr/bin/env python3
"""Client-domain launches + Stripe payment watcher + reply attachments — offline.
Fake DoH / RDAP / HTTP / vercel CLI + API / Stripe; temp state dir; no network."""
import contextlib, hashlib, io, json, os, pathlib, re, sys, tempfile, types
from email.message import EmailMessage

TMP = pathlib.Path(tempfile.mkdtemp(prefix="launch-test-"))
os.environ["CLAWBOT_STATE_DIR"] = str(TMP / "state")
for k in ("CLAWBOT_CONFIG", "VERCEL_TOKEN", "RAMP_NOW", "STRIPE_SECRET_KEY"):
    os.environ.pop(k, None)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import launch_site as L, check_payments as P, check_replies as R, prepare_payment as PP  # noqa: E402

checks = {}
CLIENTS = TMP / "clients"; F = CLIENTS / "test-farm"; (F / "img").mkdir(parents=True)
TITLE = "Test Farm — Organic produce in Nevada City, California"
(F / "index.html").write_text(f"<html><head><title>{TITLE}</title></head><body>hi</body></html>")
(F / "img" / "hero.jpg").write_bytes(b"\xff\xd8jpg"); (F / "vercel.json").write_text("{}")
(F / "outreach.md").write_text("research + dana@example.com"); (F / "thread.md").write_text("x")
(F / "draft.txt").write_text("x"); (F / "launch.md").write_text("x")
(F / ".vercel").mkdir(); (F / ".vercel" / "project.json").write_text("{}")
L.CLIENTS = CLIENTS; PP.CLIENTS = CLIENTS
L.our_address = lambda: "hey@youragency.com"
L.deploy_refusals = lambda: []     # the real one is exercised on its own below
sent_notes = []
fake_notify = types.ModuleType("notify"); fake_notify.send = lambda title, text: sent_notes.append((title, text)) or True
sys.modules["notify"] = fake_notify

# ── fakes ────────────────────────────────────────────────────────────────────
DNS = {}
def fake_doh(name, rtype="A"):
    return DNS.get((name, rtype), {"Status": 0, "Answer": []})
def A(name, *ips):  DNS[(name, "A")] = {"Status": 0, "Answer": [{"name": name, "type": 1, "data": ip} for ip in ips]}
def CN(name, target): DNS[(name, "A")] = {"Status": 0, "Answer": [{"name": name, "type": 5, "data": target + "."}]}
def MX(name, *hosts): DNS[(name, "MX")] = {"Status": 0, "Answer": [{"name": name, "type": 15, "data": f"10 {h}."} for h in hosts]}
def NS(name, *hosts): DNS[(name, "NS")] = {"Status": 0, "Answer": [{"name": name, "type": 2, "data": h + "."} for h in hosts]}
L.doh_query = fake_doh
RDAP = {"registrar": "GoDaddy.com, LLC", "nameservers": ["ns1.domaincontrol.com", "ns2.domaincontrol.com"], "status": []}
L.rdap_lookup = lambda d: dict(RDAP) if RDAP else {}
HTTP = {}   # url -> (code, body, err); "*" = default
L.http_get = lambda url: HTTP.get(url, HTTP.get("*", (0, "", "ConnectionError")))
API = {}    # (method, path) -> (code, json)
L.vercel_api = lambda method, path, token, params=None: API.get((method, path), (404, {}))
def api_domain(project, host, verified=True, txt=""):
    j = {"name": host, "verified": verified}
    if txt:
        j["verification"] = [{"type": "TXT", "domain": "_vercel." + host, "value": txt}]
    API[("GET", f"/v9/projects/{project}/domains/{host}")] = (200, j)
VERCEL_CALLS, STAGED = [], {}
VERCEL_OUT = {"link": (0, "Linked to your-github-users-projects/test-farm-site"),
              "deploy": (0, "Deploying…\nhttps://test-farm-site-abc123-your-github-users-projects.vercel.app\n"),
              "domains": (0, "> Success! Domain added to project test-farm-site\n")}
def fake_vercel(args, cwd=None):
    VERCEL_CALLS.append((list(args), str(cwd) if cwd else None))
    if args[0] == "deploy" and cwd:
        STAGED["files"] = sorted(str(p.relative_to(cwd)) for p in pathlib.Path(cwd).rglob("*") if p.is_file())
    return VERCEL_OUT.get(args[0], (0, ""))
L.run_vercel = fake_vercel
PLAN = {"plan": "pro"}
L.vercel_plan = lambda tok, team="": PLAN["plan"]
DEPLOY_URL = "https://test-farm-site-abc123-your-github-users-projects.vercel.app"
PUBLIC_URL = "https://test-farm-site.vercel.app"
GOOD = (200, f"<html><title>{TITLE}</title>", None)

def out(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        try:
            rc = fn(*a, **k)
        except SystemExit as e:
            rc = e.code
    return rc, buf.getvalue()
def outerr(fn, *a, **k):
    """(rc, stdout, stderr) — operator diagnostics go to stderr so stdout stays parseable."""
    so, se = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
        try:
            rc = fn(*a, **k)
        except SystemExit as e:
            rc = e.code
    return rc, so.getvalue(), se.getvalue()


def refuses(d):
    try:
        L.norm_domain(d); return False
    except ValueError:
        return True
VOICE = re.compile(r"\bAI\b|automat|\bbot\b|my system", re.I)

# ── inputs ───────────────────────────────────────────────────────────────────
checks["norm strips scheme/www/path"] = L.norm_domain("https://www.HollisFarm.com/about?x=1") == "hollisfarm.com"
checks["refuses our own domain"] = refuses("youragency.com") and refuses("preview.youragency.com")
checks["refuses builders + junk"] = all(refuses(d) for d in ("x-preview.vercel.app", "smithfarm.godaddysites.com", "smith.wixsite.com", "shop.myshopify.com", "not a domain", "localhost"))
checks["godaddy from nameservers"] = L.dns_host(["ns1.domaincontrol.com"], "") == "godaddy"
checks["cloudflare beats registrar name"] = L.dns_host(["amy.ns.cloudflare.com"], "GoDaddy.com, LLC") == "cloudflare"
checks["registrar name fallback"] = L.dns_host([], "Network Solutions, LLC") == "networksolutions"
checks["tucows is NOT hover"] = L.dns_host(["ns1.someresellerhost.net"], "Tucows Domains Inc.") == "generic"
checks["google cloud dns is not squarespace"] = L.dns_host(["ns-cloud-a1.googledomains.com"], "GoDaddy.com, LLC") == "generic"
checks["google domains → squarespace"] = L.dns_host(["ns-cloud-a1.googledomains.com"], "Squarespace Domains II LLC") == "squarespace" and L.dns_host(["ns1.googledomains.com"], "Google LLC") == "squarespace"
checks["unknown nameservers never fall back to the registrar's panel"] = L.dns_host(["ns1.hostmonster.com"], "GoDaddy.com, LLC") == "generic"
checks["turbify never says cancel"] = "cancel anything" in " ".join(L.REGISTRARS["turbify"]["steps"]) and "you can cancel" not in " ".join(L.REGISTRARS["turbify"]["steps"])
checks["godaddy delegate level exists"] = "Domains Only" in L.REGISTRARS["godaddy"]["delegate"] and "Invite to Access" in L.REGISTRARS["godaddy"]["delegate"]
checks["squarespace deletes defaults first"] = "Squarespace Defaults" in L.REGISTRARS["squarespace"]["steps"][1]
checks["generic names the nameservers"] = "ns1.foo.net" in L.registrar_guide("generic", ["ns1.foo.net", "ns2.foo.net"])["steps"][0]
(CLIENTS / "ent-farm").mkdir(); (CLIENTS / "ent-farm" / "index.html").write_text("<title>Hen &amp; Harvest &mdash; Pasture raised | Denair</title>")
checks["business name unescaped"] = L.business_from_title("ent-farm") == "Hen & Harvest"
import importlib
spec = importlib.util.spec_from_file_location("launch_site_fresh", pathlib.Path(L.__file__)); LF = importlib.util.module_from_spec(spec); spec.loader.exec_module(LF)
os.environ["RAMP_NOW"] = "2026-01-01T00:00:00+00:00"
rr = LF.deploy_refusals(); os.environ.pop("RAMP_NOW")
checks["deploy_refusals: real hooks"] = any("RAMP_NOW" in x for x in rr) and any("temp dir" in x for x in rr)
checks["deploy_refusals: clean env"] = (lambda: (os.environ.pop("CLAWBOT_STATE_DIR"), r := LF.deploy_refusals(), os.environ.__setitem__("CLAWBOT_STATE_DIR", str(TMP / "state")))[1])() == []

# ── plan: launch.md + the client email (GoDaddy, MX present) ─────────────────
A("hollisfarm.com", "98.136.103.23"); CN("www.hollisfarm.com", "hollisfarm.com"); MX("hollisfarm.com", "mx1.privateemail.com"); NS("hollisfarm.com", "ns1.domaincontrol.com")
rc, o = out(L.plan, "test-farm", "hollisfarm.com", first_name="Dana")
md = (F / "launch.md").read_text(); em = (F / "launch-email.txt").read_text()
checks["plan prints PLAN + paths"] = "PLAN slug=test-farm domain=hollisfarm.com" in o and "CLIENT_EMAIL=" in o and "dns_host=GoDaddy" in o
checks["email: two lines, both records"] = "Once two lines are changed at GoDaddy, where hollisfarm.com's DNS lives" in em and "A     @         76.76.21.21" in em and "CNAME www       cname.vercel-dns.com" in em
checks["email: business + first name"] = em.startswith("Hi Dana,") and "Test Farm's new site" in em
checks["email: current values"] = "right now @ points at 98.136.103.23 and www at hollisfarm.com" in em
checks["email: mail line when MX"] = "don't touch any MX or TXT records that are already there" in em
checks["email: delegate + screenshot paths"] = "Domains Only" in em and "screenshot" in em and "hey@youragency.com" in em
checks["email: voice (word boundaries)"] = not VOICE.search(em)
checks["email: no sign-off (send_email adds it)"] = "— Your Name" not in em and em.rstrip().endswith("email you the moment it's live.")
checks["email: honest propagation"] = "occasionally a day or two" in em
checks["launch.md: project + registrar + mx"] = "test-farm-site" in md and "GoDaddy.com, LLC" in md and "mx1.privateemail.com" in md
checks["planned only → nothing pending"] = L.pending() == [] and L.launches()["test-farm"]["stage"] == "planned"
checks["plan refuses missing folder"] = out(L.plan, "nope-farm", "hollisfarm.com")[0] not in (0, None)
# MX lookup failed → keep the email-safety line; launch.md says unknown
DNS[("hollisfarm.com", "MX")] = {"Status": 2}
out(L.plan, "test-farm", "hollisfarm.com", first_name="Dana")
checks["mx unverified → safety line + launch.md unknown"] = "already there" in (F / "launch-email.txt").read_text() and "MX unknown" in (F / "launch.md").read_text()
MX("hollisfarm.com", "mx1.privateemail.com")
# registrar name missing but RDAP answered
RDAP.update(registrar="")
out(L.plan, "test-farm", "hollisfarm.com")
checks["launch.md: empty registrar ≠ RDAP down"] = "name not published" in (F / "launch.md").read_text()
RDAP.update(registrar="GoDaddy.com, LLC")
# www missing entirely
DNS[("www.hollisfarm.com", "A")] = {"Status": 0, "Answer": []}
out(L.plan, "test-farm", "hollisfarm.com")
checks["email: no www record wording"] = "there is no www record yet — change the first and add the second" in (F / "launch-email.txt").read_text()
CN("www.hollisfarm.com", "hollisfarm.com")
# domain already on Vercel DNS → short email, no table
RDAP.update(nameservers=["ns1.vercel-dns.com", "ns2.vercel-dns.com"])
out(L.plan, "test-farm", "hollisfarm.com", first_name="Dana")
vem = (F / "launch-email.txt").read_text()
checks["vercel-dns host → nothing to type"] = "nothing for you to type" in vem and "76.76.21.21" not in vem and "screenshot" not in vem
RDAP.update(nameservers=["ns1.domaincontrol.com", "ns2.domaincontrol.com"])

# ── deploy refusals ──────────────────────────────────────────────────────────
rc, o = out(L.deploy, "test-farm", "hollisfarm.com")
checks["deploy refuses without token"] = rc == 2 and "VERCEL_TOKEN" in o
os.environ["VERCEL_TOKEN"] = "vercel_test_token"
PLAN["plan"] = "hobby"
rc, o = out(L.deploy, "test-farm", "hollisfarm.com")
checks["deploy refuses on Hobby"] = rc == 3 and "Hobby" in o and "Pro" in o and VERCEL_CALLS == []
PLAN["plan"] = "pro"

# ── deploy: staging, scope, verify, attach ───────────────────────────────────
HTTP[DEPLOY_URL] = GOOD
api_domain("test-farm-site", "hollisfarm.com"); api_domain("test-farm-site", "www.hollisfarm.com")
rc, o = out(L.deploy, "test-farm", "hollisfarm.com", first_name="Dana")
checks["deploy ok: SITE_URL + PUBLIC_URL"] = rc == 0 and f"SITE_URL={DEPLOY_URL} (serves the page)" in o and f"PUBLIC_URL={PUBLIC_URL}" in o
checks["only public files staged"] = STAGED.get("files") == ["img/hero.jpg", "index.html", "vercel.json"]
link = [c for c in VERCEL_CALLS if c[0][0] == "link"][0]
checks["linked to <slug>-site in team scope, from the staging dir"] = "test-farm-site" in link[0] and "--scope" in link[0] and "team_" in " ".join(link[0]) and link[1] and link[1] != str(F)
checks["deploy without --name after a link"] = any(c[0][:3] == ["deploy", "--prod", "--yes"] and "--name" not in c[0] for c in VERCEL_CALLS)
checks["attached apex + www with scope"] = [c[0][2] for c in VERCEL_CALLS if c[0][0] == "domains"] == ["hollisfarm.com", "www.hollisfarm.com"] and all("--scope" in c[0] for c in VERCEL_CALLS if c[0][0] == "domains")
st = L.launches()["test-farm"]
checks["stage attached + urls kept"] = st["stage"] == "attached" and st["deploy_url"] == DEPLOY_URL and st["public_url"] == PUBLIC_URL
checks["pending: email_dns_steps"] = [p["action"] for p in L.pending()] == ["email_dns_steps"]
checks["token never printed or written"] = all("vercel_test_token" not in x for x in (o, (F / "launch.md").read_text(), (F / "launch-email.txt").read_text()))
out(L.plan, "test-farm", "hollisfarm.com")
checks["launch.md keeps the deployment after a bare --plan"] = DEPLOY_URL in (F / "launch.md").read_text() and L.launches()["test-farm"]["stage"] == "attached"

# unverified attach (domain held in another Vercel account) → three lines
(CLIENTS / "txt-farm").mkdir(); (CLIENTS / "txt-farm" / "index.html").write_text("<title>Txt Farm — Auburn</title>")
HTTP["https://txt-farm-site-abc123-your-github-users-projects.vercel.app"] = (200, "<title>Txt Farm — Auburn</title>", None)
VERCEL_OUT["deploy"] = (0, "https://txt-farm-site-abc123-your-github-users-projects.vercel.app\n")
api_domain("txt-farm-site", "txtfarm.com", verified=False, txt="vc-domain-verify=txtfarm.com,abc123"); api_domain("txt-farm-site", "www.txtfarm.com", verified=False)
A("txtfarm.com", "1.2.3.4"); NS("txtfarm.com", "ns1.domaincontrol.com")
rc, o = out(L.deploy, "txt-farm", "txtfarm.com", first_name="Ann")
tem = (CLIENTS / "txt-farm" / "launch-email.txt").read_text()
checks["unverified attach → attached + TXT captured"] = rc == 0 and "vc-domain-verify=txtfarm.com,abc123" in o and L.launches()["txt-farm"]["stage"] == "attached" and L.launches()["txt-farm"]["txt"] == "vc-domain-verify=txtfarm.com,abc123"
checks["email: three lines + TXT explained"] = "Once three lines" in tem and "TXT   _vercel   vc-domain-verify=txtfarm.com,abc123" in tem and "proves to my hosting" in tem and "Type TXT, Host _vercel" in tem
checks["pending row carries txt"] = [p.get("txt") for p in L.pending() if p["slug"] == "txt-farm"] == ["vc-domain-verify=txtfarm.com,abc123"]

# attach failed outright → no hand-over email owed
(CLIENTS / "bad-farm").mkdir(); (CLIENTS / "bad-farm" / "index.html").write_text("<title>Bad Farm — Colfax</title>")
HTTP["https://bad-farm-site-abc123-your-github-users-projects.vercel.app"] = (200, "<title>Bad Farm — Colfax</title>", None)
VERCEL_OUT["deploy"] = (0, "https://bad-farm-site-abc123-your-github-users-projects.vercel.app\n")
VERCEL_OUT["domains"] = (1, "Error: Cannot add badfarm.com since it's already assigned to another project.\n")
A("badfarm.com", "1.2.3.4")
rc, o = out(L.deploy, "bad-farm", "badfarm.com")
checks["attach failed → rc 4, ATTACH_FAILED, stage attach_failed, not pending"] = rc == 4 and "ATTACH_FAILED" in o and "ATTACH_FAILED" in (CLIENTS / "bad-farm" / "launch.md").read_text() and L.launches()["bad-farm"]["stage"] == "attach_failed" and not [p for p in L.pending() if p["slug"] == "bad-farm"]
VERCEL_OUT["domains"] = (0, "> Success!\n")

# deployment that does not serve the page → nothing attached
(CLIENTS / "dud-farm").mkdir(); (CLIENTS / "dud-farm" / "index.html").write_text("<title>Dud Farm — Grass Valley</title>")
VERCEL_OUT["deploy"] = (0, "https://dud-farm-site-abc123-your-github-users-projects.vercel.app\n")
HTTP["https://dud-farm-site-abc123-your-github-users-projects.vercel.app"] = (401, "Authentication Required", None)
HTTP["https://dud-farm-site.vercel.app"] = (200, "<title>Something else</title>", None)
n_dom = len([c for c in VERCEL_CALLS if c[0][0] == "domains"])
rc, o = out(L.deploy, "dud-farm", "dudfarm.com")
checks["DEPLOY_UNVERIFIED → rc 1, no attach"] = rc == 1 and "DEPLOY_UNVERIFIED=" in o and len([c for c in VERCEL_CALLS if c[0][0] == "domains"]) == n_dom
# protected generated URL but the public alias serves the page → fine
HTTP["https://dud-farm-site.vercel.app"] = (200, "<title>Dud Farm — Grass Valley</title>", None)
api_domain("dud-farm-site", "dudfarm.com"); api_domain("dud-farm-site", "www.dudfarm.com")
rc, o = out(L.deploy, "dud-farm", "dudfarm.com")
checks["public alias verifies a protected deployment"] = rc == 0 and "SITE_URL=" in o

# ── pay when live is only for a business that already OWNS its domain (the owner, 2026-11-18) ──
# nothing paid + no domain, or a domain no resolver knows (NXDOMAIN: never registered / lapsed) → REFUSED: they
# need a domain, so the old order — half to start, before any work. Sandboxed: launches + payments restored after.
_cl = L.CFG.setdefault("closing", {}); _pwl_box = _cl.get("pay_when_live", "__unset__"); _cl["pay_when_live"] = True
_launch_box = L.LAUNCHES.read_text() if L.LAUNCHES.exists() else ""
_ev_box = P.EVENTS.read_text() if P.EVENTS.exists() else None
NOPAY = CLIENTS / "nopay-farm"; NOPAY.mkdir(); (NOPAY / "index.html").write_text("<title>Nopay Farm — Truckee</title>")
VERCEL_OUT["deploy"] = (0, "https://nopay-farm-site-abc123-your-github-users-projects.vercel.app\n")
HTTP["https://nopay-farm-site-abc123-your-github-users-projects.vercel.app"] = (200, "<title>Nopay Farm — Truckee</title>", None)
api_domain("nopay-farm-site", "nopayfarm.com"); api_domain("nopay-farm-site", "www.nopayfarm.com")
DOH_CALLS, PLAN_CALLS = [], []
_real_doh, _real_plan = L.doh_query, L.vercel_plan
L.doh_query = lambda name, rtype="A": DOH_CALLS.append((name, rtype)) or fake_doh(name, rtype)
L.vercel_plan = lambda tok, team="": PLAN_CALLS.append(1) or PLAN["plan"]
def _quiet_refusal(o):
    """No Vercel CLI call, no Vercel API call, nothing recorded for the slug."""
    return len(VERCEL_CALLS) == _nv and PLAN_CALLS == [] and "nopay-farm" not in L.launches()
def _half_line(o):
    return (o.startswith("REFUSED — ") and o.count("\n") == 1 and "already owns its domain" in o
            and "needs a domain (or a new business email) pays half to start first" in o
            and 'python3 agents/prepare_payment.py --amount <half the quoted price> --client "Nopay Farm" '
                '--slug nopay-farm --stage first — then --deploy.' in o)
_nv = len(VERCEL_CALLS)
rc, o = out(L.deploy, "nopay-farm", "")
checks["pay when live, nothing paid, no --domain → REFUSED (exit 2): half to start first, the exact command"] = (
    rc == 2 and _half_line(o) and "no --domain and nothing paid for nopay-farm" in o)
checks["…refused offline: no DNS lookup, no Vercel call of any kind, nothing recorded"] = DOH_CALLS == [] and _quiet_refusal(o)
DNS[("nopayfarm.com", "A")] = {"Status": 3}                              # a resolver ANSWERED: no such domain
rc, o = out(L.deploy, "nopay-farm", "nopayfarm.com")
checks["pay when live, nothing paid, domain NXDOMAIN (not registered / lapsed) → REFUSED, half to start"] = (
    rc == 2 and _half_line(o) and "nopayfarm.com does not resolve at all (NXDOMAIN" in o and _quiet_refusal(o))
rc, o = out(L.deploy, "nopay-farm", "nopayfarm.com", business='Nopay "Farm"')
checks["…--business names the client in the command (quotes never break it)"] = rc == 2 and "--client \"Nopay 'Farm'\"" in o
DNS[("nopayfarm.com", "A")] = {"Status": 2}                              # SERVFAIL: proves nothing
rc, o = out(L.deploy, "nopay-farm", "nopayfarm.com")
checks["…a SERVFAIL is not NXDOMAIN: never refused for that (deploys, pay when live)"] = (
    rc == 0 and "REFUSED" not in o and "SITE_URL=" in o and len(VERCEL_CALLS) > _nv)
DNS[("nopayfarm.com", "A")] = None                                       # no resolver reachable
rc, o = out(L.deploy, "nopay-farm", "nopayfarm.com")
checks["…an unreachable resolver is not NXDOMAIN either: deploys"] = rc == 0 and "REFUSED" not in o
A("nopayfarm.com", "98.136.103.23"); CN("www.nopayfarm.com", "nopayfarm.com")   # theirs, resolving (a broken site is fine)
rc, o = out(L.deploy, "nopay-farm", "nopayfarm.com")
checks["pay when live, nothing paid, a domain that resolves → deploys + attaches (nothing due until it works)"] = (
    rc == 0 and "REFUSED" not in o and L.launches()["nopay-farm"]["stage"] == "attached")
# the rail is off unless closing.pay_when_live is a plain true: the old order's rules, exactly as before
L.LAUNCHES.write_text(_launch_box); DNS[("nopayfarm.com", "A")] = {"Status": 3}
for _v in (False, "yes"):
    _cl["pay_when_live"] = _v
    L.LAUNCHES.write_text(_launch_box)                                  # each round from no launch on file
    rc, o = out(L.deploy, "nopay-farm", "")
    rc2, o2 = out(L.deploy, "nopay-farm", "nopayfarm.com")
    checks[f"pay_when_live={_v!r} → the rail is off: no domain deploys only, an NXDOMAIN domain deploys as before"] = (
        rc == 0 and "DEPLOYED_ONLY=" in o and "PUBLIC_URL=https://nopay-farm-site.vercel.app" in o
        and rc2 == 0 and "REFUSED" not in o2 and "SITE_URL=" in o2)
_cl["pay_when_live"] = True
L.LAUNCHES.write_text(_launch_box)
# the payments state cannot be read → never treated as paid, never deployed blind
_real_paid = P.paid_slugs
def _unreadable(live_only=False): raise OSError("disk")
P.paid_slugs = _unreadable
DOH_CALLS.clear(); PLAN_CALLS.clear(); _nv = len(VERCEL_CALLS)
rc, o = out(L.deploy, "nopay-farm", "")
rc2, o2 = out(L.deploy, "nopay-farm", "nopayfarm.com")
checks["payments state unreadable + no domain / NXDOMAIN → REFUSED (never deployed blind), half to start"] = (
    L.payment_on_file("nopay-farm") is None and rc == 2 and rc2 == 2 and _half_line(o) and _half_line(o2)
    and "cannot read the payments state" in o and "never deploying blind" in o
    and "cannot read the payments state" in o2 and "NXDOMAIN" in o2 and _quiet_refusal(o2))
P.paid_slugs = _real_paid
# a sandbox click is not a payment: TEST or unknown-mode paid events never open the gate (check_payments: "never
# counted for the gate"), nor re-launch a released client
P.EVENTS.parent.mkdir(parents=True, exist_ok=True)
for _mode in ("TEST", ""):
    P.EVENTS.write_text(json.dumps({"ts": "2026-11-18T10:00:00+00:00", "event": "paid", "link_id": "pl_t", "slug": "nopay-farm",
                                    "stage": "first", "mode": _mode, "amount": 400}) + "\n")
    L.LAUNCHES.write_text(_launch_box)
    rc, o = out(L.deploy, "nopay-farm", "")
    rc2, o2 = out(L.deploy, "nopay-farm", "nopayfarm.com")
    checks[f"a {_mode or 'no'}-mode paid event is not a payment: no domain / NXDOMAIN still REFUSED, half to start"] = (
        rc == 2 and rc2 == 2 and _half_line(o) and _half_line(o2))
    L.LAUNCHES.write_text(_launch_box + json.dumps({"ts": "2026-11-01T10:00:00+00:00", "slug": "nopay-farm", "event": "released",
                                                    "domain": "nopayfarm.com"}) + "\n")
    rc3, o3 = out(L.deploy, "nopay-farm", "nopayfarm.com")
    checks[f"…nor re-launches a released client ({_mode or 'no'}-mode)"] = rc3 == 2 and "was released" in o3
P.EVENTS.write_text("")
L.LAUNCHES.write_text(_launch_box)
# the change round: an unpaid pay-when-live client already on their domain is re-deployed with no --domain — the
# domain on file stays, it is never the half-to-start refusal, and the launch never records an empty domain
A("nopayfarm.com", "98.136.103.23"); CN("www.nopayfarm.com", "nopayfarm.com")
for _e in ("deployed", "attached", "emailed", "live", "announced"):
    L.record("nopay-farm", _e, domain="nopayfarm.com")
rc, o = out(L.deploy, "nopay-farm", "")
checks["a change-round re-deploy with no --domain keeps the domain on file: no REFUSED, not half to start"] = (
    rc == 0 and "REFUSED" not in o and L.launches()["nopay-farm"]["domain"] == "nopayfarm.com"
    and L.launches()["nopay-farm"]["stage"] == "announced")
L.LAUNCHES.write_text(_launch_box)
DNS[("nopayfarm.com", "A")] = {"Status": 3}
# a client WITH a payment on file (any stage) deploys exactly as before, domain or not — NXDOMAIN included
P.EVENTS.parent.mkdir(parents=True, exist_ok=True)
P.EVENTS.write_text(json.dumps({"ts": "2026-11-18T10:00:00+00:00", "event": "paid", "link_id": "pl_np", "slug": "nopay-farm",
                                "stage": "first", "mode": "LIVE", "amount": 400}) + "\n")
rc, o = out(L.deploy, "nopay-farm", "nopayfarm.com")
checks["paid half first + an NXDOMAIN domain → deploys as before (attached; launch.md flags NXDOMAIN)"] = (
    rc == 0 and "REFUSED" not in o and "NXDOMAIN" in (NOPAY / "launch.md").read_text())
L.doh_query, L.vercel_plan = _real_doh, _real_plan
L.LAUNCHES.write_text(_launch_box)
if _ev_box is None:
    P.EVENTS.unlink(missing_ok=True)
else:
    P.EVENTS.write_text(_ev_box)
if _pwl_box == "__unset__":
    _cl.pop("pay_when_live", None)
else:
    _cl["pay_when_live"] = _pwl_box

# no domain yet → deploy only: the old order's PAID client (half to start is on file), domain to come
(CLIENTS / "new-farm").mkdir(); (CLIENTS / "new-farm" / "index.html").write_text("<title>New Farm — Fairview</title>")
VERCEL_OUT["deploy"] = (0, "https://new-farm-site-abc123-your-github-users-projects.vercel.app\n")
HTTP["https://new-farm-site-abc123-your-github-users-projects.vercel.app"] = (200, "<title>New Farm — Fairview</title>", None)
_ev_box = P.EVENTS.read_text() if P.EVENTS.exists() else None
P.EVENTS.parent.mkdir(parents=True, exist_ok=True)
P.EVENTS.write_text(json.dumps({"ts": "2026-11-18T10:00:00+00:00", "event": "paid", "link_id": "pl_new", "slug": "new-farm",
                                "stage": "first", "mode": "LIVE", "amount": 400}) + "\n")
rc, o = out(L.deploy, "new-farm", "")
checks["no domain + a LIVE first-half payment → DEPLOYED_ONLY + PUBLIC_URL, stage deployed, nothing pending"] = rc == 0 and "DEPLOYED_ONLY=" in o and "PUBLIC_URL=https://new-farm-site.vercel.app" in o and L.launches()["new-farm"]["stage"] == "deployed" and not [p for p in L.pending() if p["slug"] == "new-farm"]
if _ev_box is None:
    P.EVENTS.unlink(missing_ok=True)
else:
    P.EVENTS.write_text(_ev_box)

# ── the live-check ladder (test-farm, attached) ──────────────────────────────
rc, o = out(L.mark, "test-farm", "emailed")
checks["mark emailed clears pending"] = rc == 0 and not [p for p in L.pending() if p["slug"] == "test-farm"]
rc, o = out(L.check, "test-farm")
checks["dns_not_pointed with the value"] = rc == (False, "dns_not_pointed (@ still points at 98.136.103.23 — waiting on the client's registrar)") and "NOT_LIVE_YET=https://hollisfarm.com" in o and "www=pending" in o
DNS[("hollisfarm.com", "A")] = {"Status": 2}
checks["SERVFAIL → dns_unverified"] = "dns_unverified" in out(L.check, "test-farm")[1]
A("hollisfarm.com", "104.16.1.1"); HTTP["https://hollisfarm.com"] = GOOD
checks["cloudflare proxy → proxied"] = "proxied" in out(L.check, "test-farm")[1]
A("hollisfarm.com", "76.76.21.21")
API.pop(("GET", "/v9/projects/test-farm-site/domains/hollisfarm.com"))
checks["api 404 → not_attached"] = "not_attached" in out(L.check, "test-farm")[1]
api_domain("test-farm-site", "hollisfarm.com", verified=False, txt="vc-domain-verify=hollisfarm.com,zzz")
API[("POST", "/v9/projects/test-farm-site/domains/hollisfarm.com/verify")] = (200, {"verified": False})
checks["unverified → not_verified with the TXT"] = "not_verified (Vercel still needs the TXT record  _vercel = vc-domain-verify=hollisfarm.com,zzz" in out(L.check, "test-farm")[1]
API[("POST", "/v9/projects/test-farm-site/domains/hollisfarm.com/verify")] = (200, {"verified": True})
HTTP["https://hollisfarm.com"] = (0, "", "ssl")
checks["verify succeeds → on to cert_pending"] = "cert_pending" in out(L.check, "test-farm")[1]
api_domain("test-farm-site", "hollisfarm.com")
HTTP["https://hollisfarm.com"] = (0, "", "ConnectionError")
checks["local resolver lag → dns_propagating"] = "dns_propagating" in out(L.check, "test-farm")[1]
HTTP["https://hollisfarm.com"] = (404, "DEPLOYMENT_NOT_FOUND", None)
checks["404 → not_attached"] = "not_attached" in out(L.check, "test-farm")[1]
HTTP["https://hollisfarm.com"] = (200, "<title>Some Parking Page</title>", None)
checks["wrong 200 → not_our_page"] = "not_our_page" in out(L.check, "test-farm")[1]
HTTP["https://hollisfarm.com"] = (200, "<html><title>Test Farm —\n   Organic produce in Nevada City, California</title>", None)
rc, o = out(L.check, "test-farm")
checks["apex live, www not → www_pending (title wrapped over lines still matches)"] = "www_pending (https://hollisfarm.com is live; www still points at hollisfarm.com" in o and L.launches()["test-farm"]["stage"] == "emailed" and L.launches()["test-farm"].get("apex_live_at")
checks["pending: nudge_www once"] = [(p["action"], p["www_value"]) for p in L.pending() if p["slug"] == "test-farm"] == [("nudge_www", "hollisfarm.com")]
out(L.mark, "test-farm", "www_nipbiz")
checks["www_nipbiz → nothing pending"] = not [p for p in L.pending() if p["slug"] == "test-farm"]

CN("www.hollisfarm.com", "cname.vercel-dns.com")
sent_notes.clear()
rc, o = out(L.check_all, notify=True)
checks["check_all: newly live once + notify without addresses"] = "LAUNCHES_NEWLY_LIVE=1" in o and L.launches()["test-farm"]["stage"] == "live" and len([n for n in sent_notes if "LIVE" in n[0]]) == 1 and "@" not in sent_notes[0][1]
rc, o = out(L.check_all, notify=True)
checks["check_all: not re-announced"] = "LAUNCHES_NEWLY_LIVE=0" in o and len(sent_notes) == 1
checks["exactly one live event"] = sum(1 for e in L.events() if e["event"] == "live" and e["slug"] == "test-farm") == 1
checks["pending: announce_live with url"] = [(p["action"], p["url"]) for p in L.pending() if p["slug"] == "test-farm"] == [("announce_live", "https://hollisfarm.com")]
checks["mark emailed after live is refused"] = out(L.mark, "test-farm", "emailed")[0] == 1
rc, o = out(L.check, "test-farm")
checks["check prints LIVE= www=ok"] = rc == (True, "") and "LIVE=https://hollisfarm.com www=ok" in o
out(L.mark, "test-farm", "announced")
checks["announced → delivered, nothing pending"] = not [p for p in L.pending() if p["slug"] == "test-farm"] and L.launches()["test-farm"]["stage"] == "announced"
# the tweak round: a re-deploy after delivery must not re-open the hand-over
VERCEL_OUT["deploy"] = (0, DEPLOY_URL + "\n")
rc, o = out(L.deploy, "test-farm", "hollisfarm.com")
rc2, o2 = out(L.check_all, notify=True)
_md_after = (F / "launch.md").read_text()
checks["a redeploy on a live client never leaves a standing 'send the hand-over' step"] = (
    "Do NOT send `launch-email.txt`" in _md_after and "1. Send `launch-email.txt`" not in _md_after)
checks["re-deploy after announced stays announced (forward-only stages)"] = rc == 0 and L.launches()["test-farm"]["stage"] == "announced" and not [p for p in L.pending() if p["slug"] == "test-farm"] and "LAUNCHES_NEWLY_LIVE=0" in o2 and len(sent_notes) == 1
rc, o = out(L.status, True)
checks["status --brief"] = o.strip() == "4 in flight, 0 live not announced, 1 delivered"
checks["mark unknown slug fails"] = out(L.mark, "ghost-farm", "emailed")[0] == 1
# stale launches: one event, one notify, then silence
L.record("stale-farm", "attached", domain="stalefarm.com", project="stale-farm-site", business="Stale Farm")
old = L.events(); old[-1]["ts"] = "2026-01-01T00:00:00+00:00"
L.LAUNCHES.write_text("".join(json.dumps(e) + "\n" for e in old))
n = len(sent_notes)
rc, o = out(L.check_all, notify=True)
rc2, o2 = out(L.check_all, notify=True)
checks["stale: recorded + notified once, then skipped"] = "stale-farm: stale" in o and "stale-farm" not in o2 and len(sent_notes) == n + 1 and L.launches()["stale-farm"].get("stale_at")
checks["status --brief counts stale separately"] = "stale" in out(L.status, True)[1]

# ── payments watcher (fake Stripe) ───────────────────────────────────────────
P.PAY_LOG.parent.mkdir(parents=True, exist_ok=True)
P.PAY_LOG.write_text(json.dumps({"ts": "2026-05-01T10:00:00+00:00", "client": "Hollis Organic Farm", "slug": "hollis-organic-farm", "stage": "first",
                                 "amount": "400", "description": "Website — first half", "url": "https://buy.stripe.com/x",
                                 "price_id": "price_1", "link_id": "plink_1", "mode": "LIVE"}) + "\n"
                     + json.dumps({"ts": "2026-09-11T10:01:00+00:00", "client": "Blue Oak Cafe", "slug": "blue-oak-cafe", "amount": "800",
                                   "description": "site", "url": "https://buy.stripe.com/y", "price_id": "price_2", "link_id": "plink_2", "mode": "TEST"}) + "\n")
STRIPE = {"plink_1": [], "plink_2": [{"id": "cs_2", "payment_status": "unpaid", "status": "open", "amount_total": 80000, "created": 1789200000}]}
calls = []
def fake_stripe(path, key, params):
    calls.append((path, dict(params)))
    if params.get("payment_link") == "plink_err":
        raise P.StripeAuthError("401")
    if params.get("payment_link") == "plink_404":
        raise P.StripeNotFound(path)
    data = STRIPE.get(params.get("payment_link"), [])
    if params.get("starting_after"):
        return {"data": data[1:], "has_more": False}
    return {"data": data[:1], "has_more": len(data) > 1}
P.stripe_get = fake_stripe
rc, o = out(P.poll, "sk_live_SECRET", False)
checks["unpaid / open sessions → nothing; asks for complete sessions only"] = rc == [] and "PAID" not in o and P.pending() == [] and all(p["status"] == "complete" for _, p in calls)
checks["old links are still polled (no silent age cut-off)"] = any(p.get("payment_link") == "plink_1" for _, p in calls)
STRIPE["plink_1"] = [{"id": "cs_open", "payment_status": "unpaid", "status": "complete", "amount_total": 40000, "created": 1789200000},
                     {"id": "cs_1", "payment_status": "paid", "status": "complete", "amount_total": 40000, "created": 1789200000,
                      "customer_details": {"email": "dana@example.com"}}]
calls.clear()
rc, o = out(P.poll, "sk_live_SECRET", False)
checks["paid on page 2 → one PAID line with stage, no key, no customer email"] = len(rc) == 1 and "PAID client='Hollis Organic Farm' amount=$400.00 stage=first link=plink_1" in o and "sk_live" not in o and "dana@" not in o and any("starting_after" in p for _, p in calls)
checks["paid event stored without customer email"] = "dana@" not in P.EVENTS.read_text() and json.loads(P.EVENTS.read_text().splitlines()[0])["amount"] == 400.0
rc, o = out(P.poll, "sk_live_SECRET", False)
checks["second poll → not re-recorded"] = rc == [] and len([e for e in P.events() if e["event"] == "paid"]) == 1
checks["pending lists the paid link with slug + stage"] = [(p["link_id"], p["slug"], p["stage"]) for p in P.pending()] == [("plink_1", "hollis-organic-farm", "first")]
STRIPE["plink_2"] = [{"id": "cs_2", "payment_status": "paid", "status": "complete", "amount_total": 80000, "created": 1789200000}]
sent_notes.clear()
rc, o = out(P.poll, "sk_test_SECRET", True)
checks["test-mode payment flagged + never counted for the gate"] = "[TEST MODE — not counted for delivery]" in o and len(P.pending()) == 2 and len(P.pending(live_only=True)) == 1 and "[TEST]" in sent_notes[-1][0]
sys.argv = ["check_payments.py", "--pending", "--count"]; rc, o = out(P.main)
checks["--pending --count counts LIVE only"] = o.strip() == "1"
sys.argv = ["check_payments.py", "--count"]; rc, o = out(P.main)
checks["bare --count is the same number"] = o.strip() == "1"
checks["mark handled → nothing live pending"] = out(P.mark, "plink_1", "handled")[0] == 0 and P.pending(live_only=True) == []
checks["mark unknown link fails"] = out(P.mark, "plink_9", "handled")[0] == 1
P.PAY_LOG.write_text(P.PAY_LOG.read_text() + json.dumps({"ts": "2026-09-11T11:00:00+00:00", "client": "X", "slug": "x", "amount": "800", "link_id": "plink_404", "mode": "LIVE"}) + "\n"
                     + json.dumps({"ts": "2026-09-11T11:01:00+00:00", "client": "Y", "slug": "y", "amount": "800", "link_id": "plink_err", "mode": "LIVE"}) + "\n"
                     + json.dumps({"ts": "2026-09-11T11:02:00+00:00", "client": "Z", "slug": "z", "amount": "800", "link_id": "plink_3", "mode": "LIVE"}) + "\n")
calls.clear()
rc, o = out(P.poll, "sk_live_SECRET", False)
checks["unseeable link → PAYMENTS_UNWATCHABLE + continue; 401 → PAYMENTS_ERROR=auth + stop"] = "PAYMENTS_UNWATCHABLE link=plink_404" in o and "PAYMENTS_ERROR=auth" in o and not any(p.get("payment_link") == "plink_3" for _, p in calls)
calls.clear()
rc, o = out(P.poll, "sk_live_SECRET", False)
checks["an unwatchable link is never polled again (no 48x/day retry loop)"] = not any(p.get("payment_link") == "plink_404" for _, p in calls) and "PAYMENTS_UNWATCHABLE" not in o
checks["unwatchable recorded once, shown in --status, never counted as paid"] = (
    len([e for e in P.events() if e.get("event") == "unwatchable"]) == 1
    and "1 unwatchable" in out(P.status)[1]
    and not any(p.get("link_id") == "plink_404" for p in P.pending()))
class _R:
    status_code = 400
    def json(self): return {"error": {"code": "resource_missing", "message": "No such payment link"}}
checks["400 resource_missing reads as unseeable, not a blip"] = P._err_code(_R()) == "resource_missing"
sent_notes.clear()
P.PAY_LOG.write_text(json.dumps({"ts": "2026-09-11T12:00:00+00:00", "client": "Hollis Organic Farm", "slug": "hollis-organic-farm", "stage": "balance", "amount": "400", "link_id": "plink_bal", "mode": "LIVE"}) + "\n")
STRIPE["plink_bal"] = [{"id": "cs_b", "payment_status": "paid", "status": "complete", "amount_total": 40000, "created": 1789200000}]
out(P.poll, "sk_live_SECRET", True)
checks["balance notify says thank-you, not delivery"] = "Balance received" in sent_notes[-1][1] and "delivery mission starts" not in sent_notes[-1][1]
rc, o = out(P.status)
checks["status: live total excludes test"] = "$800 collected (live mode)" in o and "3 paid" in o

# ── an unpaid balance on a delivered client: exactly one nudge, never a loop ──
import datetime as _dt, send_email as S
S.OUT["cold_outreach"] = True   # cold sending is tested here; the live switch (outreach.cold_outreach: false, 2026-12-08) has its own checks in test_rails.sh
def _pay_rows(*rows): P.PAY_LOG.write_text("".join(json.dumps(r) + "\n" for r in rows))
def _iso_ago(days): return (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=days)).isoformat()
def _delivered_to(addr): S.SENT_LOG.write_text(json.dumps({"ts": _iso_ago(4), "sent": True, "mode": "reply",
    "to": addr, "client": "hollis-organic-farm", "mailbox": "hey"}) + "\n")
BAL = {"ts": _iso_ago(5), "client": "Hollis Organic Farm", "slug": "hollis-organic-farm", "stage": "balance",
       "amount": "400", "link_id": "plink_bal2", "mode": "LIVE", "url": "https://buy.stripe.com/b"}
P.EVENTS.write_text(""); R.REPLIES_LOG.write_text(""); _delivered_to("dana@example.com")
HOURS = {"ok": True}
P.in_business_hours = lambda: HOURS["ok"]
HEALTH = {"ok": True}
P.polling_healthy = lambda: HEALTH["ok"]
checks["the client's address is learned from the delivery email"] = P.client_address("hollis-organic-farm") == "dana@example.com"
# a client delivered to BEFORE --client-delivery existed must still be findable,
# or their balance nudge is held forever and the money is never asked for
P.CLIENTS_DIR = CLIENTS
(CLIENTS / "hollis-organic-farm").mkdir(exist_ok=True)
(CLIENTS / "hollis-organic-farm" / "thread.md").write_text(
    "IN: dana@example.com wrote\nwe also looked at rival@othercorp.com\nreply to hey@youragency.com\n")
S.SENT_LOG.write_text(json.dumps({"ts": _iso_ago(9), "sent": True, "mode": "reply", "to": "dana@example.com", "mailbox": "hey"}) + "\n")
checks["untagged older client: address recovered from folder ∩ actually-sent"] = P.client_address("hollis-organic-farm") == "dana@example.com"
S.SENT_LOG.write_text(json.dumps({"ts": _iso_ago(9), "sent": True, "mode": "cold", "to": "rival@othercorp.com", "mailbox": "hey"}) + "\n")
checks["a competitor named in a research note, only ever cold-emailed, is never the client"] = P.client_address("hollis-organic-farm") == ""
S.SENT_LOG.write_text(json.dumps({"ts": _iso_ago(9), "sent": True, "mode": "cold", "to": "rival@othercorp.com", "mailbox": "hey"}) + "\n"
                      + json.dumps({"ts": _iso_ago(8), "sent": True, "mode": "reply", "to": "dana@example.com", "mailbox": "hey"}) + "\n")
checks["the live thread wins over a cold-emailed bystander"] = P.client_address("hollis-organic-farm") == "dana@example.com"
checks["our own mailbox is never mistaken for the client"] = "hey@youragency.com" not in P.client_address("hollis-organic-farm")
(CLIENTS / "hollis-organic-farm" / "thread.md").unlink()
_delivered_to("dana@example.com")

_pay_rows({**BAL, "ts": _iso_ago(1)})
checks["a fresh balance is not nipbiz (inside balance_nudge_days)"] = out(P.owed)[0] == []
checks["--status counts down to the nudge on a fresh balance"] = "until the nudge" in out(P.status)[1]

_pay_rows(BAL)
o_rows = out(P.owed)[0]
checks["an aged unpaid balance surfaces once, with the same link"] = (
    len(o_rows) == 1 and o_rows[0]["action"] == "nudge_balance" and o_rows[0]["link_id"] == "plink_bal2"
    and o_rows[0]["url"] == "https://buy.stripe.com/b" and o_rows[0]["days_unpaid"] >= 5)
sys.argv = ["check_payments.py", "--pending", "--count"]
checks["the gate counts a nudge as work waiting"] = out(P.main)[1].strip() == "1"

# a money ask must never cross an unanswered email from the same client
R.REPLIES_LOG.write_text(json.dumps({"ts": _iso_ago(1), "from": "dana@example.com", "prospect": "dana@example.com",
                                     "subject": "one change", "unquoted": "can you swap the hero photo?"}) + "\n")
rc, o, e = outerr(P.owed)
checks["unanswered client → nudge held, and it says why on stderr"] = rc == [] and "waiting on an answer from us" in e and o == ""
sys.argv = ["check_payments.py", "--pending", "--count"]
_o = out(P.main)[1]
checks["a HELD nudge still leaves stdout a bare integer (the cron gate parses it)"] = _o.strip() == "0" and "holding" not in _o
checks["--status still shows the money owed while the nudge is held"] = "OWED" in out(P.status)[1] and "400" in out(P.status)[1]
R.REPLIES_LOG.write_text("")
checks["answered client → nudge due again"] = len(out(P.owed)[0]) == 1
S.SENT_LOG.write_text("")
rc, o, e = outerr(P.owed)
checks["unknown address → held, never guessed"] = rc == [] and "cannot tell" in e and o == ""
_delivered_to("dana@example.com")

# never chase on stale data: a revoked key looks exactly like "unpaid"
HEALTH["ok"] = False
rc, o, e = outerr(P.owed)
checks["stale Stripe poll → nudge held, a paid client is never chased"] = rc == [] and "cannot be trusted" in e and o == ""
HEALTH["ok"] = None
checks["no poll on record → held, not assumed unpaid"] = outerr(P.owed)[0] == []
HEALTH["ok"] = True

# someone who said stop never gets a money ask, and never spins the mission
R.OPTOUTS = getattr(R, "OPTOUTS", None)
_real_oo = R.opted_out_addresses
R.opted_out_addresses = lambda: {"dana@example.com"}
rc, o, e = outerr(P.owed)
checks["opted-out client → no nudge row, so the cron gate cannot relaunch forever"] = rc == [] and "opted out or is" in e
R.opted_out_addresses = _real_oo
checks["and it comes back once they are not suppressed"] = len(out(P.owed)[0]) == 1

# a money ask must never land in the middle of their night
HOURS["ok"] = False
rc, o, e = outerr(P.owed)
checks["outside business hours → nudge waits, and stdout stays clean"] = rc == [] and "3am" in e and o == ""
HOURS["ok"] = None
checks["unknown hours → never sends a money ask blind"] = outerr(P.owed)[0] == []
HOURS["ok"] = True
checks["back in hours → due again"] = len(out(P.owed)[0]) == 1
checks["mark nipbiz clears it and never returns"] = out(P.mark, "plink_bal2", "nipbiz")[0] == 0 and out(P.owed)[0] == []
# one nudge per CLIENT: a second balance link for the same person is not a second chase
_pay_rows(BAL, {**BAL, "link_id": "plink_bal9"})
checks["a second balance link for the same client is never a second chase"] = out(P.owed)[0] == []
checks["the nipbiz event records who, not just which link"] = any(
    e.get("event") == "nipbiz" and e.get("slug") == "hollis-organic-farm" for e in P.events())
_pay_rows(BAL)
_pay_rows({**BAL, "link_id": "plink_bal3"}, {**BAL, "link_id": "plink_bal4", "mode": "TEST"},
          {**BAL, "link_id": "plink_bal5", "stage": "first"})
P.EVENTS.write_text(json.dumps({"ts": _iso_ago(0), "event": "paid", "link_id": "plink_bal3", "mode": "LIVE"}) + "\n")
checks["paid, TEST and non-balance links are never nipbiz"] = out(P.owed)[0] == []
P.EVENTS.write_text(""); _pay_rows(BAL); R.REPLIES_LOG.write_text(""); S.SENT_LOG.write_text("")
os.environ.pop("STRIPE_SECRET_KEY", None); sys.argv = ["check_payments.py"]; rc, o = out(P.main)
checks["main without key is a quiet no-op"] = rc == 0 and "STRIPE_SECRET_KEY not set" in o

# ── prepare_payment rails (fake Stripe POST) ─────────────────────────────────
checks["tier_ok: full inside one_page"] = PP.tier_ok(800, "full")[0] and PP.tier_ok(1500, "full")[0] and PP.tier_ok(2000, "full")[0]
checks["tier_ok: outside every tier refused"] = not PP.tier_ok(5000, "full")[0] and not PP.tier_ok(1700, "full")[0] and not PP.tier_ok(100, "full")[0]
checks["tier_ok: halves"] = PP.tier_ok(400, "first")[0] and PP.tier_ok(400, "balance")[0] and not PP.tier_ok(300, "first")[0]
def slug_refuses(s):
    try:
        PP.check_slug(s); return False
    except ValueError:
        return True
checks["check_slug"] = PP.check_slug("Test-Farm") == "test-farm" and slug_refuses("Copper Hub") and slug_refuses("no-such-farm")
PP.PAY_LOG.write_text("")
posts = []
def fake_post(path, key, data):
    posts.append((path, dict(data)))
    return {"id": "price_x", "url": "https://buy.stripe.com/test_abc"} if path == "prices" else {"id": "plink_x", "url": "https://buy.stripe.com/test_abc"}
PP._stripe_post = fake_post
os.environ["STRIPE_SECRET_KEY"] = "sk_test_SECRET"
def run_pp(*argv):
    sys.argv = ["prepare_payment.py", *argv]; return out(PP.main)
rc, o = run_pp("--amount", "800", "--client", "Test Farm")
checks["prepare: --slug required"] = rc == 2 and posts == []
rc, o = run_pp("--amount", "5000", "--client", "Test Farm", "--slug", "test-farm")
checks["prepare: off-tier amount refused"] = rc == 2 and "outside every one-time tier" in o and posts == []
rc, o = run_pp("--amount", "400", "--client", "Test Farm", "--slug", "test-farm", "--stage", "first", "--description", "first half")
row = json.loads(PP.PAY_LOG.read_text().splitlines()[-1])
checks["prepare: first half ok, row has slug/stage, card only, metadata"] = rc == 0 and row["slug"] == "test-farm" and row["stage"] == "first" and row["link_id"] == "plink_x" and posts[-1][1]["payment_method_types[0]"] == "card" and posts[-1][1]["metadata[stage]"] == "first" and "sk_test" not in o
rc, o = run_pp("--amount", "800", "--client", "Test Farm", "--slug", "test-farm")
checks["prepare: second full link refused"] = rc == 2 and "--stage" in o
rc, o = run_pp("--amount", "500", "--client", "Test Farm", "--slug", "test-farm", "--stage", "balance")
checks["prepare: balance must equal the first half"] = rc == 2 and "must equal" in o
rc, o = run_pp("--amount", "400", "--client", "Test Farm", "--slug", "test-farm", "--stage", "balance")
checks["prepare: matching balance ok"] = rc == 0 and json.loads(PP.PAY_LOG.read_text().splitlines()[-1])["stage"] == "balance"

# ── monthly care: the only recurring link ────────────────────────────────────
checks["tier_ok: care inside monthly_care, not outside it"] = (
    PP.tier_ok(75, "care")[0] and PP.tier_ok(150, "care")[0]
    and not PP.tier_ok(60, "care")[0] and not PP.tier_ok(200, "care")[0]
    and not PP.tier_ok(800, "care")[0])          # a one-time price is not a monthly price
checks["tier_ok: the monthly tier is not a one-time price"] = not PP.tier_ok(75, "full")[0]
rc, o = run_pp("--amount", "75", "--client", "Test Farm", "--slug", "test-farm", "--stage", "care",
               "--description", "Monthly care")
row = json.loads(PP.PAY_LOG.read_text().splitlines()[-1])
price_post = next(d for pth, d in posts if pth == "prices")
checks["prepare: care link is a RECURRING monthly price"] = (
    rc == 0 and row["stage"] == "care" and row["interval"] == "month"
    and posts[-2][1].get("recurring[interval]") == "month"
    and posts[-1][1]["metadata[stage]"] == "care")
checks["prepare: care output says it recurs and how to cancel"] = (
    "$75/mo" in o and "every month" in o and "--portal" in o)
rc, o = run_pp("--amount", "75", "--client", "Test Farm", "--slug", "test-farm", "--stage", "care")
checks["prepare: a second care link refused (never two subscriptions)"] = rc == 2 and "already has a monthly-care link" in o
rc, o = run_pp("--amount", "75", "--client", "Test Farm", "--slug", "test-farm", "--stage", "first")
checks["prepare: a care link does not block the one-time halves"] = rc == 2 and "outside every one-time tier" in o
# the portal needs a paid subscription on file
rc, o = run_pp("--portal", "--slug", "test-farm")
checks["portal: refused with no paid care subscription"] = rc == 2 and "no paid monthly-care subscription" in o
P.EVENTS.parent.mkdir(parents=True, exist_ok=True)
with P.EVENTS.open("a") as f:
    f.write(json.dumps({"ts": "2026-09-16T10:00:00+00:00", "event": "paid", "link_id": "plink_care",
                        "client": "Test Farm", "slug": "test-farm", "stage": "care", "amount": 75.0,
                        "mode": "LIVE", "customer": "cus_TEST", "subscription": "sub_TEST"}) + "\n")
checks["portal: finds the customer from the paid care event"] = PP.paid_customer("test-farm") == ("cus_TEST", "Test Farm")
PP._stripe_post = lambda path, key, data: ({"url": "https://billing.stripe.com/p/session_x"}
                                           if path == "billing_portal/sessions" else fake_post(path, key, data))
rc, o = out(lambda: PP.portal_link("test-farm", "sk_test_SECRET"))
checks["portal: mints a session url and says it expires"] = rc == 0 and "billing.stripe.com" in o and "expires quickly" in o
PP._stripe_post = fake_post
os.environ.pop("STRIPE_SECRET_KEY")

# check_payments keeps the subscription ids off the completed session
sess = {"id": "cs_1", "payment_status": "paid", "status": "complete", "amount_total": 7500,
        "created": 1789000000, "customer": "cus_9", "subscription": {"id": "sub_9"}}
PP.PAY_LOG.write_text(json.dumps({"ts": "2026-09-16T09:00:00+00:00", "client": "Test Farm", "slug": "test-farm",
                                  "stage": "care", "amount": "75", "link_id": "plink_care2", "mode": "LIVE",
                                  "description": "Monthly care", "interval": "month"}) + "\n")
P.EVENTS.write_text("")
P.paid_sessions = lambda lid, key: [sess]
rc, o = out(lambda: P.poll("sk_live_x", notify=False))
ev = [json.loads(l) for l in P.EVENTS.read_text().splitlines()]
checks["poll: a care sign-up records customer + subscription ids"] = (
    len(ev) == 1 and ev[0]["stage"] == "care" and ev[0]["customer"] == "cus_9" and ev[0]["subscription"] == "sub_9"
    and ev[0]["amount"] == 75.0)

# ── image attachments off a reply ────────────────────────────────────────────
def msg_with(parts, inline=()):
    m = EmailMessage(); m["From"] = "dana@example.com"; m["Subject"] = "Re: hi"; m["Message-ID"] = "<abc@example.com>"
    m.set_content("here is my screenshot")
    for ct, data, name in parts:
        main, sub = ct.split("/"); m.add_attachment(data, maintype=main, subtype=sub, filename=name)
    for ct, data in inline:
        main, sub = ct.split("/"); m.add_attachment(data, maintype=main, subtype=sub, disposition="inline", cid="<logo@x>")
    return m
big = b"\x89PNG" + b"\0" * (40 * 1024); small = b"\x89PNG" + b"\0" * 4000; pdf = b"%PDF" + b"\0" * (40 * 1024)
paths, unread = R.save_attachments(msg_with([("image/png", small, "dns.png"), ("application/pdf", pdf, "x.pdf"), ("image/jpg", big, "p.jpg"),
                                             ("application/octet-stream", big, "IMG_0001.JPEG"), ("image/heic", big, "IMG_0002.HEIC")],
                                            inline=[("image/png", small)]), "dana@example.com|<abc@example.com>")
checks["explicit small png kept, jpg/octet by name kept, pdf + inline logo skipped, heic counted"] = [pathlib.Path(p).suffix for p in paths] == [".png", ".jpg", ".jpg"] and unread == 1 and all(pathlib.Path(p).exists() for p in paths)
checks["saved under the state dir, hashed name"] = all(p.startswith(str(TMP / "state" / "attachments")) and "<" not in p for p in paths) and hashlib.sha1(b"dana@example.com|<abc@example.com>").hexdigest()[:10] in paths[0]
paths2, _ = R.save_attachments(msg_with([("image/png", small, "dns.png")]), "dana@example.com|<second@example.com>")
checks["different message → different file, no overwrite"] = paths2 and paths2[0] != paths[0] and pathlib.Path(paths[0]).exists()
inl, _ = R.save_attachments(msg_with([], inline=[("image/png", big)]), "k3")
checks["big inline image kept"] = len(inl) == 1
fwd = EmailMessage(); fwd["From"] = "dana@example.com"; fwd.set_content("fwd"); inner = msg_with([("image/png", big, "theirs.png")]); fwd.add_attachment(inner)
checks["images inside a forwarded message skipped"] = R.save_attachments(fwd, "k4") == ([], 0)
checks["cap at 6"] = len(R.save_attachments(msg_with([("image/png", big, f"{i}.png") for i in range(9)]), "k5")[0]) == 6
checks["no attachments → ([], 0)"] = R.save_attachments(msg_with([]), "k6") == ([], 0)
# attachments carried into the pending row across a follow-up email
R.REPLIES_LOG.parent.mkdir(parents=True, exist_ok=True)
R.REPLIES_LOG.write_text(json.dumps({"ts": "2026-09-11T10:00:00+00:00", "from": "two@e.com", "prospect": "two@e.com", "subject": "screenshot", "unquoted": "attached", "attachments": [paths[0]]}) + "\n"
                         + json.dumps({"ts": "2026-09-11T10:05:00+00:00", "from": "two@e.com", "prospect": "two@e.com", "subject": "Re: screenshot", "unquoted": "did that come through?", "attachments": [], "unreadable_attachments": 1}) + "\n")
R.SENT_LOG.parent.mkdir(parents=True, exist_ok=True); R.SENT_LOG.write_text("")
pend = R.pending_replies()
checks["pending carries the earlier screenshot + unreadable count"] = len(pend) == 1 and pend[0]["attachments"] == [paths[0]] and pend[0]["unreadable_attachments"] == 1
R.SENT_LOG.write_text(json.dumps({"ts": "2026-09-11T10:06:00+00:00", "sent": True, "mode": "reply", "to": "two@e.com"}) + "\n")
checks["answered → not pending"] = R.pending_replies() == []

# ── --client-delivery: the per-address cap for a PAYING client ───────────────
import send_email as S
P.EVENTS.write_text(json.dumps({"ts": "2026-09-11T16:00:00+00:00", "event": "paid", "link_id": "plink_c", "slug": "test-farm", "mode": "LIVE", "amount": 400}) + "\n"
                    + json.dumps({"ts": "2026-09-11T16:01:00+00:00", "event": "paid", "link_id": "plink_t", "slug": "toy-farm", "mode": "TEST", "amount": 400}) + "\n")
today = S.now_iso()
R.REPLIES_LOG.write_text(json.dumps({"ts": today, "from": "dana@example.com", "prospect": "dana@example.com", "subject": "Re: hi", "unquoted": "Done", "attachments": []}) + "\n")
S.SENT_LOG.write_text("".join(json.dumps({"ts": today, "epoch": 0, "sent": True, "mode": "reply", "to": "dana@example.com", "mailbox": "hey"}) + "\n" for _ in range(3)))
r_plain = S.preflight("dana@example.com", reply=True)
r_client = S.preflight("dana@example.com", reply=True, client="test-farm")
r_ghost = S.preflight("dana@example.com", reply=True, client="ghost-farm")
r_test = S.preflight("dana@example.com", reply=True, client="toy-farm")
r_cold = S.preflight("dana@example.com", reply=False, client="test-farm")
checks["4th reply of the day refused for a prospect"] = any("reply_per_address_daily reached" in x for x in r_plain)
checks["--client-delivery lifts it for a LIVE-paid client"] = not any("reply_per_address_daily" in x for x in r_client)
checks["--client-delivery refused without a LIVE payment (unknown / TEST slug)"] = any("no LIVE payment" in x for x in r_ghost) and any("no LIVE payment" in x for x in r_test)
checks["--client-delivery only with --reply"] = any("only makes sense with --reply" in x for x in r_cold)
S.SENT_LOG.write_text("".join(json.dumps({"ts": today, "epoch": 0, "sent": True, "mode": "reply", "to": "dana@example.com", "mailbox": "hey"}) + "\n" for _ in range(8)))
checks["smtp hop binds IPv4 (blocklisted VPS IPv6 never in a header)"] = S._smtp_source() == ("0.0.0.0", 0)
checks["client cap still exists (8)"] = any("reply_per_address_daily_client reached" in x for x in S.preflight("dana@example.com", reply=True, client="test-farm"))
# pay when live (the owner, 2026-11-18): the hand-over and the you're-live note go BEFORE the payment
_launches_saved = L.LAUNCHES.read_text() if L.LAUNCHES.exists() else ""
_closing = S.CFG.setdefault("closing", {})
_pwl_saved = _closing.get("pay_when_live")
_closing["pay_when_live"] = True
checks["--client-delivery under pay_when_live: refused before the site is deployed, and says so"] = any(
    "no LIVE payment" in x and "no site deployed" in x for x in S.preflight("dana@example.com", reply=True, client="ghost-farm"))
L.record("ghost-farm", "planned", domain="ghostfarm.com")
checks["…still refused for a launch only planned (nothing of ours is on their domain yet)"] = any(
    "no LIVE payment" in x for x in S.preflight("dana@example.com", reply=True, client="ghost-farm"))
L.record("ghost-farm", "deployed", domain="ghostfarm.com")
_r_dep = S.preflight("dana@example.com", reply=True, client="ghost-farm")
checks["…allowed once the site is deployed (unpaid): the delivery cap applies, not the prospect one"] = (
    not any("no LIVE payment" in x for x in _r_dep) and any("reply_per_address_daily_client reached" in x for x in _r_dep))
L.record("ghost-farm", "live", domain="ghostfarm.com")
checks["…and while it is live"] = S.delivery_client("ghost-farm")
_closing["pay_when_live"] = "yes"
checks["…only a plain true turns it on (a typo leaves the old rule: a LIVE payment first)"] = not S.delivery_client("ghost-farm")
_closing["pay_when_live"] = True
L.record("ghost-farm", "released", domain="ghostfarm.com")
checks["…and never after the domain is released for non-payment"] = not S.delivery_client("ghost-farm") and any(
    "no LIVE payment" in x for x in S.preflight("dana@example.com", reply=True, client="ghost-farm"))
checks["…a LIVE-paid client still qualifies whatever the switch says"] = S.delivery_client("test-farm")
if _pwl_saved is None:
    _closing.pop("pay_when_live", None)
else:
    _closing["pay_when_live"] = _pwl_saved
L.LAUNCHES.write_text(_launches_saved)

# ── a paid client who never touched their records gets ONE nudge, not silence ──
import datetime as _dt
_now = _dt.datetime.now(_dt.timezone.utc)
def _launch_rows(slug, days, extra=()):
    ts = (_now - _dt.timedelta(days=days)).isoformat()
    rows = [{"ts": ts, "slug": slug, "event": "attached", "domain": f"{slug}.com"},
            {"ts": ts, "slug": slug, "event": "emailed", "domain": f"{slug}.com"}]
    rows += [{"ts": _now.isoformat(), "slug": slug, "event": e, "domain": f"{slug}.com"} for e in extra]
    with L.LAUNCHES.open("a") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
_launch_rows("waited", 6)                      # past DNS_NUDGE_DAYS, nothing moved
_launch_rows("recent", 1)                      # too fresh to chase
_launch_rows("nudgedalready", 6, ("dns_nipbiz",))
_launch_rows("apexup", 6, ("apex_live",))      # half-done: that is nudge_www, not nudge_dns
pend = {p["slug"]: p for p in L.pending()}
checks["nudge_dns: only the one that waited past the window"] = (
    sorted(p["slug"] for p in L.pending() if p["action"] == "nudge_dns") == ["waited"])
checks["nudge_dns carries the days waited and the records to repeat"] = (
    pend["waited"]["days_waiting"] >= 5 and pend["waited"]["records"]["apex"] == "76.76.21.21"
    and pend["waited"]["records"]["www"] == "cname.vercel-dns.com")
checks["nudge_dns: one ever — a marked nudge is never offered again"] = "nudgedalready" not in pend
checks["nudge_dns: an apex already live is a www nudge, not a DNS nudge"] = pend["apexup"]["action"] == "nudge_www"
out(L.mark, "waited", "dns_nipbiz")
checks["nudge_dns: marking it closes it"] = not [p for p in L.pending() if p["slug"] == "waited"]

# ══ pay when live (the owner, 2026-11-18): the after-live link, the unpaid cap, the one nudge, the one notice,
#    the release — and the one review ask. Fresh state; every guard the balance nudge has applies to each row. ══
L.LAUNCHES.write_text(""); P.EVENTS.write_text(""); P.PAY_LOG.write_text(""); R.REPLIES_LOG.write_text("")
HEALTH["ok"] = True; HOURS["ok"] = True; R.opted_out_addresses = _real_oo
P.CLOSING["pay_when_live"] = True
TODAY = P._pacific_today()
def _day(n): return (TODAY + _dt.timedelta(days=n)).isoformat()
def _sent(*rows): S.SENT_LOG.write_text("".join(json.dumps(r) + "\n" for r in rows))
def _client_mail(slug, addr, days=20): return {"ts": _iso_ago(days), "sent": True, "mode": "reply", "to": addr, "client": slug, "mailbox": "hey"}
def _ev(*rows): P.EVENTS.write_text("".join(json.dumps(r) + "\n" for r in rows))
def _launch_ev(slug, event, days, **kw):
    with L.LAUNCHES.open("a") as f:
        f.write(json.dumps({"ts": _iso_ago(days), "slug": slug, "event": event, **kw}) + "\n")
def _link(slug, lid, days, stage="full", after=True, amount="800"):
    r = {"ts": _iso_ago(days), "client": slug.replace("-", " ").title(), "slug": slug, "stage": stage, "amount": amount,
         "link_id": lid, "mode": "LIVE", "url": f"https://buy.stripe.com/{lid}", "description": "site"}
    if after:
        r["after_live"] = True
    return r
def _actions(): return [r["action"] for r in out(P.owed)[0]]
PWL = CLIENTS / "pwl-farm"; PWL.mkdir(exist_ok=True)
(PWL / "index.html").write_text("<title>Pwl Farm — Grass Valley</title>")
_sent(_client_mail("pwl-farm", "owner@pwlfarm.com"))

# ── their old records: kept from the FIRST plan, never overwritten by ours, never invented ──
A("pwlfarm.com", "98.136.103.23"); CN("www.pwlfarm.com", "pwlfarm.com"); MX("pwlfarm.com", "mx.pwlfarm.com"); NS("pwlfarm.com", "ns1.domaincontrol.com")
out(L.plan, "pwl-farm", "pwlfarm.com")
_first = [e for e in L.events() if e["slug"] == "pwl-farm" and e["event"] == "planned"][0]
checks["plan keeps the domain's own @ and www in the planned event (dns_before)"] = _first.get("dns_before") == {
    "apex": {"type": "A", "values": ["98.136.103.23"]}, "www": {"type": "CNAME", "values": ["pwlfarm.com"]}}
for _e in ("deployed", "attached", "emailed", "live", "announced"):
    L.record("pwl-farm", _e, domain="pwlfarm.com", project="pwl-farm-site", business="Pwl Farm")
A("pwlfarm.com", "76.76.21.21"); CN("www.pwlfarm.com", "cname.vercel-dns.com")
out(L.plan, "pwl-farm", "pwlfarm.com")
checks["a replan after they pointed at us records no 'old' values (ours are not theirs)"] = (
    "dns_before" not in [e for e in L.events() if e["slug"] == "pwl-farm" and e["event"] == "replanned"][-1])
checks["old_records: the first plan's values"] = L.old_records("pwl-farm") == {
    "apex": {"type": "A", "values": ["98.136.103.23"]}, "www": {"type": "CNAME", "values": ["pwlfarm.com"]}, "source": "plan"}
checks["old_records_lines: A @ <old> and CNAME/A www <old>"] = L.old_records_lines(L.old_records("pwl-farm")) == [
    "A @ 98.136.103.23", "CNAME www pwlfarm.com"]
OLDF = CLIENTS / "old-farm"; OLDF.mkdir(exist_ok=True); (OLDF / "index.html").write_text("<title>Old Farm — Auburn</title>")
_launch_ev("old-farm", "planned", 90, domain="oldfarm.com")          # planned before dns_before was kept
(OLDF / "launch.md").write_text("# Launch — Old Farm on oldfarm.com\n\n## What the public internet sees today\n\n"
                                "- `@` → 1.2.3.4, 5.6.7.8\n- `www` → oldfarm.com\n\n## Next\n")
checks["old_records: launches planned before this change fall back to launch.md"] = L.old_records("old-farm") == {
    "apex": {"type": "A", "values": ["1.2.3.4", "5.6.7.8"]}, "www": {"type": "CNAME", "values": ["oldfarm.com"]}, "source": "launch.md"}
(OLDF / "launch.md").write_text("# Launch — Old Farm on oldfarm.com\n\n## What the public internet sees today\n\n"
                                "- `@` → 76.76.21.21 ✅ already Vercel\n- `www` → cname.vercel-dns.com ✅ already Vercel\n\n## Vercel domain attach\n")
checks["old_records: a launch.md rewritten after going live (Hollis's shape) → None, never invented"] = L.old_records("old-farm") is None
(OLDF / "launch.md").write_text("# Launch — Old Farm on otherdomain.com\n\n## What the public internet sees today\n\n- `@` → 1.2.3.4\n")
checks["old_records: a launch.md written for another domain says nothing"] = L.old_records("old-farm") is None
(OLDF / "launch.md").write_text("# Launch — Old Farm on oldfarm.com\n\n## What the public internet sees today\n\n- `@` → nothing\n- `www` → no record\n")
checks["old_records: 'no record before' is said, not dropped"] = L.old_records_lines(L.old_records("old-farm")) == [
    "@: no record before the launch", "www: no record before the launch"]
checks["old_records: nothing on file → None (and no lines)"] = L.old_records("ghost-farm") is None and L.old_records_lines(None) == []

# ── prepare_payment --after-live: only once LIVE, only full / balance, same tier rails ──
os.environ["STRIPE_SECRET_KEY"] = "sk_test_SECRET"; PP._stripe_post = fake_post; posts.clear()
(CLIENTS / "early-farm").mkdir(exist_ok=True); (CLIENTS / "early-farm" / "index.html").write_text("<title>Early Farm — Colfax</title>")
L.record("early-farm", "emailed", domain="earlyfarm.com")
rc, o = run_pp("--amount", "800", "--client", "Early Farm", "--slug", "early-farm", "--stage", "full", "--after-live")
checks["--after-live refused until the site is LIVE on their domain (nothing is due yet)"] = rc == 2 and "LIVE=" in o and posts == []
rc, o = run_pp("--amount", "400", "--client", "Pwl Farm", "--slug", "pwl-farm", "--stage", "first", "--after-live")
checks["--after-live never with --stage first"] = rc == 2 and "--stage first" in o and posts == []
rc, o = run_pp("--amount", "99", "--client", "Pwl Farm", "--slug", "pwl-farm", "--stage", "care", "--after-live")
checks["--after-live never with --stage care"] = rc == 2 and posts == []
rc, o = run_pp("--amount", "5000", "--client", "Pwl Farm", "--slug", "pwl-farm", "--stage", "full", "--after-live")
checks["--after-live keeps the tier rails"] = rc == 2 and "outside every one-time tier" in o and posts == []
rc, o = run_pp("--amount", "800", "--client", "Pwl Farm", "--slug", "pwl-farm", "--stage", "full", "--after-live", "--description", "One-page website")
_row = json.loads(PP.PAY_LOG.read_text().splitlines()[-1])
checks["--after-live on a live site: the full-price link, logged after_live: true"] = (
    rc == 0 and _row["after_live"] is True and _row["stage"] == "full" and _row["amount"] == "800" and "after live" in o)
rc, o = run_pp("--amount", "800", "--client", "Early Farm", "--slug", "early-farm")
checks["an up-front link carries no after_live (chased exactly as before)"] = rc == 0 and "after_live" not in json.loads(PP.PAY_LOG.read_text().splitlines()[-1])
os.environ.pop("STRIPE_SECRET_KEY")

# ── --unpaid-live: every site up with nothing paid, one row per client ──
P.PAY_LOG.write_text(""); _ev()
_launch_ev("ul-dep", "deployed", 5, project="ul-dep-site")                                   # no domain yet: at PUBLIC_URL
_launch_ev("ul-paid", "deployed", 9, domain="ulpaid.com"); _launch_ev("ul-paid", "announced", 2, domain="ulpaid.com")
_launch_ev("ul-plan", "planned", 3, domain="ulplan.com")                                     # never deployed
_launch_ev("ul-aband", "deployed", 30, domain="ulaband.com"); _launch_ev("ul-aband", "abandoned", 1, domain="ulaband.com")
_launch_ev("ul-full", "deployed", 20, domain="ulfull.com"); _launch_ev("ul-full", "announced", 10, domain="ulfull.com")
_pay_rows(_link("pwl-farm", "pl_pwl", 2), _link("ul-full", "pl_full", 9), _link("ul-nolaunch", "pl_nol", 1),
          _link("early-farm", "pl_early", 2, after=False))
_ev({"ts": _iso_ago(8), "event": "paid", "link_id": "pl_first", "slug": "ul-paid", "stage": "first", "mode": "LIVE", "amount": 400},
    {"ts": _iso_ago(1), "event": "paid", "link_id": "pl_full", "slug": "ul-full", "stage": "full", "mode": "LIVE", "amount": 800})
_ul = {r["slug"]: r for r in P.unpaid_live()}
checks["--unpaid-live: deployed-or-later launches with nothing paid + live after-live links, one row per client"] = (
    sorted(_ul) == ["early-farm", "pwl-farm", "ul-dep", "ul-nolaunch"])
checks["--unpaid-live: a paid client is never in it (paid half first, or paid the after-live link)"] = not {"ul-paid", "ul-full"} & set(_ul)
checks["--unpaid-live: planned-only and abandoned launches are not on our hosting's books"] = not {"ul-plan", "ul-aband"} & set(_ul)
_pay_rows(_link("ul-half", "pl_halfbal", 5, stage="balance", amount="400"))
_ev({"ts": _iso_ago(20), "event": "paid", "link_id": "pl_halffirst", "slug": "ul-half", "stage": "first", "mode": "LIVE", "amount": 400})
checks["--unpaid-live: a half-paid client's open balance (two halves under pay when live) is not unpaid work: off the cap"] = (
    "ul-half" not in {r["slug"] for r in P.unpaid_live()})
_pay_rows(_link("pwl-farm", "pl_pwl", 2), _link("ul-full", "pl_full", 9), _link("ul-nolaunch", "pl_nol", 1),
          _link("early-farm", "pl_early", 2, after=False))
_ev({"ts": _iso_ago(8), "event": "paid", "link_id": "pl_first", "slug": "ul-paid", "stage": "first", "mode": "LIVE", "amount": 400},
    {"ts": _iso_ago(1), "event": "paid", "link_id": "pl_full", "slug": "ul-full", "stage": "full", "mode": "LIVE", "amount": 800})
checks["--unpaid-live: days since deploy and since the link"] = (
    _ul["ul-dep"]["days_since_deploy"] >= 4.9 and _ul["ul-dep"]["days_since_link"] is None
    and _ul["pwl-farm"]["link_id"] == "pl_pwl" and 1.9 <= _ul["pwl-farm"]["days_since_link"] <= 2.1
    and _ul["pwl-farm"]["domain"] == "pwlfarm.com" and _ul["early-farm"]["link_id"] == "")    # early-farm: an up-front link is not after-live
sys.argv = ["check_payments.py", "--unpaid-live", "--count"]
rc, so, se = outerr(P.main)
checks["--unpaid-live --count: one bare integer on stdout, nothing else"] = rc == 0 and so == "4\n"
sys.argv = ["check_payments.py", "--unpaid-live"]
rc, so, se = outerr(P.main)
checks["--unpaid-live: a JSON list"] = rc == 0 and [r["slug"] for r in json.loads(so)] == [r["slug"] for r in P.unpaid_live()]
_real_launches = L.launches
def _boom(): raise OSError("disk")
L.launches = _boom
sys.argv = ["check_payments.py", "--unpaid-live", "--count"]
rc, so, se = outerr(P.main)
checks["--unpaid-live --count fails CLOSED: unreadable state reports the cap (so half is paid first), rc 1, stdout still bare"] = (
    rc == 1 and so == "3\n" and "cap" in se)
L.launches = _real_launches

# ── the order: one nudge (day 3+) → the one notice (day 14+, never the nudge's day) → release (notice + 7) ──
_pay_rows(_link("pwl-farm", "pl_pwl", 1)); _ev()
checks["a fresh after-live link: nothing yet"] = _actions() == []
_pay_rows(_link("pwl-farm", "pl_pwl", 4))
_rows = out(P.owed)[0]
checks["day 4: the ONE nudge, as nudge_payment (a balance link keeps nudge_balance)"] = (
    [r["action"] for r in _rows] == ["nudge_payment"] and _rows[0]["link_id"] == "pl_pwl" and _rows[0]["url"].endswith("/pl_pwl"))
sys.argv = ["check_payments.py", "--pending", "--count"]
checks["the gate counts it"] = out(P.main)[1].strip() == "1"
out(P.mark, "pl_pwl", "nipbiz")
checks["nipbiz → nothing more before the notice"] = _actions() == []
_pay_rows(_link("pwl-farm", "pl_pwl", 15))
rc, so, se = outerr(P.owed)
checks["never both on one day: the notice waits a day after the nudge"] = rc == [] and "waits a day" in se and so == ""
_ev({"ts": _iso_ago(11), "event": "nipbiz", "link_id": "pl_pwl", "slug": "pwl-farm"},
    {"ts": _iso_ago(0.05), "event": "nipbiz", "link_id": "pl_pwl", "slug": "pwl-farm"})
rc, so, se = outerr(P.owed)
checks["…the gap runs from the LATEST money mention (marked nipbiz again an hour ago), not the first nudge"] = (
    rc == [] and "waits a day" in se)
_ev({"ts": _iso_ago(11), "event": "nipbiz", "link_id": "pl_pwl", "slug": "pwl-farm"})
_rows = out(P.owed)[0]
checks["day 15, nipbiz on day 4: the ONE unpaid notice — release date = today + unpaid_release_days, their old records"] = (
    [r["action"] for r in _rows] == ["unpaid_notice"] and _rows[0]["release_on"] == _day(7)
    and _rows[0]["old_records_lines"] == ["A @ 98.136.103.23", "CNAME www pwlfarm.com"] and _rows[0]["nipbiz"] is True
    and _rows[0]["domain"] == "pwlfarm.com" and _rows[0]["url"].endswith("/pl_pwl") and "old_records_note" not in _rows[0])
_ev()
_rows = out(P.owed)[0]
checks["never nipbiz by day 15: the notice is the first and only ask (no nudge beside it)"] = (
    [r["action"] for r in _rows] == ["unpaid_notice"] and _rows[0]["nipbiz"] is False)
# every guard the balance nudge has
HEALTH["ok"] = False
rc, so, se = outerr(P.owed)
checks["stale Stripe poll → no notice (a paid client is never told their site comes down)"] = rc == [] and "cannot be trusted" in se and so == ""
HEALTH["ok"] = True
R.opted_out_addresses = lambda: {"owner@pwlfarm.com"}
rc, so, se = outerr(P.owed)
checks["opted out → no notice; it is the owner's (stderr)"] = rc == [] and "his to collect" in se and so == ""
checks["…and --unpaid-live names it for the owner"] = "opted out" in {r["slug"]: r for r in P.unpaid_live()}["pwl-farm"].get("owner", "")
R.opted_out_addresses = _real_oo
R.REPLIES_LOG.write_text(json.dumps({"ts": _iso_ago(0.1), "from": "owner@pwlfarm.com", "prospect": "owner@pwlfarm.com",
                                     "subject": "Re: live", "unquoted": "one question"}) + "\n")
rc, so, se = outerr(P.owed)
checks["waiting on an answer from us → no notice"] = rc == [] and "waiting on an answer from us" in se
R.REPLIES_LOG.write_text("")
HOURS["ok"] = False
checks["outside business hours → no notice"] = outerr(P.owed)[0] == []
HOURS["ok"] = True
_ev({"ts": _iso_ago(30), "event": "paid", "link_id": "pl_first", "slug": "pwl-farm", "stage": "first", "mode": "LIVE", "amount": 400})
checks["a client with ANY payment on file never gets the notice (their one nudge, then the owner)"] = _actions() == ["nudge_payment"]
_ev()
P.CLOSING["pay_when_live"] = False
checks["pay_when_live off → no notice; the link keeps only its one nudge"] = _actions() == ["nudge_payment"]
P.CLOSING["pay_when_live"] = True
(CLIENTS / "down-farm").mkdir(exist_ok=True); (CLIENTS / "down-farm" / "index.html").write_text("<title>Down Farm — Chico</title>")
_launch_ev("down-farm", "emailed", 16, domain="downfarm.com")
_pay_rows(_link("pwl-farm", "pl_pwl", 15), _link("down-farm", "pl_down", 15))
_sent(_client_mail("pwl-farm", "owner@pwlfarm.com"), _client_mail("down-farm", "owner@downfarm.com"))
_ev({"ts": _iso_ago(11), "event": "nipbiz", "link_id": "pl_down", "slug": "down-farm"})
rc, so, se = outerr(P.owed)
checks["a notice is only for a site that is up (a launch not live → held for the owner), one row per client"] = (
    [(r["action"], r["slug"]) for r in rc] == [("unpaid_notice", "pwl-farm")] and "not live on a domain" in se)
_pay_rows(_link("pwl-farm", "pl_pwl", 15), _link("early-farm", "pl_early", 20, after=False))
checks["--mark noticed refuses an up-front link"] = out(P.mark, "pl_early", "noticed")[0] == 1
rc, o = out(P.mark, "pl_pwl", "noticed")
_nev = [e for e in P.events() if e["event"] == "noticed"]
checks["--mark noticed records it with the release date"] = rc == 0 and len(_nev) == 1 and _nev[0]["release_on"] == _day(7) and _nev[0]["slug"] == "pwl-farm"
rc, o = out(P.mark, "pl_pwl", "noticed")
checks["marking it again never moves the date"] = rc == 0 and "stays" in o and len([e for e in P.events() if e["event"] == "noticed"]) == 1
checks["noticed: nothing until the release date (no second notice, no nudge)"] = _actions() == []
def _set_release_on(day, noticed_days=7):
    evs = [json.loads(x) for x in P.EVENTS.read_text().splitlines()]
    for e in evs:
        if e["event"] == "noticed":
            e["release_on"], e["ts"] = day, _iso_ago(noticed_days)
    _ev(*evs)
_set_release_on(_day(1))
checks["the day before the release date: nothing"] = _actions() == []
DELETES = []
def _api_rec(method, path, token, params=None):
    if method == "DELETE":
        DELETES.append(path)
    return API.get((method, path), (404, {}))
L.vercel_api = _api_rec
rc, o = out(L.release, "pwl-farm")
checks["--release refuses before the notice's date, and calls nothing"] = rc == 2 and "release date" in o and DELETES == []
_set_release_on(_day(0))
_rows = out(P.owed)[0]
checks["on the release date: release_due (no email), carrying the commands"] = (
    [r["action"] for r in _rows] == ["release_due"] and _rows[0]["domain"] == "pwlfarm.com" and _rows[0]["release_on"] == _day(0)
    and "launch_site.py --release pwl-farm" in _rows[0]["next"] and "--mark pl_pwl released" in _rows[0]["next"])
HEALTH["ok"] = False
checks["stale poll → no release row, and --release itself refuses"] = _actions() == [] and "cannot be trusted" in out(L.release, "pwl-farm")[1] and DELETES == []
HEALTH["ok"] = True
R.REPLIES_LOG.write_text(json.dumps({"ts": _iso_ago(3), "from": "owner@pwlfarm.com", "prospect": "owner@pwlfarm.com",
                                     "subject": "Re: your site", "unquoted": "paying friday"}) + "\n")
_sent(_client_mail("pwl-farm", "owner@pwlfarm.com"), {"ts": _iso_ago(2), "sent": True, "mode": "reply", "to": "owner@pwlfarm.com", "mailbox": "hey"})
rc, so, se = outerr(P.owed)
checks["they wrote back after the notice (and were answered) → the release is the owner's, not a date's"] = rc == [] and "after the notice" in se
R.REPLIES_LOG.write_text(""); _sent(_client_mail("pwl-farm", "owner@pwlfarm.com"))
R.opted_out_addresses = lambda: {"owner@pwlfarm.com"}
checks["opted out → no release row"] = _actions() == []
R.opted_out_addresses = _real_oo
# a paid client is never released — paid on another link, or the link itself
with P.EVENTS.open("a") as f:
    f.write(json.dumps({"ts": _iso_ago(1), "event": "paid", "link_id": "pl_other", "slug": "pwl-farm", "stage": "care", "mode": "LIVE", "amount": 99}) + "\n")
rc, so, se = outerr(P.owed)
rc2, o2 = out(L.release, "pwl-farm")
checks["a paid client is never released: no release row, --release refused, no Vercel call"] = (
    rc == [] and "never released" in se and rc2 == 2 and "never released" in o2 and DELETES == [])
_set_release_on(_day(0))
_ev(*[e for e in P.events() if e.get("link_id") != "pl_other"])
checks["--mark released refuses until the launch itself says released"] = out(P.mark, "pl_pwl", "released")[0] == 1
# the machine's own trouble past the money checks (no VERCEL_TOKEN in the cron env): a failed try, never a loop
_launch_saved = L.LAUNCHES.read_text()
_tok = os.environ.pop("VERCEL_TOKEN")
DELETES.clear()
rc, o = out(L.release, "pwl-farm")
checks["--release with no VERCEL_TOKEN: refused, no Vercel call, recorded as a failed try — the row waits a day"] = (
    rc == 2 and "VERCEL_TOKEN not set" in o and DELETES == []
    and [e["event"] for e in L.events() if e["slug"] == "pwl-farm"][-1] == "release_failed" and _actions() == [])
os.environ["VERCEL_TOKEN"] = _tok
L.LAUNCHES.write_text(_launch_saved)
# a refused DELETE: recorded, retried the next day, never a 30-minute loop
API[("DELETE", "/v9/projects/pwl-farm-site/domains/www.pwlfarm.com")] = (200, {})
API[("DELETE", "/v9/projects/pwl-farm-site/domains/pwlfarm.com")] = (500, {"error": {"code": "internal", "message": "try later"}})
rc, o = out(L.release, "pwl-farm")
checks["a refused DELETE → RELEASE_FAILED, recorded, stage unchanged"] = (
    rc == 1 and "RELEASE_FAILED=pwlfarm.com" in o and L.launches()["pwl-farm"]["stage"] == "announced"
    and [e["event"] for e in L.events() if e["slug"] == "pwl-farm"][-1] == "release_failed")
checks["…the release row waits a day instead of relaunching the mission every 30 minutes"] = _actions() == []
_evs = L.events()
for e in _evs:
    if e["event"] == "release_failed":
        e["ts"] = _iso_ago(1.1)
L.LAUNCHES.write_text("".join(json.dumps(e) + "\n" for e in _evs))
checks["…a day later it is due again"] = _actions() == ["release_due"]
API[("DELETE", "/v9/projects/pwl-farm-site/domains/pwlfarm.com")] = (200, {})
DELETES.clear()
rc, o = out(L.release, "pwl-farm")
checks["--release: www first, then the bare domain — the domain endpoint only; RELEASED=; stage released"] = (
    rc == 0 and DELETES == ["/v9/projects/pwl-farm-site/domains/www.pwlfarm.com", "/v9/projects/pwl-farm-site/domains/pwlfarm.com"]
    and "RELEASED=pwlfarm.com" in o and L.launches()["pwl-farm"]["stage"] == "released")
checks["--release never touches the project or a deployment"] = all(p.startswith("/v9/projects/pwl-farm-site/domains/") for p in DELETES)
API.pop(("DELETE", "/v9/projects/pwl-farm-site/domains/www.pwlfarm.com")); API.pop(("DELETE", "/v9/projects/pwl-farm-site/domains/pwlfarm.com"))
rc, o = out(L.release, "pwl-farm")
checks["a re-run after a crash is harmless (404 = already off, one released event)"] = (
    rc == 0 and "RELEASED=" in o and len([e for e in L.events() if e["slug"] == "pwl-farm" and e["event"] == "released"]) == 1)
checks["--mark released once the launch says so"] = out(P.mark, "pl_pwl", "released")[0] == 0
checks["released: the deal is over — no row, not in --unpaid-live, no mark, no re-deploy without a payment"] = (
    _actions() == [] and "pwl-farm" not in {r["slug"] for r in P.unpaid_live()}
    and out(L.mark, "pwl-farm", "emailed")[0] == 1 and out(L.deploy, "pwl-farm", "pwlfarm.com")[0] == 2)
checks["status --brief counts it as released unpaid"] = "1 released unpaid" in out(L.status, True)[1]
checks["forward-only: released is terminal, a stray 'live' never revives it"] = (
    L.record("pwl-farm", "live", domain="pwlfarm.com") or L.launches()["pwl-farm"]["stage"] == "released")
# they paid after all, on the released link: recorded, flagged, and the launch may come back
P.paid_sessions = lambda lid, key: ([{"id": "cs_pwl", "payment_status": "paid", "status": "complete", "amount_total": 80000,
                                      "created": 1789000000}] if lid == "pl_pwl" else [])
sent_notes.clear()
rc, o = out(lambda: P.poll("sk_live_x", notify=True))
_pe = [e for e in P.events() if e.get("event") == "paid" and e.get("link_id") == "pl_pwl"]
sys.argv = ["check_payments.py", "--pending"]
_pj = [json.loads(x) for x in out(P.main)[1].splitlines() if x.strip().startswith("{")]
checks["paid on a released link: recorded with after_live + released, the owner told the site is off our hosting"] = (
    len(_pe) == 1 and _pe[0]["after_live"] is True and _pe[0]["released"] is True and "RELEASED" in sent_notes[-1][1]
    and any(r.get("link_id") == "pl_pwl" and r.get("released") is True and r.get("after_live") is True for r in _pj))
checks["with a payment on file the re-launch is allowed past the release refusal, and a deploy reopens the stage"] = (
    "was released" not in out(L.deploy, "pwl-farm", "pwlfarm.com")[1]
    and (L.record("pwl-farm", "deployed", domain="pwlfarm.com") or L.launches()["pwl-farm"]["stage"] == "deployed"))
# a plain after-live payment is a thank-you, not a build
_pay_rows(_link("thanks-farm", "pl_thx", 5)); _ev()
P.paid_sessions = lambda lid, key: ([{"id": "cs_thx", "payment_status": "paid", "status": "complete", "amount_total": 80000,
                                      "created": 1789000000}] if lid == "pl_thx" else [])
sent_notes.clear()
out(lambda: P.poll("sk_live_x", notify=True))
checks["paid on an after-live link: the notify says thank-you, no site work (not 'the delivery mission starts')"] = (
    "already live" in sent_notes[-1][1] and "delivery mission starts" not in sent_notes[-1][1]
    and P.pending()[0].get("after_live") is True)

# ── the review ask: ONCE, 14 days after the you're-live note, to a paying client only ──
L.vercel_api = lambda method, path, token, params=None: API.get((method, path), (404, {}))
L.LAUNCHES.write_text(""); P.PAY_LOG.write_text(""); R.REPLIES_LOG.write_text("")
for _s, _d in (("hollis-organic-farm", 60), ("fresh-farm", 10), ("rel-farm", 40)):
    _launch_ev(_s, "deployed", _d + 5, domain=f"{_s}.com"); _launch_ev(_s, "live", _d, domain=f"{_s}.com")
    _launch_ev(_s, "announced", _d, domain=f"{_s}.com")
_launch_ev("rel-farm", "released", 2, domain="rel-farm.com")
_ev(*[{"ts": _iso_ago(70), "event": "paid", "link_id": f"pl_{_s}", "slug": _s, "stage": "first", "mode": "LIVE", "amount": 400}
      for _s in ("hollis-organic-farm", "fresh-farm", "rel-farm")],
    *[{"ts": _iso_ago(69), "event": "handled", "link_id": f"pl_{_s}"} for _s in ("hollis-organic-farm", "fresh-farm", "rel-farm")])
_sent(_client_mail("hollis-organic-farm", "dana@example.com", 50), _client_mail("fresh-farm", "f@fresh.com", 9))
def _reviews(): return [p for p in outerr(L.pending)[0] if p["action"] == "ask_review"]
_rv = _reviews()
checks["ask_review: Hollis (announced long ago, paid) gets it — once, 14+ days after the you're-live note"] = (
    [p["slug"] for p in _rv] == ["hollis-organic-farm"] and _rv[0]["days_since_live"] >= 59)
checks["ask_review: not before 14 days, never for a released launch"] = not {"fresh-farm", "rel-farm"} & {p["slug"] for p in _rv}
checks["ask_review: the review sentence is left out while agency_site.google_review_url is empty"] = _rv[0]["review_url"] == "" and _rv[0]["review_line"] is False
_aset = L.CFG.setdefault("agency_site", {}); _old_url = _aset.get("google_review_url", "")
_aset["google_review_url"] = "https://g.page/r/example/review"
checks["…and carried once the owner pastes it"] = _reviews()[0]["review_url"] == "https://g.page/r/example/review" and _reviews()[0]["review_line"] is True
_aset["google_review_url"] = _old_url
R.opted_out_addresses = lambda: {"dana@example.com"}
rc, so, se = outerr(L.pending)
checks["ask_review: never to someone opted out or held"] = not [p for p in rc if p["action"] == "ask_review"] and "opted out" in se
R.opted_out_addresses = _real_oo
R.REPLIES_LOG.write_text(json.dumps({"ts": _iso_ago(0.2), "from": "dana@example.com", "prospect": "dana@example.com",
                                     "subject": "Re: site", "unquoted": "can you change the hours?"}) + "\n")
rc, so, se = outerr(L.pending)
checks["ask_review: never while they are waiting on an answer from us"] = not [p for p in rc if p["action"] == "ask_review"] and "waiting on an answer" in se
R.REPLIES_LOG.write_text("")
HOURS["ok"] = False
checks["ask_review: weekday business hours only"] = _reviews() == []
HOURS["ok"] = True
_pay_rows(_link("hollis-organic-farm", "pl_lbal", 4, stage="balance", after=True, amount="400"))
checks["ask_review: not while a payment link is still open"] = _reviews() == []
P.PAY_LOG.write_text("")
_ev()
checks["ask_review: a paying client only (nothing paid → no ask)"] = _reviews() == []
_ev({"ts": _iso_ago(70), "event": "paid", "link_id": "pl_l", "slug": "hollis-organic-farm", "stage": "first", "mode": "LIVE", "amount": 400})
rc, so, se = outerr(L.pending)
checks["ask_review: not while a payment waits for its thank-you (an unhandled paid event)"] = (
    not [p for p in rc if p["action"] == "ask_review"] and "thank-you goes first" in se)
_ev({"ts": _iso_ago(70), "event": "paid", "link_id": "pl_l", "slug": "hollis-organic-farm", "stage": "first", "mode": "LIVE", "amount": 400},
    {"ts": _iso_ago(5), "paid_at": _iso_ago(5), "event": "paid", "link_id": "pl_l2", "slug": "hollis-organic-farm", "stage": "full",
     "mode": "LIVE", "amount": 800, "after_live": True},
    {"ts": _iso_ago(69), "event": "handled", "link_id": "pl_l"}, {"ts": _iso_ago(4.9), "event": "handled", "link_id": "pl_l2"})
rc, so, se = outerr(L.pending)
checks["ask_review: not within 14 days of their last payment (paid on the notice, day 14+: the ask never rides on the thank-you)"] = (
    not [p for p in rc if p["action"] == "ask_review"] and "last payment is under 14 days old" in se)
_ev({"ts": _iso_ago(70), "event": "paid", "link_id": "pl_l", "slug": "hollis-organic-farm", "stage": "first", "mode": "LIVE", "amount": 400},
    {"ts": _iso_ago(69), "event": "handled", "link_id": "pl_l"})
checks["…a payment thanked long ago leaves it free"] = [p["slug"] for p in _reviews()] == ["hollis-organic-farm"]
R.opted_out_addresses = lambda: {"dana@example.com"}
sys.argv = ["launch_site.py", "--pending", "--count"]
rc, so, se = outerr(L.main)
checks["launch --pending --count stays a bare integer while a review ask is held (reason on stderr)"] = rc == 0 and so == "0\n" and "[review]" in se
R.opted_out_addresses = _real_oo
checks["--mark review_asked closes it for good"] = out(L.mark, "hollis-organic-farm", "review_asked")[0] == 0 and _reviews() == []
checks["--mark review_asked only on an announced launch"] = out(L.mark, "fresh-farm", "review_asked")[0] == 0 and out(L.mark, "rel-farm", "review_asked")[0] == 1

ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
print("ALL PASS" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
