#!/usr/bin/env python3
"""check_demo.py — the live-page check every demo link must pass before it is
emailed (the owner, 2026-10-30: "fully functional and clickable … just like it
would be on their site"). Offline: a fake fetcher stands in for the web."""
import contextlib, io, json, os, pathlib, sys, tempfile, types
from datetime import datetime, timedelta, timezone
sd = pathlib.Path(tempfile.mkdtemp()); os.environ["CLAWBOT_STATE_DIR"] = str(sd)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import lib.safefetch as SF
import check_demo as CD

SERVED: dict = {}


class FakeHTTP(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.response = types.SimpleNamespace(status_code=code)


def fake_get(url, *, max_bytes, wall_seconds=20, allowed_prefixes=None, **kw):
    if url not in SERVED:
        raise SF.UnsafeURL("no such host on public DNS")
    ctype, body = SERVED[url]
    if isinstance(body, int):
        raise FakeHTTP(body)
    if allowed_prefixes and not any(ctype.startswith(p) for p in allowed_prefixes):
        raise SF.UnsafeURL(f"content-type not allowed: {ctype}")
    if len(body) > max_bytes:
        raise SF.UnsafeURL(f"body exceeds {max_bytes} bytes")
    return url, body, ctype


SF.safe_get = fake_get
U = "https://blue-oak.preview.youragency.com"
JPG = b"\xff\xd8\xff\xe0" + bytes(2000)


def page(**kw):
    d = dict(name="Blue Oak Farm", nav='<a href="#story">Story</a><a href="#visit">Visit</a>', tel='<a href="tel:+15305550142">(530) 555-0142</a>',
             mail='<a href="mailto:hello@blueoakfarm.com">hello@blueoakfarm.com</a>', ext='<a href="https://www.facebook.com/blueoakfarm" rel="noopener">Facebook</a>',
             imgs='<img src="img/hero.jpg" alt="x"><img src="img/a.jpg" alt="y">', frame='<iframe src="https://www.google.com/maps?q=2500+Elm+Rd&amp;output=embed"></iframe>',
             addr="2500 Elm Rd, Fairview, CA 95000", hours="Daily 9–5", extra="")
    d.update(kw)
    return (f'<!DOCTYPE html><html><head><title>{d["name"]} · Fairview</title><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Fraunces"></head>'
            f'<body id="top"><nav>{d["nav"]}</nav><h1>{d["name"]}</h1><section id="story"><p>Apples since 1972.</p>{d["imgs"]}</section>'
            f'<section id="visit"><p>{d["addr"]}</p><p>{d["hours"]}</p>{d["tel"]}{d["mail"]}{d["ext"]}<a href="https://www.google.com/maps/dir/?api=1&amp;destination=2500+Elm+Rd">Get directions</a>{d["frame"]}</section>{d["extra"]}</body></html>').encode()


SPEC = sd / "demo.json"
SPEC.write_text(json.dumps({"name": "Blue Oak Farm", "place": "Fairview, California",
                            "sections": [{"type": "visit", "address": "2500 Elm Rd\nFairview, CA 95000", "phone": "(530) 555-0142", "hours": ["Daily 9–5"]}]}))
GOOD = {U: ("text/html; charset=utf-8", page()), f"{U}/img/hero.jpg": ("image/jpeg", JPG), f"{U}/img/a.jpg": ("image/jpeg", JPG),
        "https://www.facebook.com/blueoakfarm": ("text/html", b"<html>fb</html>"),
        "https://www.google.com/maps?q=2500+Elm+Rd&output=embed": ("text/html", b"<html>map</html>"),
        "https://www.google.com/maps/dir/?api=1&destination=2500+Elm+Rd": ("text/html", b"<html>dir</html>"),
        "https://fonts.googleapis.com/css2?family=Fraunces": ("text/css", b"@font-face{}")}
checks = {}


def run(served, spec=str(SPEC)):
    SERVED.clear(); SERVED.update(served)
    return CD.check(U, spec)


v = run(GOOD)
checks["a working demo passes: links counted, photos counted, no problems"] = v["ok"] and v["links"] == 6 and v["images"] == 2 and v["problems"] == [] and v["warnings"] == []
checks["a page too big to download whole still counts as answering"] = run({**GOOD, "https://www.facebook.com/blueoakfarm": ("text/html", b"x" * 400000)})["ok"]
checks["a link to a section that does not exist"] = any("#menu goes nowhere" in p for p in run({**GOOD, U: ("text/html", page(nav='<a href="#menu">Menu</a><a href="#visit">Visit</a>'))})["problems"])
checks["a photo that 404s"] = any("img/a.jpg does not load (HTTP 404)" in p for p in run({**GOOD, f"{U}/img/a.jpg": ("image/jpeg", 404)})["problems"])
checks["a photo URL that serves HTML, not an image"] = any("img/a.jpg does not load" in p for p in run({**GOOD, f"{U}/img/a.jpg": ("text/html", b"<html>oops</html>")})["problems"])
checks["an outside link that 404s, and one on a dead host"] = (
    any("facebook.com/blueoakfarm does not work (HTTP 404)" in p for p in run({**GOOD, "https://www.facebook.com/blueoakfarm": ("text/html", 404)})["problems"])
    and any("does not work (no such host" in p for p in run({k: v for k, v in GOOD.items() if "facebook" not in k})["problems"]))
checks["the map embed must load"] = any("the map / embed" in p for p in run({**GOOD, "https://www.google.com/maps?q=2500+Elm+Rd&output=embed": ("text/html", 500)})["problems"])
checks["the fonts stylesheet must load"] = any("stylesheet" in p for p in run({**GOOD, "https://fonts.googleapis.com/css2?family=Fraunces": ("text/css", 404)})["problems"])
checks["a phone link that is not a full number"] = any("phone link is not a full number" in p for p in run({**GOOD, U: ("text/html", page(tel='<a href="tel:5550142">555-0142</a>'))})["problems"])
checks["an email link with no real address"] = any("email link does not hold a real address" in p for p in run({**GOOD, U: ("text/html", page(mail='<a href="mailto:[[their email]]">Email</a>'))})["problems"])
checks["the business name must be on the page"] = any('"Blue Oak Farm" is not on the page' in p for p in run({**GOOD, U: ("text/html", page(name="Some Other Farm"))})["problems"])
checks["leftover placeholder text"] = any("placeholder text" in p for p in run({**GOOD, U: ("text/html", page(extra="<p>[[their story]]</p>"))})["problems"])
checks["the spec's phone must be a tappable link on the page"] = any("phone from the spec is not a tappable link" in p for p in run({**GOOD, U: ("text/html", page(tel='<a href="tel:+15305550199">(530) 555-0199</a>'))})["problems"])
checks["the spec's address must be on the page"] = any("address from the spec is not on the page" in p for p in run({**GOOD, U: ("text/html", page(addr="Somewhere else"))})["problems"])
checks["a blank section — no words, no photo — is a problem (the owner: no blank spots)"] = any(
    "section #gallery is a blank spot" in p for p in run({**GOOD, U: ("text/html", page(extra='<section id="gallery"><h2>Gallery</h2></section>'))})["problems"])
checks["…while a section with a photo and no words is fine, as is one with words and no photo"] = run({**GOOD, U: ("text/html", page(extra='<section id="shot"><img src="img/a.jpg" alt="x"></section>'))})["ok"]
checks["no phone and no email on the page is a problem"] = any("no way to reach them" in p for p in run({**GOOD, U: ("text/html", page(tel="", mail=""))})["problems"])
nospec = sd / "demo-noaddr.json"
nospec.write_text(json.dumps({"name": "Blue Oak Farm", "sections": [{"type": "visit", "phone": "(530) 555-0142"}]}))
w = run(GOOD, str(nospec))
checks["no address / no hours in the spec: warnings, still passes"] = w["ok"] and any("no address in the spec" in x for x in w["warnings"]) and any("no hours in the spec" in x for x in w["warnings"])
checks["a demo that does not answer at all"] = run({})["problems"] == ["the page did not answer with HTML (no such host on public DNS)"]
checks["a spec path that cannot be read is a problem, not a crash"] = any("cannot read the spec" in p for p in run(GOOD, str(sd / "missing.json"))["problems"])

# the record and what send_email asks of it
SERVED.clear(); SERVED.update(GOOD)
rec = CD.record(CD.check(U, str(SPEC)), str(SPEC))
checks["the record carries the host, ok, counts and the spec — and no address"] = (
    rec["host"] == "blue-oak.preview.youragency.com" and rec["ok"] and rec["links"] == 6 and "@" not in json.dumps(rec))
checks["latest_pass finds it by host, whatever path or case the link carries"] = (
    CD.latest_pass("https://Blue-Oak.preview.youragency.com/", 24) is not None and CD.latest_pass(U + "/#visit", 24) is not None
    and CD.latest_pass("https://other.preview.youragency.com", 24) is None)
bad = CD.check(U, str(SPEC)); bad["ok"] = False; bad["problems"] = ["the link https://x.com/?e=joe@x.com does not work (HTTP 404)"]
rec2 = CD.record(bad, str(SPEC))
checks["a failed check is recorded with its problems, addresses masked"] = not rec2["ok"] and rec2["problems"] == ["the link https://x.com/?e=[address] does not work (HTTP 404)"]
checks["…and a newer FAILED check overrides the earlier pass: the page broke since, so the send is refused"] = CD.latest_pass(U, 24) is None
rec3 = CD.record(CD.check(U, str(SPEC)), str(SPEC))
checks["…until a fresh pass is recorded"] = rec3["ok"] and CD.latest_pass(U, 24) is not None
old = {"ts": (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat(), "url": "https://old.preview.youragency.com", "host": "old.preview.youragency.com", "ok": True, "problems": [], "links": 1, "images": 1}
(sd / "demo_checks.jsonl").open("a").write(json.dumps(old) + "\n")
checks["a pass older than the window does not count"] = CD.latest_pass("https://old.preview.youragency.com", 24) is None and CD.latest_pass("https://old.preview.youragency.com", 48) is not None

# the CLI
def cli(*args):
    o = io.StringIO(); old_argv = sys.argv; sys.argv = ["check_demo.py", *args]
    try:
        with contextlib.redirect_stdout(o):
            rc = CD.main()
    finally:
        sys.argv = old_argv
    return rc, o.getvalue()
SERVED.clear(); SERVED.update(GOOD)
rc, out = cli(U, str(SPEC))
checks["CLI: DEMO_OK line with counts, exit 0"] = rc == 0 and out.strip().endswith("every link, photo, phone and map works; recorded for send_email.py") and "DEMO_OK=" + U in out
SERVED[f"{U}/img/a.jpg"] = ("image/jpeg", 404)
rc, out = cli(U, str(SPEC))
checks["CLI: BROKEN lines then DEMO_BROKEN=n, exit 2"] = rc == 2 and "BROKEN: the photo img/a.jpg does not load (HTTP 404)" in out and "DEMO_BROKEN=1 problem(s)" in out
rc, out = cli("blue-oak.preview.youragency.com")
checks["CLI: a URL without https:// is refused plainly"] = rc == 1 and "https://" in out
ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
sys.exit(0 if ok else 1)
