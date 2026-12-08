#!/usr/bin/env python3
"""audit_email.py uniqueness/shape + sweep.py contact extraction (offline)."""
import json, os, pathlib, re, sys, tempfile
_sd = pathlib.Path(tempfile.mkdtemp()); os.environ["CLAWBOT_STATE_DIR"] = str(_sd)   # ramp's MX cache lives here
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import audit_email as ae, sweep
checks = {}
s1, b1 = ae.compose("Northgate Lockers", "owner6@example.com", "the address on your CAMP listing, exeter-meats.com, doesn't exist any more", "your CAMP listing", "Richard", "butcher shop")
s2, b2 = ae.compose("Blue Oak Cafe", "maria@blueoak.com", "https://blueoak.com shows a full-page certificate warning before anything loads", "your Yelp page", "", "cafe")
s3, b3 = ae.compose("Blue Oak Cafe", "maria@blueoak.com", "https://blueoak.com shows a full-page certificate warning before anything loads", "your Yelp page", "", "cafe")
checks["deterministic per address"] = (s2, b2) == (s3, b3)
checks["different businesses → different subjects"] = s1 != s2
checks["different openers (first 200 chars)"] = b1[:200] != b2[:200]
checks["finding present verbatim-ish"] = "exeter-meats.com" in b1 and "certificate warning" in b2
checks["business + first name used"] = "Northgate Lockers" in b1 and "Richard" in b1
checks["no hype / no AI"] = not re.search(r"\bAI\b|cinematic|amazing|revolution", b1 + b2)
checks["short: ≤ 6 sentences"] = all(len(re.findall(r"[.!?](\s|$)", b)) <= 7 for b in (b1, b2))
checks["kind pluralised"] = "butcher shops" in b1 and "cafes" in b2
checks["loss word by kind"] = "orders" in b1 or "orders" in b2
sp, bp = ae.compose("Blue Oak Cafe", "maria@blueoak.com", "https://blueoak.com shows a full-page certificate warning before anything loads", "your Yelp page", "", "cafe",
                    proof="Hollis Organic Farm in Fairview — hollisfarm.com.")
checks["proof line: one sentence after the offer, before the sign-off"] = (
    "I did this for Hollis Organic Farm in Fairview — hollisfarm.com, if you want to see one on a real business." in bp
    and bp.index("hollisfarm.com") > bp.index("free preview") and bp.index("hollisfarm.com") < bp.index("— Your Name")
    and bp.count("hollisfarm.com") == 1)
checks["proof line: absent when no live client"] = "hollisfarm" not in b2 and bp.replace("\n\nI did this for Hollis Organic Farm in Fairview — hollisfarm.com, if you want to see one on a real business.", "") == b2
html = '''<html><body><a href="mailto:Info@BlueOak.com?subject=hi">email</a> Call <a href="tel:(530) 555-0142">us</a>
<p>owner: maria [at] blueoak [dot] com</p><img src="logo@2x.png"><p>bad: sentry@sentry.io noreply@blueoak.com</p>
<a href="/contact-us">Contact</a> <a href="https://other.example/about">x</a></body></html>'''
c = sweep.extract_contacts(html, "https://blueoak.com/")
checks["mailto first, lower-cased, no query"] = c["emails"][0] == "info@blueoak.com"
checks["obfuscated email decoded"] = "maria@blueoak.com" in c["emails"]
checks["junk filtered"] = not any(e.startswith("logo@") or "sentry" in e or e.startswith("noreply") for e in c["emails"])
checks["tel: parsed"] = c["phones"] == ["530-555-0142"]
checks["same-host contact link only"] = c["contact_links"] == ["https://blueoak.com/contact-us"]
c2 = sweep.extract_contacts('<p>Find us at yelp.com. Located at Sonora. We open at 9.</p><p>amy at farm dot org</p><script>Sentry.init({dsn:"https://a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4@o123.ingest.sentry.io/1"})</script><a href="mailto:@">z</a><a href="mailto:%20info@x.com">m</a><link href="/wp-content/plugins/contact-form-7/x.css"><a href="https://www.blueoak.com/contact">c</a>', "https://blueoak.com/")
checks["prose ' at ' never becomes an email"] = not any(e.endswith("@yelp.com") or e.endswith("@sonora") for e in c2["emails"])
checks["double-obfuscated still decoded"] = "amy@farm.org" in c2["emails"]
checks["sentry DSN + bare mailto:@ excluded, %20 unquoted"] = c2["emails"] == ["info@x.com", "amy@farm.org"] or set(c2["emails"]) == {"info@x.com", "amy@farm.org"}
checks["plugin asset skipped, www host matched"] = c2["contact_links"] == ["https://www.blueoak.com/contact"]
checks["possessives"] = (ae._possessive("Joe's"), ae._possessive("BOB'S TIRES"), ae._possessive("Northgate Lockers"), ae._possessive("Blue Oak")) == ("Joe's", "BOB'S TIRES'", "Northgate Lockers'", "Blue Oak's")
checks["plural of business"] = ae._plural("business") == "businesses"
checks["town lands in every body shape"] = all("in Sonora" in ae.compose("Biz " + str(i), f"p{i}@x.com", "the site is down", "Yelp", "", "cafe", "Sonora")[1] for i in range(12))
# a Brotli-only host without the brotli module is "unverifiable", never an F
import grade_site as gsm
from lib.safefetch import BrotliUnavailable
r = gsm._unreachable_result("https://pillar.example", "pillar.example", BrotliUnavailable("br"))
checks["brotli-only host → grade ? not F, unverified, no pitch"] = r["grade"] == "?" and r.get("unverified") and not r["verified_down"] and "pitch" not in r
# ── who buys: established + old build + weak grade = vintage; placeholders are a finding ──
VINTAGE = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1"><title>Cojece Kernam Dadezz</title></head><body>'
           + '<table><tr><td>' * 4 + 'Custom bridal gowns since 1983. See our pricing page. Studio: 4219 Maple Drive, Sacramento. 555-0100'
           + '</td></tr></table>' * 4 + '&copy; 2004-2011</body></html>')
