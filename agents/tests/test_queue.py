#!/usr/bin/env python3
"""send_queue.py — the night → day hand-off. Every refusal the morning's send
would raise is raised at queue time, a sent entry leaves the queue by itself,
and nothing here touches the network (the MX cache stands in for DNS)."""
import contextlib, io, json, os, pathlib, sys, tempfile
from datetime import datetime, timedelta, timezone
sd = pathlib.Path(tempfile.mkdtemp()); os.environ["CLAWBOT_STATE_DIR"] = str(sd)
cd = pathlib.Path(tempfile.mkdtemp()); os.environ["CLAWBOT_CLIENTS_DIR"] = str(cd)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import ramp
import send_queue as Q
from lib import experiment as LX
LX.EXP["enabled"] = False          # the queue rails first; the link test's arms have their own block below
ramp.OUT.setdefault("prospecting", {})["queue_target"] = 60   # the target these checks were written for (live: 30 while two mailboxes rest)
_LIVE_NO_SITE_SHARE = ramp.OUT["prospecting"].get("no_site_max_share")
ramp.OUT["prospecting"]["no_site_max_share"] = 1.0   # the queue rails first (most fixtures have no demo.json); the share has its own block below

NOW = datetime.now(timezone.utc)
def ago(**kw):
    return (NOW - timedelta(**kw)).isoformat()
ramp.resolve_operators = lambda domains, limit=60: ramp.read_json(ramp.MX_CACHE, {}) or {}   # no DNS in a test
(sd / "mx_cache.json").write_text(json.dumps({
    "blueoakfarm.com": {"operator": "google"}, "msbiz.com": {"operator": "microsoft"}, "ownbox.com": {"operator": "their own server"}}))
(sd / "demo_checks.jsonl").write_text(json.dumps({"ts": ago(hours=1), "url": "https://blue-oak.preview.youragency.com", "host": "blue-oak.preview.youragency.com", "ok": True, "problems": [], "links": 8, "images": 5}) + "\n"
                                      + json.dumps({"ts": ago(hours=1), "url": "https://ms-biz.preview.youragency.com", "host": "ms-biz.preview.youragency.com", "ok": True, "problems": [], "links": 8, "images": 5}) + "\n"
                                      + json.dumps({"ts": ago(hours=1), "url": "https://second-farm.preview.youragency.com", "host": "second-farm.preview.youragency.com", "ok": True, "problems": [], "links": 8, "images": 5}) + "\n"
                                      + json.dumps({"ts": ago(hours=1), "url": "https://own-box.preview.youragency.com", "host": "own-box.preview.youragency.com", "ok": True, "problems": [], "links": 8, "images": 5}) + "\n")
(sd / "outreach_sent.jsonl").write_text(json.dumps({"ts": ago(days=3), "to": "old@blueoakfarm.com", "subject": "The sunflowers page on blueoakfarm.com opens a 404",
                                                    "mode": "cold", "body_hash": "deadbeefdeadbeef", "sent": True, "mailbox": "hey"}) + "\n")


def folder(slug, body, built=True, name="email-1.txt", photo=True):
    d = cd / slug; d.mkdir(exist_ok=True)
    if built:
        (d / "index.html").write_text('<html><img src="img/a.jpg" alt="their barn"></html>' if photo else "<html>demo</html>")
    (d / name).write_text(body)
    return str(d / name)


BODY = ("Hi Pat — I'm a web designer in the Sierra foothills. The Sunflowers link on blueoakfarm.com opens a page not found, right in the middle of the season.\n\n"
        "So I built you a version from your own photos and your own words: {url}. Open it on your phone — every button on it works. It's yours either way.\n\n"
        "I did the site for Hollis Organic Farm recently — hollisfarm.com.\n\nIf you'd want it living on blueoakfarm.com, reply and I'll tell you what that takes.\n\n— Your Name")
U = "https://blue-oak.preview.youragency.com"
checks = {}
bf = folder("blue-oak", BODY.format(url=U))

ok, probs, e = Q.add("blue-oak", "owner@blueoakfarm.com", U, "The Sunflowers tile on blueoakfarm.com opens a page not found", bf)
if not ok:
    print("first add refused:", probs)
checks["a built, checked, drafted demo to a confirmed Google inbox is queued"] = ok and e["operator"] == "google" and (cd / "blue-oak" / "ready.json").is_file()
checks["--count 1, --json carries to / subject / body_file / url"] = len(Q.ready()) == 1 and Q.ready()[0]["to"] == "owner@blueoakfarm.com" and Q.ready()[0]["body_file"] == bf

def refused(slug, to, url, subject, body_file, needle):
    ok, probs, _ = Q.add(slug, to, url, subject, body_file)
    return (not ok) and any(needle in p for p in probs)

bf2 = folder("second-farm", BODY.format(url="https://second-farm.preview.youragency.com").replace("Sunflowers link", "Events page"))
checks["no DEMO_OK on record → refused"] = refused("second-farm", "pat@blueoakfarm.com", "https://no-check.preview.youragency.com", "The events page on secondfarm.com",
                                                     folder("second-farm", BODY.format(url="https://no-check.preview.youragency.com"), name="email-nocheck.txt"), "no passing check_demo.py run")
checks["a Microsoft-run address → refused by targeting"] = refused("ms-biz", "owner@msbiz.com", "https://ms-biz.preview.youragency.com", "The hours on msbiz.com", folder("ms-biz", BODY.format(url="https://ms-biz.preview.youragency.com")), "targeting:")
checks["an address DNS has not named → refused (the night looks it up; unresolved stays unresolved here)"] = refused("own-box", "owner@never-cached.com", "https://own-box.preview.youragency.com", "The map on nevercached.com", folder("own-box", BODY.format(url="https://own-box.preview.youragency.com")), "targeting:")
checks["the demo link must be in the body"] = refused("second-farm", "pat@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The events page on secondfarm.com", folder("second-farm", "Hi Pat, " + "word " * 30, name="email-nolink.txt"), "demo link is not in the body")
checks["a link that is not one of our demos"] = refused("second-farm", "pat@blueoakfarm.com", "https://blueoakfarm.com/menu", "x", bf2, "not one of our demo links")
checks["an address already written to (the ledger) → refused"] = refused("second-farm", "old@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The events page on secondfarm.com", bf2, "already received a cold email")
checks["a subject sent in the last 14 days → refused"] = refused("second-farm", "pat@blueoakfarm.com", "https://second-farm.preview.youragency.com", "the sunflowers page on blueoakfarm.com opens a 404", bf2, "subject was already used")
checks["an opener already queued (blue-oak's) → refused"] = refused("second-farm", "pat@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The events page on secondfarm.com", folder("second-farm", BODY.format(url="https://second-farm.preview.youragency.com"), name="email-dup.txt"), "opener is already queued for blue-oak")
checks["the same address queued under another slug → refused"] = refused("second-farm", "owner@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The events page on secondfarm.com", bf2, "already queued under blue-oak")
checks["a no-photo page whose email says 'from your own photos' → refused (the page has none)"] = refused("no-photo", "pat@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The events page on secondfarm.com", folder("no-photo", BODY.format(url="https://second-farm.preview.youragency.com"), photo=False), "built from their photos")
checks["a no-photo page whose email does not ask for pictures → refused"] = refused("no-photo", "pat@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The events page on secondfarm.com", folder("no-photo", BODY.format(url="https://second-farm.preview.youragency.com").replace("your own photos and your own words", "your own words"), photo=False, name="email-noask.txt"), "the email does not ask for any")
checks["…and the agent's usual line 'from your own words and photos' is a claim too → refused"] = refused("no-photo", "pat@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The events page on secondfarm.com", folder("no-photo", BODY.format(url="https://second-farm.preview.youragency.com").replace("from your own photos and your own words", "from your own words and photos").replace("every button on it works.", "every button on it works. If you send me three or four photos I'll drop them in."), photo=False, name="email-claim2.txt"), "built from their photos")
_asks = ["send me 3 or 4 photographs and I'll add them", "if you have a few photos of the stand, reply with them and I'll drop them in",
         "attach a couple of photos and I'll put them in", "if you can get me three or four pictures I'll drop them in",
         "It's built from your words for now — if you send me three or four photos of the shop, I'll drop them in and it'll look twice as good."]
_not_asks = ["I pulled the text from the photos you shared on Facebook.", "I can send you pictures of other sites I've done.",
             "So I built you a version from your own photos and your own words."]
checks["PHOTO_ASK_RE: five real asks match, three non-asks do not"] = all(Q.PHOTO_ASK_RE.search(s) for s in _asks) and not any(Q.PHOTO_ASK_RE.search(s) for s in _not_asks)
_claims = ["from your own words and photos", "from your own listing and your own photos", "built it with your photos",
           "from your own photos and your own words", "built it from the photos on your Facebook page"]
_not_claims = ["It's built from your words for now — if you send me three or four photos of the stand, I'll drop them in.",
               "send me three or four photos of your place", "from your words — pictures to follow"]
checks["PHOTO_CLAIM_RE: five claims match, the ask line and two others do not"] = all(Q.PHOTO_CLAIM_RE.search(s) for s in _claims) and not any(Q.PHOTO_CLAIM_RE.search(s) for s in _not_claims)
NOPHOTO_BODY = ("Hi Pat — Blue Oak Farm is on the county growers' list with no website behind it, so a search for the stand finds nothing.\n\n"
                "So I built you a first page from your own words: {url}. Open it on your phone — every button on it works. It's built from your words for now — "
                "if you send me three or four photos of the stand, I'll drop them in and it'll look twice as good.\n\n"
                "I did the site for Hollis Organic Farm recently — hollisfarm.com.\n\nIf you'd want it living on your own address, reply and I'll tell you what that takes.\n\n— Your Name")
_np_url = "https://own-box.preview.youragency.com"
_ok_np, _p_np, _ = Q.add("no-photo", "np@blueoakfarm.com", _np_url, "A first page for No Photo Farm", folder("no-photo", NOPHOTO_BODY.format(url=_np_url), photo=False, name="email-ask.txt"))
if not _ok_np:
    print("no-photo add refused:", _p_np)
checks["…and a no-photo page queues once the email asks for three or four photos (the owner, 2026-11-08)"] = _ok_np and any(x["slug"] == "no-photo" for x in Q.ready())
Q.drop("no-photo")
# the §0b word cap (120 before the sign-off), enforced at queue time and on what is already queued
LONG_BODY = BODY.replace("It's yours either way.", "It's yours either way, " + "and so on " * 20 + "truly.")
checks["a body over 120 words before the sign-off → refused, naming the count"] = refused("long-farm", "lf@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The hours on longfarm.com", folder("long-farm", LONG_BODY.format(url="https://second-farm.preview.youragency.com")), "words before the sign-off — §0b caps")
checks["words_before_signoff counts only the text before '— Your Name'"] = Q.words_before_signoff("one two three\n\n— Your Name\nfour five") == 3 and Q.words_before_signoff("one two") == 2
# directory photos the email calls "your own": a page whose every photo is from a tourism board's listing about them
def dir_folder(slug, body, page="https://www.travelks.com/listing/blue-oak-farm/12345/", website=None, name="email-1.txt"):
    bf_ = folder(slug, body, name=name)
    d = cd / slug
    (d / "img").mkdir(exist_ok=True)
    (d / "img" / "SOURCES.json").write_text(json.dumps({"a.jpg": {"url": page.rstrip("/") + "/a.jpg", "page": page, "sha256": "x"}}))
    (d / "demo.json").write_text(json.dumps({"name": "Blue Oak Farm", **({"website": website} if website else {})}))
    return bf_
DIR_BODY = BODY.replace("from your own photos and your own words", "from your own words and photos")
checks["every photo from a directory listing + 'your own words and photos' → refused: say it is their listing's photos"] = refused(
    "dir-farm", "df@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The hours on dirfarm.com",
    dir_folder("dir-farm", DIR_BODY.format(url="https://second-farm.preview.youragency.com").replace("Sunflowers link", "hours box")), "directory listing about them (travelks.com)")
checks["…the same photos described as 'the photos on your Travel Kansas listing' pass"] = Q.directory_photo_problem("dir-farm", "So I built you a page from the photos on your Travel Kansas listing and your own words.") == ""
checks["…and a page with one photo from their own site is never held for it"] = Q.directory_photo_problem("dir-farm", DIR_BODY) != "" and (
    dir_folder("own-farm", DIR_BODY.format(url="https://second-farm.preview.youragency.com"), page="https://blueoakfarm.com/gallery", website="https://blueoakfarm.com")
    and Q.directory_photo_problem("own-farm", DIR_BODY) == "")
# "your logo in 3D": true only of a page whose mark was made from their own vector file (review, 2026-11-17)
def mark_folder(slug, kind, body=None):
    d = cd / slug; d.mkdir(exist_ok=True)
    stage = f'<div class="mark3d" data-mark3d="3d/logo3d.js" data-kind="{kind}" data-material="gold"></div>' if kind else ""
    (d / "index.html").write_text(f'<html><img src="img/a.jpg" alt="their barn">{stage}</html>')
    if body:
        (d / "email-1.txt").write_text(body)
    return str(d / "email-1.txt")
_claims3d = ["Your logo is at the top in 3D — drag it.", "It opens with your logo in 3-D.", "the 3D version of your logo sits at the top",
             "I turned your logo three-dimensional", "Your logo, in three dimensions, opens the page."]
_U3 = "https://second-farm.preview.youragency.com"
_B3 = BODY.format(url=_U3).replace("every button on it works.", "every button on it works. Your logo is at the top in 3D.").replace("Sunflowers link", "seal box")
_bf3 = mark_folder("seal-farm", "seal", _B3); mark_folder("bare-farm", "", _B3); mark_folder("logo-farm", "logo", _B3)
checks["'your logo in 3D' on a page whose mark is the seal is a problem, in five phrasings"] = all("seal with their initials" in Q.mark_claim_problem("seal-farm", s) for s in _claims3d)
checks["…and on a page with no mark at all"] = all("no 3D mark" in Q.mark_claim_problem("bare-farm", s) for s in _claims3d)
checks["…while a page made from their own vector logo may say it"] = all(Q.mark_claim_problem("logo-farm", s) == "" for s in _claims3d)
checks["…and words about a logo with no 3D word near them, or about the 3D seal with no logo near it, are nobody's problem"] = all(Q.mark_claim_problem("seal-farm", s) == "" for s in (
    "So I built you a version from your own words and your logo.", "The seal at the top turns in 3D when you drag it.",
    "Your logo is small on a phone.\n\nThe page I built opens with a seal in 3D.", "A gold seal with your initials turns at the top.",
    "Your initials are on a gold seal that turns in 3D.", "The page opens with a monogram, BOF, that turns when you drag it.",
    "Your brand new page opens with a seal in 3D.", "I rotated the hero photo so the barn is level."))
# The rule, after three rounds of cleverer ones: never a word for THEIR mark and a word for the 3D mark in one
# paragraph — whatever it is wrapped in, whoever the motion word is said of.
_held3d = ["It opens with your emblem in 3D.", "Your brand mark spins in 3D at the top.", "Your crest turns in 3D when you drag it.",
           "Your wordmark is at the top in 3D.", "Your insignia, in 3D, opens the page.", "Your logo, spinning, opens the page.",
           "I put your logo up top, rotating as you scroll.", "I extruded your logo so it turns when you drag it.",
           "Your logo sits at the top. It is in 3D, drag it.", "Your logo is at the top. Drag it and it turns.",
           "Your logos are at the top in 3D.", "your logo in 3‑D at the top", "your logo, rendered 3-dimensional, opens the page",
           "Your logo\nin 3D at the top.", "Your logo is in 3D (drag it!) at the top.", "a 3D version of your company logo",
           "Your logo spins in 3D at the top, let me know what you think.", "Your logo is in 3D at the top, what do you think?",
           "Your logo is in 3D at the top, I'll send the link again tomorrow.", "When you open it, your logo spins in 3D at the top.",
           "No joke, your logo is in 3D at the top.", "I couldn't resist making your logo 3D.", "Never seen your logo look better: it spins in 3D.",
           "Your logo spins in 3D like a medallion at the top.", "Your logo is a gold 3D medallion at the top.",
           "Hi Maria, the page opens with your bakery logo in 3D.", "Your rooster logo spins at the top.", "Your family crest is in 3D at the top.",
           "The Blue Oak Farm logo, in 3D, opens the page.", "Rosewood Plumbing's logo spins at the top in gold.", "The logo spins in 3D at the top.",
           "Your logo is up top. I made it 3D.", "Your logo is at the top. Give it a drag. It turns.", "Your logo is in three-D at the top.",
           "Ur logo is at the top in 3D.", "Your logomark is at the top in 3D.", "Your logo is front and centre.\n\nGo ahead and give it a spin.",
           # the seal that "has their logo", the question that takes it as given, the negation that reassures:
           "The 3D seal at the top has your logo on it.", "The spinning medallion up top features your logo.",
           "Your logo is now a gold seal that turns when you drag it.", "I put your logo on a 3D gold stamp at the top.",
           "Do you like how your logo turns at the top?", "Did you see your logo spinning at the top?",
           "Would you like your 3D logo in silver instead of gold?", "When you have a minute, check out your logo spinning in 3D at the top.",
           "Happy to make your 3D logo silver instead.", "I didn't change your logo, it just spins in 3D now.",
           "I didn't redraw your logo, I just made it turn in 3D.", "I turned your logo into a gold medallion at the top.",
           "Your logo revolves at the top.", "Your logo flips around when someone taps it.", "Your logo hovers over the hero photo.",
           # and an offer of it: no build can deliver that while their own logo in 3D is switched off
           "Want your logo in 3D up there?", "If you send me your logo as an SVG I can put it in 3D at the top.",
           "Your logo would look great in 3D, want me to try it?"]
checks["their logo and the 3D mark in one paragraph is held, whatever it is wrapped in: other words for the mark, a friendly close, a question, a describing word, the business's name, a second sentence, the seal that 'has your logo', an offer"] = (
    all("seal with their initials" in Q.mark_claim_problem("seal-farm", s) for s in _held3d)
    and all("no 3D mark" in Q.mark_claim_problem("bare-farm", s) for s in _held3d)
    and all(Q.mark_claim_problem("logo-farm", s) == "" for s in _held3d))
_fine3d = ["It's a seal with your initials, not your logo.", "The 3D seal is ours, not your logo.", "Not your logo, a 3D seal with your initials.",
           "I didn't use your logo; the 3D seal at the top carries your initials.", "I don't have your logo yet, so the top is a seal with your initials.",
           "Your logo isn't on it yet, it's a seal with your initials that turns in 3D.", "Your logo is not on the page; the 3D piece at the top is a seal I made.",
           "Without your logo, I used a 3D seal with your initials.", "No logo yet: the 3D seal is a placeholder with your initials.",
           "The seal turns in 3D instead of your logo.", "Your logo isn't 3D; it's the seal that turns.",
           "I left your logo out.\n\nIt's a seal with your initials, our design.",
           "The seal at the top is a design element with your initials, not your logo.\n\nSend me your logo and I'll put it in the header.",
           "Your current home page has a spinning logo intro that people have to sit through.",
           "The logo on your Facebook page is sharper than the one on your site.", "Your old site has a rotating banner and your logo gets lost in it.",
           "Your logo is blurry on your current site, and that turns customers away.", "Our logo is the little bolt, in 3D on our own site.",
           "So I built you a first page from your own words and your logo: https://corah-cmirr-farms.preview.youragency.com\n\nEvery button on it works.",
           "Your logo is in the footer.\n\nThe gallery turns as you swipe."]