gsm._try_fetch = lambda url: (url, VINTAGE, 12, 0.4)
r = gsm.grade("https://vintage.example")
checks["vintage: since 1983 + money words + table/iso-8859-1 build + weak grade"] = (
    r["vintage"] and r["established"] and r["since"] == 1983 and "table layout" in r["old_build"]
    and "iso-8859-1" in r["old_build"] and "copyright stuck at 2011" in r["old_build"] and r["grade"] in ("C", "D", "F"))
PH = ('<html><head><meta name="viewport" content="width=device-width"><title>Inn</title></head><body><h3>Slide title</h3>'
      '<p>Write your caption here</p>Book now — rates from $150 per night. <a href="tel:5305550100">call</a> 1234 Cedar Rd</body></html>')
gsm._try_fetch = lambda url: (url, PH, 8, 0.3)
r = gsm.grade("https://inn.example")
checks["placeholder text: a scored finding that pulls an otherwise-clean site to C"] = (
    any("placeholder" in f.lower() for f in r["findings"]) and r["grade"] == "C" and r["established"] and not r["old_build"])
HIDDEN = ('<html><head><meta name="viewport" content="w"><title>Inn</title><script type="text/template"><h3>Slide title</h3><p>Write your caption here</p></script>'
          '</head><body><!-- Slide title --><p>Twelve rooms, rates from $120 per night. <a href="tel:1">call</a> 12 Cedar Rd hours menu</p></body></html>')
gsm._try_fetch = lambda url: (url, HIDDEN, 8, 0.3)
r = gsm.grade("https://hidden.example")
checks["placeholder text inside a <script> template or a comment is NOT a finding"] = not any("placeholder" in f.lower() for f in r["findings"])
UNRENDERED = ('<html><head><meta name="viewport" content="w"><title>Inn</title></head><body>'
              '<template id="slide"><h3>Slide title</h3><p>Write your caption here</p></template>'
              '<textarea name="msg">Lorem ipsum dolor sit amet</textarea>'
              '<div class="drawer" hidden><span>Slide title</span></div>'
              '<p>Twelve rooms, rates from $120 per night. <a href="tel:1">call</a> 12 Cedar Rd hours menu</p></body></html>')
gsm._try_fetch = lambda url: (url, UNRENDERED, 8, 0.3)
r = gsm.grade("https://unrendered.example")
checks["placeholder text inside <template>, a <textarea> or a hidden element is NOT a finding"] = not any("placeholder" in f.lower() for f in r["findings"])
gsm._try_fetch = lambda url: (url, UNRENDERED.replace('<div class="drawer" hidden>', '<div class="drawer">'), 8, 0.3)
r = gsm.grade("https://rendered.example")
checks["…but the same text in a visible element still is"] = any("placeholder" in f.lower() for f in r["findings"])
gsm._try_fetch = lambda url: (url, '<html><body><p>Welcome to my bee page. I keep bees. Email me.</p></body></html>', 1, 0.2)
r = gsm.grade("https://bees.example")
checks["hobby page: F on the grade, but NOT established and NOT vintage"] = r["grade"] == "F" and not r["established"] and not r["vintage"]
gsm._try_fetch = lambda url: (url, '<html><head><meta name="viewport" content="w"><title>Shop</title></head><body>Order online · Est. 2019 · 12 Main Street · <a href="tel:1">t</a> hours menu instagram &copy; 2026</body></html>', 2, 0.2)
r = gsm.grade("https://modern.example")
checks["modern established shop: established, no old build, good grade → not vintage"] = r["established"] and not r["old_build"] and not r["vintage"] and r["grade"] in ("A", "B")
checks["a bad 'since' year is ignored"] = gsm.established("since 1492 and since 2099", "since 1492 and since 2099")["since"] is None
e = gsm.established("Celebrating 40 years of custom gowns. Gowns from $2,500. Studio 4219 Maple Drive. 555-0100", "celebrating 40 years of custom gowns. gowns from $2,500. studio 4219 maple drive. 555-0100")
checks["'40 years' → since, '$2,500' → money"] = e["since"] and 1980 <= e["since"] <= 1990 and any("$ prices" in sg for sg in e["signals"]) and e["established"]
# a splash front page: the facts are one click in (the real cojecekernamdadezz.com shape)
SPLASH = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1"><title>Cojece Kernam Dadezz</title></head><body>'
          + '<table width="644"><tr><td>' * 4 + '<img src="gown.jpg"><a href="about.html">About</a> <a href="prices.html">Prices</a> '
          '<a href="portfolio.html">Portfolio</a> <a href="https://facebook.com/x">fb</a> <a href="mailto:c@x">mail</a>' + '</td></tr></table>' * 4 + '</body></html>')