_moving_seal = [s for s in _fine3d if "seal" in s and ("3D" in s or "turns" in s)]      # true of a seal page only
checks["…what a writer may still say: that it is NOT their logo (in the plain forms), and something about their CURRENT site in a sentence that says so"] = (
    all(Q.mark_claim_problem("seal-farm", s) == "" for s in _fine3d)
    and all(Q.mark_claim_problem("bare-farm", s) == "" for s in _fine3d if s not in _moving_seal) and len(_moving_seal) == 9)
checks["…a page with NO mark: a sentence about a seal that turns is held too, and the hold never suggests saying there is one"] = (
    all("no 3D mark" in Q.mark_claim_problem("bare-farm", s) and "take it out" in Q.mark_claim_problem("bare-farm", s) for s in _moving_seal)
    and "no 3D mark" in Q.mark_claim_problem("bare-farm", "A gold seal with your initials turns at the top.")
    and "a gold seal with your initials turns" not in Q.mark_claim_problem("bare-farm", "Your logo is at the top in 3D.")
    and Q.mark_claim_problem("seal-farm", "A gold seal with your initials turns at the top.") == ""
    and Q.mark_claim_problem("bare-farm", "We seal driveways and decks in Fairview.") == "")
# the fourth check (2026-11-17): natural sales sentences that went through the exemptions, split paragraphs, "that's your logo"
_held4 = ["I took the logo from your current site and made it spin in 3D at the top of the new page.",        # "current site" excused the lot
          "I rebuilt your old logo in 3D; it spins at the top of the new page.", "Your logo on Facebook looked great, so I made it spin in 3D on the new page.",
          "I used your existing logo and it now turns in 3D up top.", "The logo on your current site has a 3D bevel now.",
          "No more flat logo — yours now spins in 3D.", "Not a flat logo anymore! Yours turns in 3D.",          # a "no" near the logo
          "Instead of a flat logo, your page opens with it spinning in 3D.", "Your logo is not in 2D anymore — it's 3D.",
          "Without a doubt your logo is the star, spinning in 3D.", "Your logo isn't there just to sit still: it turns in 3D.",
          "Your logo is not used as a flat picture; it turns in 3D.", "I didn't use your logo as-is: I rebuilt it in 3D.",
          "My new logo for you spins in 3D at the top.",
          "Your logo is at the top of the page.\n\nAnd it spins in 3D.", "Your logo leads the page.\n\nOh, and it spins.",   # split in two
          "I put your logo up top.\n\nWatch it spin in 3D.", "## Your logo\n\nNow spinning in 3D", "<p>Your logo is up top.</p>\n<p>It spins in 3D.</p>",
          "What's on the page:\n- your logo\n- in 3D\n- every button works", "Your logo is up top.\n\nSpinning, in 3D.",
          "Your brand spins in 3D at the top of the page.", "Your badge spins in 3D at the top.", "I took the mark from your storefront and made it spin in 3D.",
          "Ha, that's your mark! I put it in 3D so it stands out.", "Your logo moves when you move your phone.", "I gave your logo a third dimension.",
          "Your logo got an upgrade: it's alive now.", "Su logo gira en 3D.", "Su marca gira en 3D.", "Your Logo\u2122 spins in 3D.", "Your logo\u2019s spinning in 3D up top."]
_called4 = ["That gold thing at the top? That's your logo.", "Good eye! It's your logo, I just gave it some depth.",      # no 3D word at all
            "That's your logo up there.\n\nYou can spin it with your finger.", "Your logo is at the top of the page.", "I put the logo up top in three dee.",
            "The page opens with your logo."]
checks["the exemptions excuse only what they are for: a claim wrapped in 'your current site', in a 'no / not / instead of', or split over two paragraphs is held"] = (
    all("seal with their initials" in Q.mark_claim_problem("seal-farm", s) and "no 3D mark" in Q.mark_claim_problem("bare-farm", s) for s in _held4))
checks["…and on a page with our seal 'that's your logo' / 'your logo is at the top' is held with no 3D word at all, with the sentence to use instead"] = (
    all("seal with their initials" in Q.mark_claim_problem("seal-farm", s) for s in _called4)
    and all('"the seal at the top is a design element with your initials, not your logo"' in Q.mark_claim_problem("seal-farm", s) for s in _called4 + _held4[:3])
    and all(Q.mark_claim_problem("logo-farm", s) == "" for s in _called4 + _held4)
    and Q.mark_claim_problem("seal-farm", "It's not your logo. That's a design of mine.") == ""
    and Q.mark_claim_problem("seal-farm", "The first picture is your logo from the sign; I can swap it for a photo.") != "")
checks["…the hold quotes the sentence and says how to rewrite it"] = (
    '("Your logo is at the top in 3D.")' in Q.mark_claim_problem("seal-farm", "Hi Dana,\n\nI built you a page. Your logo is at the top in 3D. Every button works.")
    and "It is in 3D" in Q.mark_claim_problem("seal-farm", "Your logo sits at the top. It is in 3D, drag it.")
    and "a gold seal with your initials turns at the top" in Q.mark_claim_problem("seal-farm", "Your logo is at the top in 3D.")
    and "The gallery turns" in Q.mark_claim_problem("seal-farm", "Your logo is in the footer. The gallery turns as you swipe."))
(cd / "two-farm").mkdir(exist_ok=True)
(cd / "two-farm" / "index.html").write_text('<html><!-- <div class="mark3d" data-mark3d="3d/logo3d.js" data-kind="logo"></div> -->'
                                            '<script>var s = \'<div data-mark3d="x" data-kind="logo">\'</script>'
                                            '<div class="mark3d" data-mark3d="3d/logo3d.js" data-kind="seal"></div></html>')
(cd / "both-farm").mkdir(exist_ok=True)
(cd / "both-farm" / "index.html").write_text('<html><div class="mark3d" data-mark3d="3d/logo3d.js" data-kind="logo"></div>'
                                             '<div class="mark3d" data-mark3d="3d/logo3d.js" data-kind="seal"></div></html>')
checks["the page's mark is read from the page itself: logo markup in a comment or a script, or beside a seal, does not make it a logo page"] = (
    Q.page_mark_kind("two-farm") == "seal" and Q.page_mark_kind("both-farm") == "seal" and Q.page_mark_kind("logo-farm") == "logo"
    and Q.page_mark_kind("bare-farm") == "" and Q.page_mark_kind("no-such-farm") == ""
    and "seal with their initials" in Q.mark_claim_problem("two-farm", "Your logo is at the top in 3D."))
# the subject is part of the email, and the business's own name is not a claim (found before the fourth check, 2026-11-17)
import send_email as _SE0
def _se_claim(to, body, slug=None, subject=None):
    return _SE0.mark_claim(to, body, slug, subject=subject)
mark_folder("crest-farm", "seal"); (cd / "crest-farm" / "demo.json").write_text(json.dumps({"name": "Corah Cmirr Farms"}))
mark_folder("logo-shop", "seal"); (cd / "logo-shop" / "demo.json").write_text(json.dumps({"name": "The Logo Shop"}))
mark_folder("spin-yarn", "seal"); (cd / "spin-yarn" / "demo.json").write_text(json.dumps({"name": "Spinning Wheel Yarn"}))
checks["a subject that says their logo is in 3D is held like the same words in the body — at the day's check, when queued, when the subject is changed"] = (
    "seal with their initials" in Q.hold_reason({"slug": "seal-farm", "to": "sf@blueoakfarm.com", "url": _U3, "subject": "Your logo, spinning in 3D",
                                                 "body_file": mark_folder("subj-farm", "seal", "Hi Dana,\n\nI built you a first page. Every button works.")})
    and "3D" not in Q.hold_reason({"slug": "seal-farm", "to": "sf@blueoakfarm.com", "url": _U3, "subject": "A first page for Blue Oak Farm",
                                   "body_file": str(cd / "subj-farm" / "email-1.txt")})
    and "seal with their initials" in Q.mark_claim_problem("seal-farm", Q.with_subject("About your logo", "It spins in 3D at the top of the page I built you."))
    and Q.mark_claim_problem("seal-farm", Q.with_subject("About your logo", "Hi Dana,\n\nI built you a first page.\n\nA gold seal with your initials turns at the top.")) == ""
    and Q.with_subject("", "body") == "body" and Q.with_subject(None, "body") == "body")
checks["…and a first email sent straight through send_email.py has its subject read too; a reply's subject is the thread's, not a claim of ours"] = (
    "seal with their initials" in _se_claim("sf9@blueoakfarm.com", "Hi Dana,\n\nI built you a first page.", "seal-farm", subject="Your logo in 3D")
    and _se_claim("sf9@blueoakfarm.com", "Hi Dana,\n\nI built you a first page.", "seal-farm", subject="A first page for Blue Oak Farm") == ""
    and _se_claim("sf9@blueoakfarm.com", "Hi Dana,\n\nI built you a first page.", "seal-farm") == "")
import send_email as _SE8
_b8 = "Just checking in on the page I built you."
checks["a reply's or a nudge's subject passed by hand is read like a first email's (it went out unread); the thread's own subject is left alone"] = (
    "seal with their initials" in _SE8.mark_claim_for("sf8@blueoakfarm.com", "Your logo, in 3D", _b8, "seal-farm", False)
    and "seal with their initials" in _SE8.mark_claim_for("sf8@blueoakfarm.com", "Re: yes, that's your logo in 3D", _b8, "seal-farm", False)
    and _SE8.mark_claim_for("sf8@blueoakfarm.com", None, _b8, "seal-farm", False) == ""
    and _SE8.mark_claim_for("sf8@blueoakfarm.com", "Re: the page you built", _b8, "seal-farm", False) == ""
    and "seal with their initials" in _SE8.mark_claim_for("sf8@blueoakfarm.com", "Re: the page", "Glad you like it. That's your logo up top.", "seal-farm", False)
    and "seal with their initials" in _SE8.mark_claim_for("sf8@blueoakfarm.com", "Your logo, in 3D", _b8, "seal-farm", True)
    and _SE8.mark_claim_for("sf8@blueoakfarm.com", "A first page for Blue Oak Farm", _b8, "seal-farm", True) == "")
checks["a business's own name is not a mark word: Corah Cmirr Farms, Spinning Wheel Yarn, Dgakikklp Farm beside the seal sentence are fine"] = (
    Q.mark_claim_problem("crest-farm", "I built Corah Cmirr Farms a first page. A gold seal with your initials turns at the top.") == ""
    and Q.mark_claim_problem("crest-farm", Q.with_subject("A first page for Corah Cmirr Farms", "It opens with a gold seal that turns as you drag it.")) == ""
    and Q.mark_claim_problem("crest-farm", "Corah Cmirr's page opens with a gold seal with your initials.") == ""
    and Q.mark_claim_problem("spin-yarn", "Spinning Wheel Yarn's logo was hard to find, so the page opens with your name in type.") == ""
    and Q.mark_claim_problem("seal-farm", "I built Dgakikklp Farm a page next door; your logo is not on yours.") == ""
    and Q.logo_3d_claim("A first page for Dgakikklp Farm. Your logo is in the footer.") == ""
    and Q.logo_3d_claim("Your logo is at the top. Drag it.") != "" and Q.logo_3d_claim("Your logo is draggable.") != "")
checks["…while a claim is still a claim with the name in it, and words that only look like the name stay in"] = (
    "seal with their initials" in Q.mark_claim_problem("crest-farm", "The Corah Cmirr Farms logo spins in 3D at the top.")
    and "seal with their initials" in Q.mark_claim_problem("crest-farm", "Your crest spins in 3D at the top of the Corah Cmirr Farms page.")
    and "seal with their initials" in Q.mark_claim_problem("logo-shop", "The logo spins in 3D at the top.")
    and "seal with their initials" in Q.mark_claim_problem("logo-shop", "The Logo spins in 3D at the top.")
    and "seal with their initials" in Q.mark_claim_problem("logo-shop", "The Logo Shop logo spins in 3D at the top.")
    and Q.without_name("the logo spins", "The Logo Shop") == "the logo spins"
    and Q.without_name("Crest spins", "Crest") == "Crest spins"
    and "Crest" not in Q.without_name("I built Corah Cmirr Farms a page", "Corah Cmirr Farms")
    and Q.without_name("anything", "") == "anything" and Q.without_name("anything", None) == "anything")
# P37: a reply or a nudge is where the 3D mark gets talked about, and it had no rail at all
import send_email as _SE3
checks["a reply or a nudge that says their logo is in 3D is checked against the page in their folder (--slug, the queue, the ledger)"] = (
    "seal with their initials" in _SE3.mark_claim("sf@blueoakfarm.com", "Glad you like it. Your logo spins in 3D at the top.", "seal-farm")
    and _SE3.mark_claim("lf2@blueoakfarm.com", "Your logo spins in 3D at the top.", "logo-farm") == ""
    and _SE3.mark_claim("sf@blueoakfarm.com", "Glad you like it. The seal at the top turns in 3D.", "seal-farm") == ""
    and "no client folder is on record" in _SE3.mark_claim("nobody@nowhere-farm.com", "Your logo is at the top in 3D.")
    and _SE3.mark_claim("nobody@nowhere-farm.com", "Thanks, talk Thursday.") == "")
_keep_entry = Q.entry_for
Q.entry_for = lambda a: {"slug": "seal-farm"} if a == "sf@blueoakfarm.com" else None
checks["…what the queue or the ledger knows wins over --slug: another client's logo page, a path or a folder that is not there never clears the claim"] = (
    "is not the folder on record" in _SE3.mark_claim("sf@blueoakfarm.com", "Your logo spins in 3D at the top.", "logo-farm")
    and "seal with their initials" in _SE3.mark_claim("sf@blueoakfarm.com", "Your logo spins in 3D at the top.")
    and "is not a client folder name" in _SE3.mark_claim("nobody@nowhere-farm.com", "Your logo spins in 3D at the top.", "../logo-farm")
    and "is not a client folder name" in _SE3.mark_claim("nobody@nowhere-farm.com", "Your logo spins in 3D at the top.", str(cd / "logo-farm"))
    and "no client folder is on record" in _SE3.mark_claim("nobody@nowhere-farm.com", "Your logo spins in 3D at the top.", "no-such-farm"))
def _boom_entry(a):
    raise RuntimeError("queue unreadable")
Q.entry_for = _boom_entry
checks["…and a claim that cannot be checked (the lookup itself fails) is refused, not waved through"] = (
    "could not be checked (RuntimeError)" in _SE3.mark_claim("sf@blueoakfarm.com", "Your logo spins in 3D at the top.", "seal-farm")
    and _SE3.mark_claim("sf@blueoakfarm.com", "Thanks, talk Thursday.", "seal-farm") == "")
Q.entry_for = _keep_entry
checks["…--add refuses the seal page's email for it, quoting the sentence to rewrite"] = refused("seal-farm", "sf@blueoakfarm.com", _U3, "The seal box on sealfarm.com", _bf3, "puts their logo together with the 3D mark")
checks["…and an entry already queued is HELD for it (a later rebuild that drops the logo is caught at every ready())"] = (
    "seal with their initials" in Q.hold_reason({"slug": "seal-farm", "to": "sf@blueoakfarm.com", "url": _U3, "body_file": _bf3})
    and "no 3D mark" in Q.hold_reason({"slug": "bare-farm", "to": "bf@blueoakfarm.com", "url": _U3, "body_file": str(cd / "bare-farm" / "email-1.txt")})
    and "3D" not in Q.hold_reason({"slug": "logo-farm", "to": "lf2@blueoakfarm.com", "url": _U3, "body_file": str(cd / "logo-farm" / "email-1.txt")}))
import lib.photo_sources as _PS
checks["provenance: own site (and its archive snapshot), own page on a shared host, anyone else's page"] = (
    _PS.provenance("https://blueoakfarm.com/gallery", "https://blueoakfarm.com") == "own-site"
    and _PS.provenance("https://web.archive.org/web/20250101000000/https://www.blueoakfarm.com/", "https://blueoakfarm.com") == "own-site"
    and _PS.provenance("https://www.facebook.com/BlueOakFarm/photos") == "own-social"
    and _PS.provenance("https://www.travelks.com/listing/blue-oak-farm/1/", "https://blueoakfarm.com") == "third-party"
    and _PS.provenance("") == "")
checks["no index.html → refused"] = refused("unbuilt", "pat@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The events page on secondfarm.com", folder("unbuilt", BODY.format(url="https://second-farm.preview.youragency.com"), built=False), "is not built")
checks["a missing body file → refused"] = refused("second-farm", "pat@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The events page on secondfarm.com", str(cd / "second-farm" / "nope.txt"), "does not exist")
ok2, _, _ = Q.add("second-farm", "pat@blueoakfarm.com", "https://second-farm.preview.youragency.com", "The events page on secondfarm.com", bf2)
checks["a second distinct prospect queues (count 2, oldest first)"] = ok2 and [x["slug"] for x in Q.ready()] == ["blue-oak", "second-farm"]

# the morning sent blue-oak: it leaves the queue by itself
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": NOW.isoformat(), "to": "owner@blueoakfarm.com", "subject": "The Sunflowers tile on blueoakfarm.com opens a page not found", "mode": "cold", "sent": True, "mailbox": "hey", "demo": True}) + "\n")
checks["a sent entry leaves the queue by itself; ready.json stays as the record"] = [x["slug"] for x in Q.ready()] == ["second-farm"] and (cd / "blue-oak" / "ready.json").is_file()

def cli(*args):
    o = io.StringIO(); old = sys.argv; sys.argv = ["send_queue.py", *args]
    try:
        with contextlib.redirect_stdout(o):
            rc = Q.main()
    finally:
        sys.argv = old
    return rc, o.getvalue()
rc, out = cli()
checks["the list names the business and the demo, never the address"] = rc == 0 and out.startswith("QUEUE 1 ready of 60 wanted — 59 more to find") and "Second Farm" in out and "@" not in out
rc, out = cli("--addresses")
checks["--addresses shows it (run logs only)"] = "pat@blueoakfarm.com" in out
rc, out = cli("--count")
checks["--count prints the number"] = out.strip() == "1"
rc, out = cli("--add", "--slug", "second-farm", "--to", "owner@msbiz.com", "--url", "https://second-farm.preview.youragency.com", "--subject", "x", "--body-file", bf2)
checks["CLI --add refusal: REFUSED lines + QUEUE_REFUSED=n, exit 2"] = rc == 2 and "QUEUE_REFUSED=" in out
# an entry whose page has no photo is held until its email is written for that: no claim of their photos, an ask for some
(cd / "second-farm" / "index.html").write_text("<html>text only</html>")
rc, out = cli()
checks["a queued no-photo page whose email claims their photos is HELD, named in the list with the reason"] = Q.ready() == [] and len(Q.held()) == 1 and "HELD 1 — each a one-line edit" in out and "Second Farm" in out and "built from their photos" in out
pathlib.Path(bf2).write_text(pathlib.Path(bf2).read_text().replace("your own photos and your own words", "your own words"))
checks["…without the claim but with no ask it stays held"] = Q.ready() == [] and "does not ask for any" in cli()[1]
# an already-queued email that runs over the word cap is held too, with the count
(cd / "second-farm" / "index.html").write_text('<html><img src="img/a.jpg" alt="x"></html>')
_b2 = pathlib.Path(bf2).read_text()
pathlib.Path(bf2).write_text(_b2.replace("It's yours either way.", "It's yours either way, " + "and so on " * 20 + "truly."))
rc, out = cli()
checks["a queued email over the §0b word cap is HELD with the count — a trim, not a rebuild"] = Q.ready() == [] and len(Q.held()) == 1 and "words before the sign-off — §0b caps the cold email at 120" in out
pathlib.Path(bf2).write_text(_b2)
(cd / "second-farm" / "index.html").write_text("<html>text only</html>")
pathlib.Path(bf2).write_text(pathlib.Path(bf2).read_text() + "\n\nIf you send me three or four photos of the farm I'll drop them in.")
checks["…adding the one sentence releases it"] = len(Q.ready()) == 1 and Q.held() == [] and "(1 of these have no photo of theirs; each email asks for pictures — sent at most one in three)" in cli()[1]
# --recheck: a queued demo whose DEMO_OK has aged past the threshold is checked again in one command; a failing one leaves the queue
import check_demo as CD
_host = CD.host_of("https://second-farm.preview.youragency.com")
_lines = [json.loads(l) for l in (sd / "demo_checks.jsonl").read_text().splitlines() if l.strip()]
for _r in _lines:
    if _r["host"] == _host:
        _r["ts"] = ago(hours=30)