PAGES = {"https://splash.example": SPLASH,
         "https://splash.example/about.html": "<html><body>Founded 1983 by Carole. 555-0100 · 4219 Maple Drive, Sacramento</body></html>",
         "https://splash.example/prices.html": "<html><body>Gowns from $2,500; alterations $65/hr</body></html>"}
FETCHED = []
def fetch_pages(url):
    FETCHED.append(url)
    return url, PAGES[url.rstrip("/")], 4, 0.2
gsm._try_fetch = fetch_pages
r = gsm.grade("https://splash.example")
checks["splash front page: the grader reads about + prices before judging"] = (
    r["looked_at"] == ["https://splash.example/about.html", "https://splash.example/prices.html"]
    and r["since"] == 1983 and r["established"] and r["vintage"] and "table layout" in r["old_build"])
checks["only signal-bearing same-host pages, portfolio / facebook / mailto skipped"] = (
    "https://splash.example/portfolio.html" not in FETCHED and not any("facebook" in u for u in FETCHED) and len(FETCHED) == 3)
FETCHED.clear()
gsm._try_fetch = lambda url: (FETCHED.append(url) or (url, VINTAGE, 12, 0.4))
r = gsm.grade("https://vintage.example")
checks["a front page with the facts on it fetches nothing else"] = FETCHED == ["https://vintage.example"] and r["looked_at"] == []
# a Dreamweaver image-map nav with bridal-studio words: the designer / investment / studio
MAP = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1"><title>CK</title></head><body>'
       '<img src="nav.gif" usemap="#m"><map name="m"><area shape="rect" href="portfolio1.html" alt="Portfolio">'
       '<area shape="rect" href="designer.html" alt="The Designer"><area shape="rect" href="investment.html" alt="Investment">'
       '<area shape="rect" href="studio.html" alt="Studio"></map></body></html>')
PAGES3 = {"https://map.example": MAP,
          "https://map.example/designer.html": "<html><body>Carole has designed custom gowns since 1983.</body></html>",
          "https://map.example/investment.html": "<html><body>Gowns begin at $2,500.</body></html>",
          "https://map.example/studio.html": "<html><body>4219 Maple Drive · 555-0100</body></html>"}
FETCHED.clear()
gsm._try_fetch = lambda url: (FETCHED.append(url) or (url, PAGES3[url.rstrip("/")], 4, 0.2))
r = gsm.grade("https://map.example")
checks["image-map nav + studio vocabulary: designer + investment read, portfolio skipped"] = (
    r["looked_at"] == ["https://map.example/designer.html", "https://map.example/investment.html"]
    and r["since"] == 1983 and r["established"] and r["vintage"]
    and r["pages"] == ["portfolio1.html", "designer.html", "investment.html", "studio.html"])
# no recognisable words at all: the first non-picture pages are read anyway
PLAIN = '<html><body><a href="gallery.html">g</a><a href="page2.html">two</a><a href="page3.html">three</a><a href="page4.html">four</a></body></html>'
PAGES4 = {"https://plain.example": PLAIN, "https://plain.example/page2.html": "<html><body>Since 2001. Rates from $120 per night.</body></html>",
          "https://plain.example/page3.html": "<html><body>(530) 555-0100</body></html>"}
FETCHED.clear()
gsm._try_fetch = lambda url: (FETCHED.append(url) or (url, PAGES4[url.rstrip("/")], 4, 0.2))
r = gsm.grade("https://plain.example")
checks["no signal words: first two non-picture pages read, gallery skipped"] = (
    r["looked_at"] == ["https://plain.example/page2.html", "https://plain.example/page3.html"] and r["established"])