(sd / "demo_checks.jsonl").write_text("".join(json.dumps(r) + "\n" for r in _lines))
_OK = {"v": True}; _calls = []
def _fake_check(url, spec=None):
    _calls.append(url)
    return {"url": url, "host": CD.host_of(url), "ok": _OK["v"], "problems": [] if _OK["v"] else ["dead #menu anchor", "photo 2 fails"], "warnings": [], "links": 5, "images": 1}
CD.check = _fake_check
rows = Q.recheck(12)
checks["--recheck re-runs check_demo on the stale entry only, records the pass, re-stamps ready.json"] = (
    [r["result"] for r in rows] == ["ok"] and _calls == ["https://second-farm.preview.youragency.com"]
    and CD.latest_pass("https://second-farm.preview.youragency.com", 1) is not None
    and Q._ts(json.loads((cd / "second-farm" / "ready.json").read_text())["demo_checked_at"]) > NOW - timedelta(minutes=5))
checks["…a fresh entry is left alone"] = [r["result"] for r in Q.recheck(12)] == ["fresh"] and len(_calls) == 1
_OK["v"] = False
rc, out = cli("--recheck", "--older-than", "0")
checks["a recheck that fails takes the demo out of the queue: exit 2, BROKEN in the list with the first problem, not ready, not held"] = (
    rc == 2 and "broken=1" in out and Q.ready() == [] and Q.held() == [] and len(Q.broken()) == 1
    and "BROKEN 1" in cli()[1] and "dead #menu anchor (+1 more)" in cli()[1] and cli("--count")[1].strip() == "0")
_OK["v"] = True
rc, out = cli("--recheck", "--older-than", "0")
checks["…and a passing recheck puts it back"] = rc == 0 and "ok=1" in out and len(Q.ready()) == 1 and Q.broken() == []
# the queue's order: oldest first, but a no-photo page at most one in three while photo pages remain
(sd / "demo_checks.jsonl").open("a").write(json.dumps({"ts": ago(minutes=30), "url": "https://third-farm.preview.youragency.com", "host": "third-farm.preview.youragency.com", "ok": True, "problems": [], "links": 8, "images": 5}) + "\n")
ok3, p3, _ = Q.add("third-farm", "lee@blueoakfarm.com", "https://third-farm.preview.youragency.com", "The map pin on thirdfarm.com", folder("third-farm", BODY.format(url="https://third-farm.preview.youragency.com").replace("Sunflowers link", "map pin")))
if not ok3:
    print("third-farm refused:", p3)
checks["a younger photo page is sent before an older no-photo page (no-photo at most one in three)"] = ok3 and [x["slug"] for x in Q.ready()] == ["third-farm", "second-farm"]
# the queue target: --add refuses past it unless --force
import ramp as R
_pro = R.OUT.setdefault("prospecting", {}); _old_t = _pro.get("queue_target"); _pro["queue_target"] = 2
checks["--add refuses when the queue is full (target reached) — the night stops building"] = refused("fourth-farm", "kim@blueoakfarm.com", "https://third-farm.preview.youragency.com", "The hours on fourthfarm.com", folder("fourth-farm", BODY.format(url="https://third-farm.preview.youragency.com").replace("Sunflowers link", "hours box")), "the queue is full")
# (a business with a website: at a target of 2 the no-site share is 2, and two no-site entries are already queued —
# that share has its own block below, and --force does not lift it)
(cd / "fourth-farm" / "demo.json").write_text(json.dumps({"name": "Fourth Farm", "website": "https://fourthfarm.com"}))
_ok4, _, _ = Q.add("fourth-farm", "kim@blueoakfarm.com", "https://third-farm.preview.youragency.com", "The hours on fourthfarm.com", str(cd / "fourth-farm" / "email-1.txt"), force=True)
checks["…--force queues it anyway"] = _ok4 and len(Q.ready()) == 3
_pro["queue_target"] = _old_t if _old_t is not None else 60
Q.drop("third-farm"); Q.drop("fourth-farm")
checks["--drop of a slug that is not queued exits 1"] = cli("--drop", "nope")[0] == 1
(cd / "second-farm" / "index.html").write_text('<html><img src="img/a.jpg" alt="x"></html>')
rc, out = cli("--drop", "second-farm")
checks["--drop empties it"] = rc == 0 and Q.ready() == []

# ── the link test (the owner, 2026-11-08): LINK arm = §0b with the demo link; OFFER arm = §0c, 'want the link?', no link ──
LX.EXP.update({"enabled": True, "share_offer": 0.5, "since": "2026-01-01"})
_cands = [f"lt{i}@blueoakfarm.com" for i in range(1, 60)]
OFFER_A = next(a for a in _cands if LX.arm(a) == "offer"); LINK_A = next(a for a in _cands if LX.arm(a) == "link")
(sd / "demo_checks.jsonl").open("a").write(json.dumps({"ts": ago(minutes=20), "url": "https://lt-farm.preview.youragency.com", "host": "lt-farm.preview.youragency.com", "ok": True, "problems": [], "links": 8, "images": 5}) + "\n")
checks["--arm names the arm, with the shape it wants"] = "ARM=offer" in cli("--arm", OFFER_A)[1] and "§0c" in cli("--arm", OFFER_A)[1] and "ARM=link" in cli("--arm", LINK_A)[1]
LINK_BODY = BODY.replace("blueoakfarm.com opens a page not found", "ltfarm.com opens a page not found").replace("Sunflowers link", "Orders link")
OFFER_BODY = ("Hi Pat — the Orders link on ltfarm.com opens a page not found, right in the middle of the season.\n\n"
              "I went ahead and built Blue Oak Farm a first page from your own photos and words — the hours, the stand and the call button all working on a phone. "
              "It's yours either way. Want the link? Reply with a word and I'll send it.\n\nI did the site for Hollis Organic Farm recently — hollisfarm.com.\n\n"
              "If not, a one-word no and I won't write again.\n\n— Your Name")
checks["offer arm: the §0b body WITH the link is refused"] = refused("lt-farm", OFFER_A, "https://lt-farm.preview.youragency.com", "The orders link on ltfarm.com", folder("lt-farm", LINK_BODY.format(url="https://lt-farm.preview.youragency.com")), "OFFER arm")
checks["offer arm: a body that does not offer the page is refused"] = refused("lt-farm", OFFER_A, "https://lt-farm.preview.youragency.com", "The orders link on ltfarm.com", folder("lt-farm", OFFER_BODY.replace("Want the link? Reply with a word and I'll send it.", "It is a good page."), name="email-nooffer.txt"), "must offer the page")
_okq, _pq, _eq = Q.add("lt-farm", OFFER_A, "https://lt-farm.preview.youragency.com", "The orders link on ltfarm.com", folder("lt-farm", OFFER_BODY, name="email-offer.txt"))
if not _okq:
    print("offer add refused:", _pq)
checks["offer arm: the §0c body (offered, no link) queues with its arm recorded; --json carries it"] = _okq and _eq.get("arm") == "offer" and any(x["slug"] == "lt-farm" and x.get("arm") == "offer" for x in json.loads(cli("--json")[1]))
checks["…the list names the arm"] = "[offer]" in cli()[1] and "link test:" in cli()[1]
pathlib.Path(cd / "lt-farm" / "email-offer.txt").write_text(OFFER_BODY.replace("Want the link?", "Here it is: https://lt-farm.preview.youragency.com — want the link?"))
checks["offer arm: an entry whose body later gains the link is HELD"] = not any(x["slug"] == "lt-farm" for x in Q.ready()) and any("OFFER arm" in Q.hold_reason(e) for e in Q.held() if e["slug"] == "lt-farm")
pathlib.Path(cd / "lt-farm" / "email-offer.txt").write_text(OFFER_BODY)
checks["…and back once the link is out"] = any(x["slug"] == "lt-farm" for x in Q.ready())
Q.drop("lt-farm")
checks["link arm: the §0c body (no link) is refused as before, naming the arm"] = refused("lt-farm", LINK_A, "https://lt-farm.preview.youragency.com", "The orders link on ltfarm.com", folder("lt-farm", OFFER_BODY, name="email-offer2.txt"), "LINK arm")
_okl, _pl, _el = Q.add("lt-farm", LINK_A, "https://lt-farm.preview.youragency.com", "The orders link on ltfarm.com", folder("lt-farm", LINK_BODY.format(url="https://lt-farm.preview.youragency.com"), name="email-link.txt"))
checks["link arm: the §0b body queues with arm link"] = _okl and _el.get("arm") == "link"
Q.drop("lt-farm")
# an entry queued before the test began stays the link arm it was written for, whatever its address hashes to
(cd / "legacy-farm").mkdir(exist_ok=True)
(cd / "legacy-farm" / "ready.json").write_text(json.dumps({"slug": "legacy-farm", "to": OFFER_A, "url": "https://lt-farm.preview.youragency.com", "subject": "x", "body_file": str(cd / "legacy-farm" / "email-1.txt"), "queued_at": "2025-12-01T00:00:00+00:00"}))
(cd / "legacy-farm" / "email-1.txt").write_text(LINK_BODY.format(url="https://lt-farm.preview.youragency.com"))
(cd / "legacy-farm" / "index.html").write_text('<html><img src="img/a.jpg" alt="x"></html>')
checks["an entry queued before `since` is the link arm, even for an offer-hash address"] = Q.arm_of(json.loads((cd / "legacy-farm" / "ready.json").read_text())) == "link" and LX.arm_for_send(OFFER_A) == "link"
# (2026-11-08 review) the offer arm must not name the demo's host even without https:// (mail clients linkify it)
checks["offer arm: a body naming the demo host without https:// is refused"] = refused("lt-farm", OFFER_A, "https://lt-farm.preview.youragency.com", "The orders link on ltfarm.com", folder("lt-farm", OFFER_BODY.replace("Want the link?", "It lives at lt-farm.preview.youragency.com. Want the link?"), name="email-host.txt"), "names the demo's host")
# the arm is a RECORD: a share_offer edit never re-arms a drafted entry, the sender reads the entry's arm like arm_of does
OFFER_B = next(a for a in _cands if LX.arm(a) == "offer" and a != OFFER_A)
(cd / "drafted-farm").mkdir(exist_ok=True)
(cd / "drafted-farm" / "ready.json").write_text(json.dumps({"slug": "drafted-farm", "to": OFFER_B, "url": "https://lt-farm.preview.youragency.com", "subject": "y", "body_file": str(cd / "drafted-farm" / "email-1.txt"), "queued_at": ago(hours=2), "arm": "offer"}))
(cd / "drafted-farm" / "email-1.txt").write_text(OFFER_BODY)
(cd / "drafted-farm" / "index.html").write_text('<html><img src="img/a.jpg" alt="x"></html>')
_share = LX.EXP["share_offer"]; LX.EXP["share_offer"] = 0.0
checks["a share_offer edit does not re-arm a drafted entry: arm_of and the sender both keep its recorded offer"] = Q.arm_of(json.loads((cd / "drafted-farm" / "ready.json").read_text())) == "offer" and LX.arm_with_source(OFFER_B) == ("offer", "queued") and LX.arm(OFFER_B) == "link"
LX.EXP["share_offer"] = _share
# a thread already emailed is the arm its email WENT OUT in (the ledger's variant), never a fresh hash
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=10), "to": LINK_A, "subject": "s", "mode": "cold", "sent": True, "mailbox": "hey", "variant": "offer"}) + "\n")
OFFER_C = next(a for a in _cands if LX.arm(a) == "offer" and a not in (OFFER_A, OFFER_B))
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=12), "to": OFFER_C, "subject": "s", "mode": "cold", "sent": True, "mailbox": "hey", "demo": True}) + "\n")
checks["an emailed address reads as the variant on its ledger row (offer), whatever its hash"] = LX.arm_with_source(LINK_A) == ("offer", "sent")
checks["…and a pre-test row (no variant) is the LINK arm its email carried, even for an offer-hash address"] = LX.arm_with_source(OFFER_C) == ("link", "sent")
OFFER_D = next(a for a in _cands if LX.arm(a) == "offer" and a not in (OFFER_A, OFFER_B, OFFER_C))
(sd / "outreach_sent.jsonl").open("a").write(json.dumps({"ts": ago(days=1), "to": OFFER_D, "mode": "cold", "sent": False, "error": "x"}) + "\n")
checks["…a failed send is no record: the hash still decides"] = LX.arm_with_source(OFFER_D) == ("offer", "new")
# the test switched off: every entry is the link arm whatever it recorded
LX.EXP["enabled"] = False
checks["test off: arm_of is '' even for an entry that recorded offer, and so is the sender's arm"] = Q.arm_of(json.loads((cd / "drafted-farm" / "ready.json").read_text())) == "" and LX.arm_for_send(OFFER_B) == ""
checks["…and the §0c entry is then HELD for its missing link"] = "the demo link is not in the body" in Q.hold_reason(json.loads((cd / "drafted-farm" / "ready.json").read_text()))
Q.drop("drafted-farm")

# ── the stock subject (2026-11-12: 29 of 36 queued were "A first page for X", 1.0% against 2.0%) ──────────────────
checks["is_stock_subject: the stock shape in any case/spacing, never the other no-site shapes"] = (
    Q.is_stock_subject("A first page for Beul Creek Farm") and Q.is_stock_subject("  a  First Page for x")
    and not Q.is_stock_subject("Your Travel Kansas listing, as a first page") and not Q.is_stock_subject("A page for the pumpkin patch on Route 9")
    and not Q.is_stock_subject("The \"not private\" warning on examplebiz2.com") and not Q.is_stock_subject(""))
checks["stock_cap: share x queue_target (0.25 x 60 = 15; the live config is 0.25 x 30 = 7)"] = Q.stock_cap() == 15
_pr = ramp.OUT["prospecting"]
_pr["stock_subject_max_share"] = 1 / 60                      # cap 1 in this suite
_stock = {}
for i, word in enumerate(("Hayride", "Cider", "Pumpkin")):
    sl = f"stock-{i}"
    url = f"https://{sl}.preview.youragency.com"
    (sd / "demo_checks.jsonl").open("a").write(json.dumps({"ts": ago(hours=1), "url": url, "host": f"{sl}.preview.youragency.com",
                                                          "ok": True, "problems": [], "links": 8, "images": 5}) + "\n")
    _stock[sl] = (url, folder(sl, BODY.format(url=url).replace("Sunflowers link", f"{word} link")))
def _q(sl, subject):
    return Q.add(sl, f"{sl}@blueoakfarm.com", _stock[sl][0], subject, _stock[sl][1])
_a0 = _q("stock-0", "A first page for Stock Zero Farm")
_a1 = _q("stock-1", "A first page for Stock One Farm")
checks["under the cap a stock subject queues; one past it is refused, with the shapes that work instead"] = (
    _a0[0] and not _a1[0] and any("stock 'A first page for …'" in p and "at most 1" in p and "pumpkin patch on Route 9" in p for p in _a1[1]))
_a1b = _q("stock-1", "The cider page on stockone.com opens a page not found")
checks["…the same entry with its own hook queues"] = _a1b[0]
checks["--force does not lift the stock cap (it is about the queue being full, nothing else)"] = (
    not Q.add("stock-2", "stock-2@blueoakfarm.com", _stock["stock-2"][0], "A first page for Stock Two Farm", _stock["stock-2"][1], force=True)[0])
_before = json.loads((cd / "stock-0" / "ready.json").read_text())
_s_ok = Q.set_subject("stock-0", "Your Travel Kansas listing, as a first page for Stock Zero")
_after = json.loads((cd / "stock-0" / "ready.json").read_text())
checks["--set-subject rewrites only the subject, keeps the old one as subject_was, and the entry its place, check and hash"] = (
    _s_ok[0] and _after["subject"] == "Your Travel Kansas listing, as a first page for Stock Zero"
    and _after["subject_was"] == "A first page for Stock Zero Farm" and _after.get("subject_set_at")
    and all(_after[k] == _before[k] for k in ("to", "url", "body_file", "body_hash", "queued_at", "demo_checked_at", "operator"))
    and not (cd / "stock-0" / "ready.json.tmp").exists())
checks["…and with the stock one gone, another business may use the stock shape again"] = _q("stock-2", "A first page for Stock Two Farm")[0]
def _set_refused(sl, subject, needle):
    ok_, probs_, _ = Q.set_subject(sl, subject)
    return (not ok_) and any(needle in p for p in probs_)
checks["--set-subject applies the --add rails: queued elsewhere, sent lately, the stock cap, empty, unchanged, unknown slug"] = (
    _set_refused("stock-0", "the CIDER page on stockone.com opens a page not found", "already queued for stock-1")
    and _set_refused("stock-0", "the sunflowers page on blueoakfarm.com opens a 404", "already used on")
    and _set_refused("stock-0", "A first page for Stock Zero Farm", "stock 'A first page for …'")
    and _set_refused("stock-0", "   ", "empty")
    and _set_refused("stock-0", "Your Travel Kansas listing, as a first page for Stock Zero", "already has")
    and _set_refused("no-such-farm", "Anything at all", "nothing queued under"))
checks["…a second rewrite keeps the ORIGINAL subject as subject_was"] = (
    Q.set_subject("stock-0", "The hayride page on stockzero.com opens a page not found")[0]
    and json.loads((cd / "stock-0" / "ready.json").read_text())["subject_was"] == "A first page for Stock Zero Farm")
def _cli(*argv):
    sys.argv = ["send_queue.py", *argv]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = Q.main()
    return rc, buf.getvalue()
_pr["stock_subject_max_share"] = 0.0                         # cap 0: the one stock entry left is over it
_rc_l, _out_l = _cli("--stock-subjects")
_rc_q, _out_q = _cli()
checks["--stock-subjects: the count, the cap, OVER with the fix, one row per stock entry — no address"] = (
    _rc_l == 0 and "STOCK 1 of " in _out_l and "(at most 0)" in _out_l and "OVER by 1" in _out_l and "--set-subject <slug>" in _out_l
    and "stock-2" in _out_l and "A first page for Stock Two Farm" in _out_l and "@" not in _out_l)
checks["the plain queue listing says STOCK when over the cap (the night's step 0 sees it)"] = _rc_q == 0 and "STOCK 1 queued subjects" in _out_q
_rc_s, _out_s = _cli("--set-subject", "stock-2", "--subject", "The pumpkin page on stocktwo.com opens a page not found")
_rc_r, _out_r = _cli("--set-subject", "stock-1", "--subject", "A first page for Stock One Farm")
checks["--set-subject CLI: SUBJECT_SET / rc 0; a refusal prints REFUSED + SUBJECT_REFUSED / rc 2"] = (
    _rc_s == 0 and "SUBJECT_SET=stock-2" in _out_s and _rc_r == 2 and "REFUSED:" in _out_r and "SUBJECT_REFUSED=" in _out_r
    and "STOCK" not in _cli()[1])