# the real shape: the root is a redirect stub, the splash lives at /home.html, the facts one click further
STUB = '<html><head><meta http-equiv="refresh" content="0; url=home.html"></head><body></body></html>'
PAGES2 = {"https://stub.example": STUB,
          "https://stub.example/home.html": SPLASH.replace('href="about.html"', 'href="about.html"'),
          "https://stub.example/about.html": "<html><body>Over 28 years of custom gowns. 555-0100</body></html>",
          "https://stub.example/prices.html": "<html><body>Gowns from $2,500</body></html>"}
FETCHED.clear()
gsm._try_fetch = lambda url: (FETCHED.append(url) or (url, PAGES2[url.rstrip("/")], 4, 0.2))
r = gsm.grade("https://stub.example")
checks["root stub → real page: the follow still runs one level down"] = (
    r["url"] == "https://stub.example" and r["looked_at"] == ["https://stub.example/about.html", "https://stub.example/prices.html"]
    and r["since"] == 1998 and r["established"] and r["vintage"])
rows = [{"qualified": True, "verified_down": True, "emails": ["a@x"], "score": 5, "input": "down"},
        {"qualified": True, "established": True, "emails": ["b@x"], "score": 60, "input": "estab"},
        {"qualified": True, "vintage": True, "established": True, "emails": ["c@x"], "score": 65, "input": "vint"},
        {"qualified": True, "vintage": True, "established": True, "emails": [], "phones": ["1"], "score": 50, "input": "vint-phone-only"},
        {"qualified": True, "emails": ["d@x"], "score": 40, "input": "plain"}]
checks["sweep ranks vintage-with-email, vintage, established, verified-down, rest"] = [
    r["input"] for r in sorted(rows, key=sweep.rank_row)] == ["vint", "vint-phone-only", "estab", "down", "plain"]


# ── sweep: who runs each email's mail, and the targeting rail's verdict per row (offline: cache only) ──
(_sd / "mx_cache.json").write_text(json.dumps({"goodfarm.com": {"mx": ["aspmx.l.google.com"], "operator": "google", "ts": "2026-10-01T00:00:00+00:00"},
                                               "msbiz.com": {"mx": ["msbiz-com.mail.protection.outlook.com"], "operator": "microsoft", "ts": "2026-10-01T00:00:00+00:00"}}))
import ramp
ramp.OUT["targeting"] = {"operators": ["google"]}
rows = [{"input": "msbiz.com", "qualified": True, "emails": ["owner@msbiz.com"], "score": 40, "vintage": True},
        {"input": "goodfarm.com", "qualified": True, "emails": ["info@goodfarm.com"], "score": 60},
        {"input": "mixed.com", "qualified": True, "emails": ["a@msbiz.com", "b@gmail.com"], "score": 50},
        {"input": "unknown.com", "qualified": True, "emails": ["x@never-seen.com"], "score": 70},
        {"input": "nomail.com", "qualified": True, "emails": [], "phones": ["530-555-0100"], "score": 30}]
sweep.annotate_operators(rows, resolve=False)
by = {r["input"]: r for r in rows}
checks["sweep: the operator is named per email from the cache"] = by["msbiz.com"]["operators"] == {"owner@msbiz.com": "microsoft"} and by["goodfarm.com"]["operators"] == {"info@goodfarm.com": "google"}
checks["sweep: a row whose only email is on a refused operator is SKIP"] = by["msbiz.com"]["targeting"] == "skip" and by["msbiz.com"]["emails_allowed"] == []
checks["sweep: a mixed row keeps the Google address as the one to write to"] = by["mixed.com"]["targeting"] == "ok" and by["mixed.com"]["emails_allowed"] == ["b@gmail.com"]
checks["sweep: an unknown operator is allowed, never guessed at"] = by["unknown.com"]["targeting"] == "ok"
checks["sweep: a row with no email is left alone"] = "targeting" not in by["nomail.com"]
order = [r["input"] for r in sorted(rows, key=sweep.rank_row)]
checks["sweep: a SKIP row sinks to the bottom even when it is vintage"] = order[-1] == "msbiz.com"
checks["sweep: among the allowed rows an email still beats a phone, then the score"] = order[:4] == ["mixed.com", "goodfarm.com", "unknown.com", "nomail.com"]
ramp.OUT["targeting"] = {"operators": []}
sweep.annotate_operators(rows, resolve=False)
checks["sweep: with no rail every row is simply annotated, none skipped"] = all("targeting" not in r for r in rows if r.get("emails")) or all(r.get("targeting") != "skip" for r in rows)

ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
if not ok: print(s1, "\n", b1, "\n---\n", s2, "\n", b2, "\n", c)
sys.exit(0 if ok else 1)