checks["a subject naming the demo's address is refused (--set-subject and --add), with or without https://"] = (
    _set_refused("stock-1", "Your page at stock-1.preview.youragency.com", "names the demo's address")
    and _set_refused("stock-1", "See https://stock-1.preview.youragency.com on a phone", "names the demo's address")
    and refused("stock-9", "stock-9@blueoakfarm.com", "https://stock-9.preview.youragency.com", "stock-9.preview.youragency.com is live",
                folder("stock-9", BODY.format(url="https://stock-9.preview.youragency.com").replace("Sunflowers link", "Corn maze link")),
                "names the demo's address"))
_saved_target = _pr["queue_target"]
_caps = {}
_err = io.StringIO()
with contextlib.redirect_stderr(_err):
    for raw in (None, "", "25%", 25, "abc", 0.25, 2, -1, "1%", "0.5%", "100%"):
        _pr["stock_subject_max_share"] = raw
        _pr["queue_target"] = 30
        _caps[str(raw)] = Q.stock_cap()
checks["stock_cap: an unreadable share is 0.25 with a WARN and keeps queue_target; a percent reads as one; clamped to [0, 1]"] = (
    _caps == {"None": 7, "": 7, "25%": 7, "25": 7, "abc": 7, "0.25": 7, "2": 0, "-1": 0, "1%": 0, "0.5%": 0, "100%": 30}
    and "WARN: outreach.prospecting.stock_subject_max_share 'abc'" in _err.getvalue())
_pr["queue_target"] = _saved_target
del _pr["stock_subject_max_share"]
for sl in _stock:
    Q.drop(sl)
Q.drop("stock-9")

# ── "Your site, handled" (the owner, 2026-11-18): the no-site share and the Sierra-foothills opener ─────────────────
Q.drop("legacy-farm")                                         # a fixture of the link-test block; this block starts from an empty queue
def _built(slug, word, spec, body=None):
    """A built, checked, drafted demo for <slug>@blueoakfarm.com (a Google inbox) with this demo.json (None: none)."""
    url = f"https://{slug}.preview.youragency.com"
    (sd / "demo_checks.jsonl").open("a").write(json.dumps({"ts": ago(minutes=10), "url": url, "host": f"{slug}.preview.youragency.com",
                                                          "ok": True, "problems": [], "links": 8, "images": 5}) + "\n")
    bf_ = folder(slug, (body or BODY).format(url=url).replace("Sunflowers link", f"{word} link"))
    if spec is not None:
        (cd / slug / "demo.json").write_text(json.dumps(spec))
    return url, bf_
def _add(slug, url, bf_, subject, force=False):
    return Q.add(slug, f"{slug}@blueoakfarm.com", url, subject, bf_, force=force)
CA_BODY = BODY.replace("I'm a web designer in the Sierra foothills.", "I'm a web designer in California.")
checks["the live config sets no_site_max_share, a share in [0, 1] (the owner, 2026-11-18: 0.3 x queue_target 30 = 9)"] = (
    isinstance(_LIVE_NO_SITE_SHARE, (int, float)) and 0 <= _LIVE_NO_SITE_SHARE <= 1)

# the no-site share: at most no_site_max_share x queue_target of the live queue are businesses with no website
checks["has_site: a non-empty \"website\" in demo.json; empty, blank, absent or no demo.json at all is no site"] = (
    _built("hs-yes", "Barn", {"name": "Yes Farm", "website": "https://yesfarm.com"}) and Q.has_site("hs-yes")
    and _built("hs-empty", "Barn", {"name": "Empty Farm", "website": ""}) and not Q.has_site("hs-empty")
    and _built("hs-blank", "Barn", {"name": "Blank Farm", "website": "   "}) and not Q.has_site("hs-blank")
    and _built("hs-none", "Barn", {"name": "None Farm"}) and not Q.has_site("hs-none")
    and _built("hs-nospec", "Barn", None) and not Q.has_site("hs-nospec"))
checks["has_site: a dead domain of theirs (demo.json \"domain\", no \"website\") is a site; a blank one is not"] = (
    _built("hs-dead", "Barn", {"name": "Dead Farm", "domain": "deadfarm.com"}) and Q.has_site("hs-dead")
    and _built("hs-deadurl", "Barn", {"name": "Dead Url Farm", "domain": "https://www.deadurlfarm.com/"}) and Q.has_site("hs-deadurl")
    and _built("hs-deadblank", "Barn", {"name": "Dead Blank Farm", "domain": "  "}) and not Q.has_site("hs-deadblank")
    and all(_built(f"hs-ph{i}", "Barn", {"name": f"Placeholder Farm {i}", "domain": v}) and not Q.has_site(f"hs-ph{i}")
            for i, v in enumerate(("n/a", "TBD", "none", "owner@gmail.com", "facebook.com", "farm.square.site"))))
checks["has_site never guesses from the email: a domain named in the body (the proof line, a parked guess) is not theirs"] = (
    _built("hs-guess", "Barn", {"name": "Guess Farm"},
           body=BODY.replace("blueoakfarm.com", "guessfarm.com")) and not Q.has_site("hs-guess"))
_caps_ns = {}
_err_ns = io.StringIO()
with contextlib.redirect_stderr(_err_ns):
    for raw in (None, "30%", 30, "abc", 0.3, 2, -1, "100%"):
        _pr["no_site_max_share"] = raw
        _pr["queue_target"] = 30
        _caps_ns[str(raw)] = Q.no_site_cap()
checks["no_site_cap: share x queue_target rounded down (0.3 x 30 = 9); a percent reads as one; unreadable is 0.3 with a WARN"] = (
    _caps_ns == {"None": 9, "30%": 9, "30": 9, "abc": 9, "0.3": 9, "2": 0, "-1": 0, "100%": 30}
    and "WARN: outreach.prospecting.no_site_max_share 'abc' is not a number — using 0.3" in _err_ns.getvalue())
_pr["queue_target"] = _saved_target
_pr["no_site_max_share"] = 1 / 60                              # cap 1 in this suite
checks["…the queue starts this block with no business without a site, and the cap is 1"] = Q.no_site_entries() == [] and Q.no_site_cap() == 1
_n0 = _built("ns-zero", "Cider", {"name": "Zero Farm", "place": "Grass Valley, CA"})
_n1 = _built("ns-one", "Hayride", {"name": "One Farm", "place": "Auburn, CA"})
_s0 = _built("site-zero", "Pumpkin", {"name": "Site Zero Farm", "place": "Auburn, CA", "website": "https://sitezerofarm.com"})
_a_n0 = _add("ns-zero", *_n0, "The cider press at Zero Farm, as a page")
_a_n1 = _add("ns-one", *_n1, "The hayrides at One Farm, as a page")
checks["under the cap a business with no website queues; one past it is refused, saying plainly to queue a live site with a break first"] = (
    _a_n0[0] and not _a_n1[0]
    and any("has no website" in p and "at most 1" in p and "queue a business with a live site and a break they can see first" in p
            for p in _a_n1[1]))
checks["--force does not lift the no-site share (it is about the queue being full, nothing else)"] = (
    not _add("ns-one", *_n1, "The hayrides at One Farm, as a page", force=True)[0])
checks["…a business WITH a website still queues while the no-site share is full"] = _add("site-zero", *_s0, "The pumpkin page on sitezerofarm.com opens a page not found")[0]
_d0 = _built("dead-zero", "Corn maze", {"name": "Dead Zero Farm", "place": "Auburn, CA", "domain": "deadzerofarm.com"})
checks["…and so does a business whose own domain is dead (demo.json \"domain\"): it had a site, it is not a no-site farm"] = (
    _add("dead-zero", *_d0, "deadzerofarm.com no longer opens")[0] and "dead-zero" not in [x["slug"] for x in Q.no_site_entries()])
_pr["no_site_max_share"] = 0.0                                 # cap 0: the one queued is over it
checks["an entry already queued is never withdrawn or held for the share: it still sends"] = (
    any(x["slug"] == "ns-zero" for x in Q.ready()) and not any(x["slug"] == "ns-zero" for x in Q.held()) and Q.hold_reason(
        json.loads((cd / "ns-zero" / "ready.json").read_text())) == "")
_pr["no_site_max_share"] = 1 / 60
_rc_ns, _out_ns = _cli("--no-site")
_rc_ql, _out_ql = _cli()
checks["--no-site: the count of the live queue, the cap, AT THE CAP with the plain fix, one row per entry — no address"] = (
    _rc_ns == 0 and "NO-SITE 1 of 3 queued are businesses with no website (at most 1)" in _out_ns and "AT THE CAP" in _out_ns
    and "queue a business with a live site and a break they can see first" in _out_ns and "ns-zero" in _out_ns
    and "site-zero" not in _out_ns and "dead-zero" not in _out_ns and "@" not in _out_ns)
checks["the plain queue listing says NO-SITE at the cap (the night sees it before it builds)"] = (
    _rc_ql == 0 and "NO-SITE 1 queued are businesses with no website (at most 1)" in _out_ql)
Q.drop("ns-zero")
_a_n1b = _add("ns-one", *_n1, "The hayrides at One Farm, as a page")
checks["…with it sent or dropped, the next business with no website queues"] = _a_n1b[0] and [x["slug"] for x in Q.no_site_entries()] == ["ns-one"]
_pr["no_site_max_share"] = 1.0
for sl in ("ns-one", "site-zero", "dead-zero"):
    Q.drop(sl)

# the opener: "a web designer in the Sierra foothills" only to California; elsewhere "a web designer in California"
_place_cases = {
    "Grass Valley, California": "ca", "Nevada City, CA": "ca", "Nevada City, CA 95959": "ca", "Grass Valley 95945": "ca",
    "Lake Tahoe, CA/NV": "ca", "Grass Valley CA": "ca", "123 Main St\nAuburn, Calif. 95603": "ca",
    "Sitka, Alaska": "outside", "Crestwood, IL": "outside", "Kodiak, AK 99615": "outside", "Stateline, Nevada": "outside",
    "1641 N. National Rd., Suite B\nColumbus, IN 47201": "outside", "Columbus OH 43215": "outside", "Washington, DC": "outside",
    "Big Lake, MN": "outside", "Spearfish, South Dakota": "outside", "Virginia City, NV": "outside", "Medford, OR.": "outside",
    "": "", "Crestwood": "", "Nevada City": "", "Nevada County": "", "Oregon House": "", "Colorado Blvd, Pasadena": "",
    "the Sierra Nevada foothills": "", "92000 Highway 1, Sitka": "", "Drive-IN theater lot": "", "Mt Shasta": "",
    "1234 Main St NE\nFresno": "", "104 22nd Ave NE, Suite 1": "",
    # a street, a P.O. Box or a town named California is not California; the old abbreviations are states
    "2800 N California Ave\nChicago, IL": "outside", "PO Box 95301\nTopeka, KS": "outside", "P.O. Box 95301": "",
    "California, PA 15419": "outside", "Bend, Ore.": "outside", "Hays, Kan. 67601": "outside", "Seattle, Wash.": "outside",
    "Elko, Nev.": "outside", "Flagstaff, Ariz. 86001": "outside",
    # the word California outside the state's place loses to another state's address; text after an address is fine
    "California Nails | 12 Main St | Austin, TX 78701": "outside", "1200 California Gulch Rd, Leadville, CO 80461": "outside",
    "California Creek trailhead | Kodiak, AK 99615": "outside", "California Closets franchise, Reno, NV 89501": "outside",
    "California, Pa.": "outside", "California, Pennsylvania": "outside", "California, Missouri": "outside",
    "Reno, NV 89501 USA": "outside", "Reno, NV 89501 (behind the feed store)": "outside", "Reno, NV — open daily": "outside",
    "Medford, OR · 97501": "outside", "Reno, NV\xa089501": "outside", "Omaha, NE 68102": "outside",
    "Sacramento, CA 95814 (Midtown)": "ca", "Truckee, Calif.": "ca", "Northern California": "ca", "California": "ca",
    "Rear lot, NE corner of Main\nGrass Valley 95945": "ca", "Mo. River Farm": ""}
_got = {k: Q.place_verdict(k)[0] for k in _place_cases}
checks["place_verdict: California by name, ', CA', a closing 'CA' or a CA ZIP; another state by name or postal code; no state is unknown"] = _got == _place_cases
if _got != _place_cases:
    print("place_verdict mismatches:", {k: (v, _place_cases[k]) for k, v in _got.items() if v != _place_cases[k]})
checks["…and it names the state it found — the address's postal code over a town named after a state, never a street direction"] = (
    Q.place_verdict("Sitka, Alaska") == ("outside", "Alaska") and Q.place_verdict("Crestwood, IL") == ("outside", "Illinois")
    and Q.place_verdict("Spearfish, south dakota") == ("outside", "South Dakota")
    and Q.place_verdict("Delaware Water Gap, PA\n101 Broad St\nDelaware Water Gap, PA 18327") == ("outside", "Pennsylvania")
    and Q.place_verdict("New York Mills, MN") == ("outside", "Minnesota")
    and Q.place_verdict("Waseca, Minnesota\n104 22nd Ave NE, STE 1\nWaseca, MN 56093") == ("outside", "Minnesota"))
checks["SIERRA_RE: the opener in its shapes, never the proof line's Nevada City"] = (
    all(Q.SIERRA_RE.search(s) for s in ("I'm a web designer in the Sierra foothills.", "a designer up in the Sierra Nevada foothills",
                                        "from the sierra foothill town of Auburn", "a web designer in the foothills of the Sierra Nevada",
                                        "a Sierra-foothills web designer", "up in the foothills of the Sierras",
                                        "from the Sierra's foothills"))
    and not any(Q.SIERRA_RE.search(s) for s in ("I recently built hollisfarm.com for Hollis Organic Farm in Fairview.",
                                                "I'm a web designer in California.", "the foothills of the Ozarks")))
_ca = _built("op-ca", "Apple", {"name": "Gold Country Farm", "place": "Grass Valley, California", "website": "https://goldcountryfarm.com",
                                "sections": [{"type": "visit", "address": "123 Main St\nGrass Valley, CA 95945"}]})
_sk = _built("op-sitka", "Salmon", {"name": "Sitka Smokehouse", "place": "Sitka, Alaska", "website": "https://sitkasmoke.com"})
_il = _built("op-crest", "Orchard", {"name": "Crestwood Orchard", "place": "Crestwood, IL", "website": "https://crestwoodorchard.com"})
_np = _built("op-noplace", "Maze", {"name": "Somewhere Farm", "website": "https://somewherefarm.com"})
_CAP_SPEC = {"name": "CA Plumbing", "place": "Columbus", "website": "https://caplumbing.com",
             "sections": [{"type": "visit", "address": "Rear lot, CA Plumbing\n100 Main St\nColumbus, OH 43215"}]}
_cp = _built("op-caplumb", "Valve", _CAP_SPEC)
_r_ca = _add("op-ca", *_ca, "The apple page on goldcountryfarm.com opens a page not found")
_r_sk = _add("op-sitka", *_sk, "The salmon page on sitkasmoke.com opens a page not found")
_r_il = _add("op-crest", *_il, "The orchard page on crestwoodorchard.com opens a page not found")
_r_np = _add("op-noplace", *_np, "The maze page on somewherefarm.com opens a page not found")
_r_cp = _add("op-caplumb", *_cp, "The valve page on caplumbing.com opens a page not found")
if not _r_ca[0] or not _r_np[0]:
    print("opener adds refused:", _r_ca[1], _r_np[1])
def _opener_refusal(r, where):
    return (not r[0]) and any("Sierra foothills" in p and where in p and "outside California" in p
                              and 'say "a web designer in California" outside California' in p for p in r[1])
checks["--add: the Sierra-foothills opener to a California business queues"] = _r_ca[0]
checks["--add: …to Sitka, Alaska is refused, naming the place and the fix ('a web designer in California')"] = _opener_refusal(_r_sk, "Sitka, Alaska (Alaska")
checks["--add: …to 'Crestwood, IL' is refused"] = _opener_refusal(_r_il, "Crestwood, IL (Illinois")
checks["--add: …to a business whose demo.json names no place queues (unknown is never held)"] = _r_np[0]
checks["--add: …to a business named 'CA Plumbing' in Ohio is refused: its own name is not its place"] = (
    _opener_refusal(_r_cp, "Columbus (Ohio") and Q.place_verdict("Rear lot, CA Plumbing\n100 Main St\nColumbus, OH 43215")[0] == "ca"
    and Q.place_verdict(Q.place_text(_CAP_SPEC)) == ("outside", "Ohio"))
_sk_ca = folder("op-sitka", CA_BODY.format(url=_sk[0]).replace("Sunflowers link", "Salmon link"), name="email-ca.txt")
_r_sk2 = _add("op-sitka", _sk[0], _sk_ca, "The salmon page on sitkasmoke.com opens a page not found")
checks["…the same Sitka email saying 'a web designer in California' queues"] = _r_sk2[0]
checks["…a subject that says it is refused like the body (the subject is part of the email)"] = (
    not _add("op-crest", _il[0], folder("op-crest", CA_BODY.format(url=_il[0]).replace("Sunflowers link", "Orchard link"), name="email-ca.txt"),
             "A web designer in the Sierra foothills, for Crestwood Orchard")[0]
    and any("Sierra foothills" in p for p in _add("op-crest", _il[0], str(cd / "op-crest" / "email-ca.txt"),
                                                   "A web designer in the Sierra foothills, for Crestwood Orchard")[1]))
_set_sk = Q.set_subject("op-sitka", "Sitka Smokehouse, from a web designer in the Sierra foothills")
checks["…and --set-subject refuses it too"] = (not _set_sk[0]) and any("outside California" in p for p in _set_sk[1])
pathlib.Path(_sk_ca).write_text(pathlib.Path(_sk_ca).read_text().replace("a web designer in California.", "a web designer in the Sierra foothills."))
_sk_entry = json.loads((cd / "op-sitka" / "ready.json").read_text())
checks["the day's check: a queued Sitka email that says 'Sierra foothills' is HELD with the fix, not ready"] = (
    "a web designer in California" in Q.hold_reason(_sk_entry) and "Sitka, Alaska" in Q.hold_reason(_sk_entry)
    and any(x["slug"] == "op-sitka" for x in Q.held()) and not any(x["slug"] == "op-sitka" for x in Q.ready())
    and "op-sitka" not in [x["slug"] for x in Q.broken()])
_rc_h, _out_h = _cli()
checks["…the listing names it under HELD with the reason"] = (
    _rc_h == 0 and "HELD 1" in _out_h and "Sierra foothills' to a business outside California" in _out_h
    and "Sitka, Alaska (Alaska, outside California)" in _out_h and "@" not in _out_h)
pathlib.Path(_sk_ca).write_text(pathlib.Path(_sk_ca).read_text().replace("a web designer in the Sierra foothills.", "a web designer in California."))
checks["…and saying 'California' releases it"] = any(x["slug"] == "op-sitka" for x in Q.ready()) and Q.hold_reason(_sk_entry) == ""
checks["the day's check holds nothing in California or with no place: the CA and no-place entries still send"] = (
    any(x["slug"] == "op-ca" for x in Q.ready()) and any(x["slug"] == "op-noplace" for x in Q.ready()))
for sl in ("op-ca", "op-sitka", "op-crest", "op-noplace", "op-caplumb"):
    Q.drop(sl)
ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k); ok &= bool(v)
sys.exit(0 if ok else 1)
