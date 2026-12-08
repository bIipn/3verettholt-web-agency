#!/usr/bin/env python3
"""The demo builder (agents/build_demo.py): a spec builds an accessible one-pager,
the hero takes its form from the photo's real size, and every honesty / safety
refusal holds — hotlinks, stock, placeholder text, uncited reviews, unsafe
links, missing files or alt text, no visit section — and every photo is
provably THEIRS (the owner, 2026-10-28): a source record from fetch_images.py,
a page of theirs, never another client's photo. Offline, temp folders,
synthetic image headers."""
import contextlib, copy, io, json, pathlib, re, shutil, struct, sys, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import build_demo as B
import fetch_images as FI
from lib import photo_sources as PS

B.mark3d_on = lambda: True          # the hero checks below expect the 3D mark, whatever config.yaml's demo_build.mark3d says today
_real_logo_switch = B.mark3d_logo_on
B.mark3d_logo_on = lambda: True     # …and their own logo as the mark, whatever demo_build.mark3d_logo says today
ROOT = pathlib.Path(tempfile.mkdtemp(prefix="demo-test-"))
SITE = "https://blueoakfarm.com"


def png(path, w, h, salt=b""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x02\x00\x00\x00" + b"\x00" * 4 + salt)


def jpg(path, w, h, salt=b""):
    """A JPEG header of that size; the salt (a comment segment) makes each file's bytes its own."""
    path.parent.mkdir(parents=True, exist_ok=True)
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + bytes(9)
    com = b"\xff\xfe" + struct.pack(">H", len(salt) + 2) + salt if salt else b""
    sof = b"\xff\xc0" + struct.pack(">HBHH", 17, 8, h, w) + bytes(12)
    path.write_bytes(b"\xff\xd8" + app0 + com + sof + b"\xff\xd9")


def folder(name, hero=(1600, 1000), page=SITE + "/gallery"):
    """A client folder of photos downloaded from `page`, each with its source record."""
    d = ROOT / name
    if d.exists():
        shutil.rmtree(d)
    if hero:
        jpg(d / "img/hero.jpg", *hero, salt=f"{name}/hero".encode())
    for n in ("a", "b", "c", "d", "e"):
        jpg(d / f"img/{n}.jpg", 1200, 900, salt=f"{name}/{n}".encode())
    png(d / "img/logo.png", 400, 300, salt=f"{name}/logo".encode())
    for f in sorted((d / "img").glob("*.*")):
        PS.record(d / "img", f.name, f"{SITE}/wp-content/uploads/{f.name}", page)
    return d


BASE = {
    "name": "Blue Oak Farm", "place": "Fairview, California", "website": SITE, "fonts": "fraunces-karla",
    "palette": {"dark": "#2b1d17", "accent": "#a4512b", "highlight": "#f1cf7d"},
    "hero": {"image": "img/hero.jpg", "alt": "The orchard at dusk", "label": "Fairview · since 1972",
             "lines": ["Apples since 1972.", "*Picked the morning you buy them.*"], "text": "A family orchard on Elm Road.",
             "buttons": [{"label": "Visit", "href": "#visit"}]},
    "numbers": [{"big": "1972", "text": "the year we planted"}, {"big": "40", "text": "varieties"}],
    "cta": {"label": "Visit", "href": "#visit"},
    "sections": [
        {"type": "story", "id": "story", "nav": "Story", "label": "Our story", "heading": "Three generations, *one orchard.*",
         "paragraphs": ["We planted in 1972. <script>alert(1)</script>", "Second paragraph."],
         "images": [{"src": "img/a.jpg", "alt": "Rows of trees"}, {"src": "img/b.jpg", "alt": "A crate of apples"}]},
        {"type": "offer", "id": "fruit", "nav": "Fruit", "tone": "cream", "label": "Fruit", "heading": "What's *picking.*",
         "items": [{"image": "img/c.jpg", "alt": "Gala apples", "title": "Gala", "price": "$3", "unit": "/ lb"}, {"title": "Cider", "text": "Pressed weekly."}]},
        {"type": "quotes", "id": "words", "heading": "Kind words", "items": [{"text": "Best apples in the county.", "cite": "Pat L.", "source": "Google review"}]},
        {"type": "gallery", "id": "gallery", "items": [{"src": "img/d.jpg", "alt": "Barn"}, {"src": "img/e.jpg", "alt": "Cider press"}, {"src": "img/a.jpg", "alt": "Rows"}]},
        {"type": "visit", "id": "visit", "nav": "Visit", "heading": "Find us on *Elm Road.*", "address": "2500 Elm Rd\nFairview, CA 95000",
         "hours": ["Daily 9–5, Sept–Dec"], "phone": "(530) 555-0142", "email": "hello@blueoakfarm.com"},
    ],
}


def run(spec, name, args=()):
    d = ROOT / name
    (d / "demo.json").write_text(json.dumps(spec))
    out = io.StringIO()
    old = sys.argv
    sys.argv = ["build_demo.py", *args, str(d / "demo.json")]
    try:
        with contextlib.redirect_stdout(out):
            rc = B.main()
    finally:
        sys.argv = old
    html = (d / "index.html").read_text() if (d / "index.html").exists() else ""
    return rc, out.getvalue(), html


checks = {}

# ── a full spec builds ─────────────────────────────────────────────────────────
folder("full")
rc, out, html = run(BASE, "full")
checks["a complete spec builds: rc 0, index.html written, BUILT line"] = rc == 0 and html.startswith("<!DOCTYPE html>") and "BUILT=" in out
checks["the title carries the name (deploy_demo.sh greps it)"] = "<title>Blue Oak Farm · Fairview, California</title>" in html
checks["every section is on the page with its id"] = all(f'id="{i}"' in html for i in ("story", "fruit", "words", "gallery", "visit"))
checks["nav links only for sections with a nav label"] = all(f'href="#{i}"' in html for i in ("story", "fruit", "visit")) and 'href="#words"' not in html
checks["*emphasis* becomes <em>"] = "<em>one orchard.</em>" in html and "<em>Picked the morning you buy them.</em>" in html
checks["text is escaped — a <script> in the spec is text, never code"] = "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "<script>alert(1)" not in html
checks["a 1600 px hero goes full-bleed and loads first"] = 'class="hero full has3d' in html and 'fetchpriority="high"' in html
checks["a review carries who and where"] = "Pat L. · Google review" in html
checks["the phone is a tappable tel: link with the country code"] = 'href="tel:+15305550142"' in html
checks["the mobile call bar has the CTA and a call button"] = 'class="callbar cb2"' in html and html.count('href="tel:+15305550142"') >= 2
checks["directions + map from the address"] = "maps/dir/?api=1&amp;destination=2500+Elm+Rd%2C+Fairview%2C+CA+95000" in html and 'class="map rv"' in html
checks["image sizes are written (no layout shift)"] = 'width="1200" height="900"' in html
checks["no template tokens, no external scripts beyond the fonts stylesheet"] = (
    "@@" not in html and "{{" not in html and len(re.findall(r"<script[^>]*src=", html)) == 0 and "fonts.googleapis.com/css2?" in html)
checks["works without JavaScript (the reveal falls back)"] = "<noscript><style>.rv{opacity:1;transform:none}</style></noscript>" in html
checks["reduced motion is honoured"] = "prefers-reduced-motion:reduce" in html
checks["the honest footer line"] = "Design preview, built from Blue Oak Farm’s own words and photographs." in html
checks["the run log says where every photo came from"] = f"PHOTOS FROM {SITE}/gallery (6)" in out

# --check validates and writes nothing
folder("check")
rc, out, html = run(BASE, "check", ["--check"])
checks["--check: rc 0, CHECKED line, nothing written"] = rc == 0 and "CHECKED=" in out and not (ROOT / "check/index.html").exists()

# ── the hero takes its form from the photo's real size ─────────────────────────
folder("framed", hero=(800, 600))
rc, out, html = run(BASE, "framed")
checks["an 800 px hero is framed beside the type, said in a warning"] = rc == 0 and 'class="hero framed has3d"' in html and "framed beside the type" in out and "--fw:" in html
folder("tiny", hero=(300, 200))
rc, out, html = run(BASE, "tiny")
checks["a 300 px hero becomes a type-led hero, with the remedy"] = rc == 0 and 'class="hero type has3d"' in html and "too small to carry the page" in out
noimg = copy.deepcopy(BASE); noimg["hero"].pop("image"); noimg["hero"].pop("alt")
folder("type", hero=None)
rc, out, html = run(noimg, "type")
checks["no hero photo → type hero, still builds"] = rc == 0 and 'class="hero type has3d"' in html

# ── refusals: each stops the build and writes nothing ──────────────────────────
def refused(mutate, name, needle):
    s = copy.deepcopy(BASE)
    mutate(s)
    folder(name)
    rc, out, html = run(s, name)
    return rc == 2 and needle in out and not (ROOT / name / "index.html").exists()

checks["a hotlinked image is refused"] = refused(lambda s: s["sections"][0]["images"].__setitem__(0, {"src": "https://cdn.example.com/a.jpg", "alt": "x"}), "hot", "is a hotlink")
checks["a stock photo is refused"] = refused(lambda s: s["sections"][0]["images"].__setitem__(0, {"src": "img/unsplash-orchard.jpg", "alt": "x"}), "stock", "stock photo")
checks["a missing file is refused"] = refused(lambda s: s["sections"][0]["images"].__setitem__(0, {"src": "img/nope.jpg", "alt": "x"}), "missing", "does not exist")
checks["a photo without alt text is refused"] = refused(lambda s: s["sections"][0]["images"].__setitem__(0, {"src": "img/a.jpg"}), "noalt", "needs alt text")
checks["a review without its source is refused"] = refused(lambda s: s["sections"][2]["items"][0].pop("source"), "nosource", "a review needs text, cite")
checks["placeholder text is refused (lorem)"] = refused(lambda s: s["sections"][0]["paragraphs"].append("Lorem ipsum dolor."), "lorem", "placeholder text")
checks["an unfilled [[…]] from the example is refused"] = refused(lambda s: s.__setitem__("name", "[[Business name]]"), "brackets", "placeholder text")
checks["a javascript: link is refused"] = refused(lambda s: s["hero"]["buttons"].append({"label": "x", "href": "javascript:alert(1)"}), "js", "unsafe or malformed link")
checks["no visit section is refused"] = refused(lambda s: s.__setitem__("sections", s["sections"][:4]), "novisit", "a visit section is required")
checks["an unknown type pair is refused"] = refused(lambda s: s.__setitem__("fonts", "comic-sans"), "fonts", "spec.fonts")
checks["spec.domain: a placeholder or an address is refused (it would pass as a site for the no-site share)"] = (
    refused(lambda s: s.__setitem__("domain", "n/a"), "domna", "spec.domain") and refused(lambda s: s.__setitem__("domain", "owner@gmail.com"), "domat", "spec.domain"))
_dom_ok = copy.deepcopy(BASE); _dom_ok["domain"] = "https://www.deadfarm.com/"; folder("domok")
checks["spec.domain: their dead domain builds (the build never reads it)"] = run(_dom_ok, "domok")[0] == 0
checks["a short phone number is refused"] = refused(lambda s: s["sections"][4].__setitem__("phone", "555-0142"), "phone", "does not look like a full number")
nop = copy.deepcopy(BASE); nop["hero"].pop("image"); nop["hero"].pop("alt"); nop["sections"][0]["images"] = []
nop["sections"][1]["items"][0].pop("image"); nop["sections"][1]["items"][0].pop("alt"); nop["sections"] = [x for x in nop["sections"] if x["type"] != "gallery"]
folder("nophoto")
rc, out, html = run(nop, "nophoto")
checks["a page with no photo of theirs builds type-led, with the warning that the email must ask for photos"] = (
    rc == 0 and 'class="hero type has3d"' in html and "no photo of theirs on the page" in out and "EMAIL asks for three or four photos" in out)
checks["a link to a section that does not exist is refused"] = refused(lambda s: s["hero"]["buttons"].append({"label": "Menu", "href": "#menu"}), "deadanchor", "the link #menu goes nowhere")
checks["a visit section with no phone and no email is refused"] = refused(lambda s: (s["sections"][4].pop("phone"), s["sections"][4].pop("email")), "unreachable", "no way to reach them")
s = copy.deepcopy(BASE); s["sections"][4].pop("address"); s["sections"][4].pop("hours")
folder("noaddr")
rc, out, html = run(s, "noaddr")
checks["no address / no hours: warns, still builds (a service business), the call button stays"] = rc == 0 and "no address" in out and "no hours" in out and 'href="tel:+15305550142"' in html
checks["a path outside the folder is refused"] = refused(lambda s: s["sections"][0]["images"].__setitem__(0, {"src": "../other/img/a.jpg", "alt": "x"}), "escape", "inside the client folder")

# ── their own photos only (the owner, 2026-10-28) ──────────────────────────────────
def photo_refused(name, needle, spec=None, page=SITE + "/gallery", tamper=None):
    folder(name, page=page)
    if tamper:
        tamper(ROOT / name)
    rc, out, html = run(spec or BASE, name)
    return rc == 2 and needle in out and not html

checks["a photo with no source record is refused (copied in, generated, from anywhere but fetch_images.py)"] = photo_refused(
    "norec", "has no source record", tamper=lambda d: (d / "img" / PS.SOURCES).unlink())
checks["a photo changed after download is refused (another picture under a recorded name)"] = photo_refused(
    "swapped", "changed since it was downloaded", tamper=lambda d: jpg(d / "img/a.jpg", 1200, 900, salt=b"someone else's photo"))
checks["a photo from a stock site's page is refused"] = photo_refused(
    "stockpage", "stock / AI / image-search", page="https://www.shutterstock.com/image-photo/apple-orchard-123")
checks["a photo whose file came off a stock host is refused, whatever page it was on"] = photo_refused(
    "stockurl", "stock / AI / image-search source is never theirs",
    tamper=lambda d: PS.record(d / "img", "a.jpg", "https://images.unsplash.com/photo-1501004318641", SITE + "/gallery"))
checks["…and a search host is a whole host name: a plumber's own /images/ folder is not bing.com/images (their photos were turned down as stock)"] = (
    not any(PS.NOT_THEIRS.search(u) for u in ("https://www.joesplumbing.com/images/van.jpg", "https://gerrskofuhplumbing.com/images/a.jpg",
                                               "https://www.rockclimbing.com/images/wall.jpg", "https://legoogle.com/imgres?x", "https://my-images.google.com/x"))
    and all(PS.NOT_THEIRS.search(u) for u in ("https://www.bing.com/images/search?q=x", "https://bing.com/images/x", "https://th.bing.com/images/x",
                                              "https://images.google.com/x", "https://www.google.co.uk/imgres?imgurl=x",
                                              "https://their.com/wp-content/uploads/pexels-photo-12.jpg"))
    and PS.page_is_theirs("https://www.joesplumbing.com/images/gallery.html", "Joe's Plumbing", "https://www.joesplumbing.com")[0])
checks["a photo from another business's site is refused"] = photo_refused(
    "elsewhere", "neither their website nor a page with their name", page="https://sparkyelectric.com/gallery")
nosite = copy.deepcopy(BASE); nosite.pop("website")
folder("fbname", page="https://www.facebook.com/BlueOakFarm/photos")
rc, out, html = run(nosite, "fbname")
checks["their own Facebook page (their name in its address) needs no website in the spec"] = rc == 0 and "PHOTOS FROM https://www.facebook.com/BlueOakFarm/photos" in out
folder("ownsite")
checks["…and the run log classes it [own-social]; their own site's photos read [own-site]"] = "[own-social]" in out and "[own-site]" in run(BASE, "ownsite")[1]
checks["a page under their listing is theirs whatever the scheme, the www. or a closing slash (a helper named twice had quietly narrowed this)"] = (
    PS._under("https://www.facebook.com/BlueOakFarm/photos", "http://facebook.com/blueoakfarm/")
    and PS._bare("https://www.Example.com/a/") == "example.com/a"
    and PS.provenance("https://www.facebook.com/BlueOakFarm/photos", "http://facebook.com/blueoakfarm/") == "own-social"
    and not PS._under("https://www.facebook.com/BlueOakFarmhouse", "https://facebook.com/blueoakfarm"))
# a page built only from a tourism board's listing photos: theirs to show, but the log says so and warns about the email line
folder("dirpage", page="https://www.travelks.com/listing/blue-oak-farm/12345/")
rc, out, html = run(nosite, "dirpage")
checks["every photo from a directory listing about them builds, tagged [third-party], with the §0b wording warning"] = (
    rc == 0 and "[third-party]" in out and "every photo on the page is from a directory listing about them (travelks.com)" in out
    and "from the photos on your travelks.com listing and your own words" in out)
listed = copy.deepcopy(nosite); listed["listings"] = ["https://www.facebook.com/profile.php?id=100012345"]
folder("listed", page="https://www.facebook.com/profile.php?id=100012345&sk=photos")
rc, out, html = run(listed, "listed")
checks["a page of theirs without their name in its address builds once it is in spec.listings"] = rc == 0
checks["…and a different profile that merely starts the same is not theirs"] = photo_refused(
    "notlisted", "neither their website", spec=listed, page="https://www.facebook.com/profile.php?id=1000123456")
checks["a website on a shared host (a Facebook page) does not make all of Facebook theirs"] = (
    PS.page_is_theirs("https://www.facebook.com/otherbiz/photos", "Blue Oak Farm", "https://www.facebook.com/bofpage")[0] is False
    and PS.page_is_theirs("https://www.facebook.com/bofpage/photos", "Blue Oak Farm", "https://www.facebook.com/bofpage")[0] is True
    and PS.page_is_theirs("https://shop.blueoakfarm.com/p/1", "Blue Oak Farm", SITE)[0] is True
    and PS.page_is_theirs("https://www.yelp.com/biz/blue-oak-farm-placerville", "Blue Oak Farm")[0] is True
    and PS.page_is_theirs("https://www.google.com/maps/place/Blue+Oak+Farm/@38.7,-120.7", "Blue Oak Farm")[0] is True)
checks["their name, as it shows up in addresses; too short to tell anyone apart → nothing"] = (
    PS.name_keys("Juniper Ridge Farms") == ["juniperridgefarms", "juniperridge"] and PS.name_keys("Joe's Electric, LLC") == ["joeselectric"]
    and PS.name_keys("JB's") == [] and PS.name_keys("The Farm") == [])
# the 2026-10-28 builder test, exactly: an electrician's page with a dairy's cheese photos, even with a record that says otherwise
folder("cheese-dairy")
elec = copy.deepcopy(BASE); elec.update(name="Valley Electric", website="https://valleyelectric.com")
def borrow(d):
    shutil.copy(ROOT / "cheese-dairy/img/a.jpg", d / "img/a.jpg")
    PS.record(d / "img", "a.jpg", "https://valleyelectric.com/a.jpg", "https://valleyelectric.com/gallery")
checks["another business's photo is refused — the cheese on the electrician's page"] = photo_refused(
    "valley-electric", "is the same photo as cheese-dairy/img/a.jpg", spec=elec, page="https://valleyelectric.com/gallery", tamper=borrow)
# a resize keeps the record; a different picture under the same name does not
d = folder("resize")
jpg(d / "img/a.jpg", 600, 450, salt=b"resize/a smaller")
ok_r, why_r = PS.resized(d / "img/a.jpg")
jpg(d / "img/b.jpg", 900, 300, salt=b"a panorama from somewhere")
bad_r, why_b = PS.resized(d / "img/b.jpg")
PS.record(d / "img", "b.jpg", SITE + "/b.jpg", SITE + "/gallery")
rc, out, html = run(BASE, "resize")
checks["fetch_images --resized: a same-proportion shrink keeps its source and builds; another picture is refused"] = (
    ok_r and not bad_r and "not a resize" in why_b and rc == 0)

# fetch_images.py: records every file it saves, judges by the bytes, never overwrites, refuses a missing or stock --page
def big_jpg(w, h, tag):
    p_ = ROOT / "tmp.jpg"
    jpg(p_, w, h, salt=tag.encode() + bytes(1500))
    return p_.read_bytes()
served = {"https://blueoakfarm.com/a.jpg": ("https://blueoakfarm.com/a.jpg", big_jpg(1600, 1000, "fa"), "image/jpeg"),
          "https://cdn.example.net/b": ("https://cdn.example.net/b", big_jpg(1200, 900, "fb"), "binary/octet-stream"),
          "https://blueoakfarm.com/logo.svg": ("https://blueoakfarm.com/logo.svg", b"<svg xmlns='http://www.w3.org/2000/svg'>" + b" " * 2000 + b"</svg>", "image/svg+xml"),
          "https://blueoakfarm.com/x.jpg": ("https://images.unsplash.com/photo-9", big_jpg(800, 600, "fx"), "image/jpeg")}
FI.safe_get = lambda url, **kw: served[url]
dl = ROOT / "dl" / "img"; dl.mkdir(parents=True)
_o = io.StringIO()
with contextlib.redirect_stdout(_o):
    got = [FI.fetch_one(u, dl, i, SITE + "/gallery") for i, u in enumerate(served, FI.next_index(dl))]
recs = PS.load(dl)
checks["fetch_images: saved with a source record; a JPEG labelled binary/octet-stream is saved as .jpg"] = (
    got[:2] == ["img-01.jpg", "img-02.jpg"] and recs["img-01.jpg"]["page"] == SITE + "/gallery"
    and recs["img-02.jpg"]["sha256"] == PS.sha256_of(dl / "img-02.jpg") and recs["img-01.jpg"]["size"] == [1600, 1000])
checks["fetch_images: an SVG is never saved; a redirect onto a stock host is never saved"] = (
    got[2] is None and got[3] is None and not list(dl.glob("img-03*")) and "img-04.jpg" not in recs)
checks["fetch_images: a second page's photos are numbered on, never over the first"] = FI.next_index(dl) == 3
checks["fetch_images: the bytes decide the type (JPEG / PNG / GIF / WEBP / AVIF; not SVG, not a page)"] = (
    [FI.kind(b) for b in (b"\xff\xd8\xff\xe0", b"\x89PNG\r\n\x1a\n", b"GIF89a", b"RIFF\0\0\0\0WEBPVP8 ", b"\0\0\0\x1cftypavif",
                          b"<svg", b"<!DOCTYPE html>")] == [".jpg", ".png", ".gif", ".webp", ".avif", None, None])
def fi_main(*args):
    old, o = sys.argv, io.StringIO()
    sys.argv = ["fetch_images.py", *args]
    try:
        with contextlib.redirect_stdout(o):
            rc_ = FI.main()
    finally:
        sys.argv = old
    return rc_, o.getvalue()
r1 = fi_main("--dest", "03 - CLIENTS/x/img", "https://blueoakfarm.com/a.jpg")
r2 = fi_main("--dest", "03 - CLIENTS/x/img", "--page", "https://www.pexels.com/photo/orchard-1", "https://blueoakfarm.com/a.jpg")
r3 = fi_main("--dest", "03 - CLIENTS/x/img", "--page", SITE, "https://images.unsplash.com/photo-1")
checks["fetch_images: no --page, a stock --page, or a stock URL → refused before anything downloads"] = (
    r1[0] == 3 and "--page is required" in r1[1] and r2[0] == 3 and "pexels.com" in r2[1] and r3[0] == 3 and "unsplash" in r3[1])

# the shipped example cannot be built as-is
d = ROOT / "example"; d.mkdir(exist_ok=True)
(d / "demo.json").write_text(json.dumps(B.EXAMPLE))
rc, sp, _ = B.build(d / "demo.json", write=False)
checks["--example refuses until every [[…]] is replaced"] = rc == 2 and any("placeholder text" in e for e in sp.errors)

# an unknown key is a warning, not a refusal
s = copy.deepcopy(BASE); s["sections"][0]["paragrahps"] = ["typo"]
folder("typo")
rc, out, html = run(s, "typo")
checks["a typo'd key warns and still builds"] = rc == 0 and "unknown key 'paragrahps'" in out

# ── palette: accessible by construction ────────────────────────────────────────
pal = B.palette({"palette": {"dark": "#2b1d17", "accent": "#f1cf7d", "highlight": "#f1cf7d"}})
H = B._hex
checks["a light accent is darkened until white type on it reads (≥4.5)"] = B.contrast(H(pal["accent"]), (255, 255, 255)) >= 4.5 and pal["_changed"] == ["accent"]
checks["…and the accent reads on paper and cream"] = all(B.contrast(H(pal["accent"]), H(pal[k])) >= 4.5 for k in ("paper", "cream"))
checks["muted text reads on paper and cream"] = all(B.contrast(H(pal["mute"]), H(pal[k])) >= 4.5 for k in ("paper", "cream"))
checks["the highlight reads on the dark bands"] = B.contrast(H(pal["hi"]), H(pal["dark"])) >= 4.5
pal2 = B.palette({"palette": {"dark": "#6a7d90", "accent": "#a4512b"}})
checks["a 'dark' that is not dark is deepened until white type reads"] = B.contrast(H(pal2["dark"]), (255, 255, 255)) >= 10
s = copy.deepcopy(BASE); s["palette"]["accent"] = "#f1cf7d"
folder("lightaccent")
rc, out, html = run(s, "lightaccent")
checks["the darkening is said in a warning"] = rc == 0 and "accent was darkened" in out

# ── the image header parser ────────────────────────────────────────────────────
png(ROOT / "p.png", 640, 480); jpg(ROOT / "j.jpg", 1920, 1080)
(ROOT / "g.gif").write_bytes(b"GIF89a" + struct.pack("<HH", 320, 200) + bytes(10))
checks["sizes read from PNG / JPEG / GIF headers"] = (B.image_size(ROOT / "p.png"), B.image_size(ROOT / "j.jpg"), B.image_size(ROOT / "g.gif")) == ((640, 480), (1920, 1080), (320, 200))

# ── the call bar never doubles a call button ───────────────────────────────────
s = copy.deepcopy(BASE); s["cta"] = {"label": "Call now", "href": "tel:+15305550142"}
folder("telcta")
rc, out, html = run(s, "telcta")
checks["a tel: CTA is not followed by a second call button"] = rc == 0 and 'class="callbar cb1"' in html

# ── the 3D mark: placement, manners, the switch, whose logo it is (review of 2026-11-17) ──
folder("m-full")
rc, out, html = run(BASE, "m-full")
css = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
checks["the mark is out of the flow on a photo hero (a corner, absolute) and sized by width, so a clamped box keeps its ratio"] = (
    rc == 0 and ".hero.full>.mark3d,.hero.type.has3d .mark3d{position:absolute" in css and ".hero.framed figure .mark3d{position:absolute" in css
    and "width:min(var(--mw,100%),calc(var(--mh,80px) * var(--ar,1)))" in css and "height:auto" in css
    and bool(re.search(r'<header class="hero full has3d[^"]*">\s*<img[^>]*>\s*<div class="mark3d"', html)))
checks["a wide logo cannot widen the copy column (the mark is never inside it, and has no width of its own to insist on); a tall one cannot outgrow a type hero (capped by height)"] = (
    '<div class="copy"><div class="mark3d"' not in html and "height:clamp(" not in css.split(".mark3d{")[1].split("}")[0] and "--mh:min(62vh,520px)" in css)
checks["a hidden canvas is really hidden (display:none beats the block rule), and it is no tab stop until the mark is live"] = (
    ".mark3d>canvas[hidden]{display:none}" in css and '<canvas aria-hidden="true" hidden></canvas>' in html and "canvas.tabIndex=0" in html
    and "canvas.removeAttribute('tabindex')" in html)
checks["the loader hands back the mount's promise (a failed mount hides the canvas), asks for WebGL 2 only when about to load, and only while the hero is still near"] = (
    ".then(({mountLogo})=>mountLogo(canvas," in html and "})).catch(off)" in html and "const load=()=>{if(!webgl2())return;" in html
    and "idle(()=>{if(!near){busy=false;return}" in html and "location.hash?1200:0" in html
    and "canvas.getContext('webgl2',{" in html and "document.createElement('canvas')" not in html)
_rt = (pathlib.Path(B.__file__).parent / "logo3d" / "logo3d.js").read_text()
checks["the runtime mounts in steps (the page gets a turn between them), winds outlines so cut-outs get walls, and stays down once disposed"] = (
    "export async function mountLogo" in _rt and _rt.count("await pause()") >= 5 and "if (THREE.ShapeUtils.isClockWise(o)) o.reverse();" in _rt
    and "if (gone) return; ready = true;" in _rt and "queueMicrotask(() => { if (still() && drawn && !needsDraw) stop(); });" in _rt)

_stage = re.search(r'<div class="mark3d".*?</script></div>', html, re.S).group(0)
_data = json.loads(re.search(r'<script type="application/json">(.*?)</script>', _stage, re.S).group(1))
_vb = [float(x) for x in re.search(r'<svg viewBox="([^"]*)"', _stage).group(1).split()]
checks["one frame for both pictures: the flat mark's viewBox is the frame the runtime is handed, with room for the sway (the seal fills 86% of it)"] = (
    _data["frame"] == [_vb[2], _vb[3]] and _vb[0] == -_vb[2] / 2 and _vb[1] == -_vb[3] / 2
    and 0.84 < _data["h"] / _data["frame"][1] < 0.88 and abs(float(re.search(r"--ar:([\d.]+)", _stage).group(1)) - _vb[2] / _vb[3]) < 0.002)
checks["…and the frame is worked out as the runtime works it out: a 4:1 mark swings less and still gets its room"] = (
    B.mark_frame({"w": 10, "h": 2.5, "bevel": 0.04, "shapes": [{"d": 0.8}]})[1] > 2.5 * 1.2
    and abs(B.mark_frame({"w": 10, "h": 2.5, "bevel": 0.04, "shapes": [{"d": 0.8}]})[0] / B.mark_frame({"w": 10, "h": 2.5, "bevel": 0.04, "shapes": [{"d": 0.8}]})[1] - 4) < 0.001
    and "const SWAY = 0.42;" in _rt and "const NOD = [0.02, 0.12];" in _rt and "const FOV = 28;" in _rt and "(1.6 * mark.h)" in _rt)
checks["a round mark has a full hero's top corner on a desktop, only as large as the strip beside the widest headline (14ch in the headline's own face) and never under the 80 px that fits above the copy; the copy's own rules are untouched"] = (
    'class="hero full has3d m-corner"' in html and "@media(min-width:68.75em){" in css
    and "--mh:max(80px,min(clamp(120px,20vh,200px),calc(min(100vw - 48px,1132px) - 14ch - 40px)))" in css
    and ".hero.full.m-corner>.mark3d{top:14px;font-family:" in css and "calc(100% - 252px)" not in css
    and ".m-corner h1" not in css and ".m-corner p" not in css
    and "top:10px;--mw:min(calc(100% - 40px),360px)}" in css)
checks["…and the label keeps clear of it by the mark's own width (its ratio on the label, the same clamp as its height) and no more, so 200% text does not wrap a label that would have cleared it"] = (
    ".hero.full.m-corner .label{max-width:calc(100% - clamp(120px,20vh,200px) * var(--mar,1.1) - 24px)}" in css
    and '<div class="label" style="--mar:1.000">' in html and "calc(100% - 240px)" not in css)
checks["…and the corner mark is large only where the hero is 68.75rem wide (its own width, in the root font), so with 200% text it keeps the 80 px that fits above the copy and the label has nothing to keep clear of"] = (
    ".hero.full.m-corner{container-type:inline-size}" in css
    and "@container (min-width:68.75rem){.hero.full.m-corner .label{max-width:" in css
    and css.index("@media(min-width:68.75em){") < css.index("@container (min-width:68.75rem){") < css.index(".hero.full.m-corner>.mark3d{top:14px;"))
checks["a type-led hero is two columns only where there is room (its own width 63rem, 640 tall), asked of the hero in rem so an enlarged root font keeps one column; below that the wrap is not a grid, so the copy is laid out as it is without the mark"] = (
    ".hero.type.has3d{container-type:inline-size}" in css
    and "@media(min-height:40em){@container (min-width:63rem){.hero.type.has3d .wrap{display:grid;" in css
    and "@media(min-width:64em)" not in css
    and css.count(".hero.type.has3d .wrap{") == 1 and css.count(".hero.type.has3d h1{") == 1)
checks["below the desktop rule a full hero's mark lines up with the copy's left edge, however wide the screen; on a short screen a framed photo's mark sits on its top edge, not below the fold"] = (
    ".hero.full>.mark3d{left:max(20px,calc(50% - 570px))}" in css
    and css.index(".hero.full>.mark3d{left:max(") < css.index("@media(min-width:68.75em){.hero.full>.mark3d{left:auto;")
    and "@media(max-height:500px){.hero.framed figure .mark3d{bottom:auto;top:-18px}}" in css)
checks["on a desktop the framed photo's mark sits on the photo's TOP corner (on its bottom corner it hung half below the first screen on a third of the framed pages at 1280 and 1366)"] = (
    "@media(min-width:901px){.hero.framed figure .mark3d{left:auto;right:-18px;bottom:auto;top:-26px}}" in css
    and css.index("@media(min-width:901px){.hero.framed figure .mark3d") < css.index("@media(max-height:500px){.hero.framed figure .mark3d"))
checks["a seal that sits on a photo has a soft dark face behind it (steel and glass read faint on a pale photo); a type hero's seal, on its plain ground, has none"] = (
    '.hero.full>.mark3d[data-kind="seal"]:before,.hero.framed figure .mark3d[data-kind="seal"]:before{content:"";position:absolute;inset:1%;border-radius:50%;background:radial-gradient(' in css
    and "pointer-events:none" in css.split('.mark3d[data-kind="seal"]:before{', 1)[1].split("}", 1)[0]
    and ".hero.type.has3d .mark3d[data-kind" not in css)
checks["a device that cannot compile the shaders keeps its flat mark: the runtime never says ready over an empty canvas, and the page hides the canvas"] = (
    "renderer.debug.onShaderError = () => { broken = true; };" in _rt
    and _rt.index("if (broken) { fail(); return; }") < _rt.index("if (!drawn) { drawn = true;")
    and "typeof opts.onFail === 'function' ? opts.onFail : opts.onLost" in _rt          # a page built before onFail still gets its flat mark
    and "onReady(){live(true)},onLost(){live(false)},onFail:off}" in B.JS_MARK)
checks["the runtime holds still through the sway wherever the mark leans, keeps its glints in the frame, never leaves a compile poll behind and hands the context back clean"] = (
    "swayNeed(state.lookPitch, state.lookYaw)" in _rt and "for (const g of glintSpots)" in _rt and "if (gone || lost) return;" in _rt
    and "renderer.compileAsync" not in _rt and "renderer.state.reset();" in _rt and "dist = Math.max(dist, turned() * state.zoom);" in _rt
    and "throw new Error('logo3d: the mark has no size')" in _rt)
checks["a mark that loses the context while it has the focus hands the focus to its stage and takes it back; the canvas is hidden from a screen reader until live"] = (
    "stage.focus({preventScroll:true})" in html and "canvas.focus({preventScroll:true})" in html and "canvas.setAttribute('aria-hidden','true')" in html
    and "canvas.removeAttribute('aria-hidden')" in html)
checks["…and while the stage holds that focus it is an image with the mark's name (not the 3D one), and it gives back its tabindex, role and name once live again or left"] = (
    "stage.setAttribute('role','img');stage.setAttribute('aria-label',(stage.dataset.label||'').replace(/ in 3D\\..*$/,''))" in html
    and "const unhold=()=>{stage.removeEventListener('blur',unhold);stage.removeAttribute('tabindex');stage.removeAttribute('role');stage.removeAttribute('aria-label')};" in html
    and "held=false;unhold()}" in html and "stage.addEventListener('blur',unhold)" in html
    and re.sub(r" in 3D\..*$", "", "The Blue Oak Farm seal in 3D. Drag it, or use the arrow keys, to turn it.") == "The Blue Oak Farm seal")
checks["a context lost and given back while the mark is still being built only clears the lost flag: the build's own last step starts the compile, once the loop has all it reads"] = (
    "if (ready) wake(); else if (built) prepare();" in _rt and "if (ready) wake(); else prepare();" not in _rt
    and _rt.index("let drawn = false, running = false, onScreen = true, ready = false, lost = false, gone = false, built = false;")
    < _rt.index("on(canvas, 'webglcontextrestored'")
    and re.search(r"await pause\(\);\n  built = true;\n  prepare\(\);\n  return api;\n\}\s*$", _rt) is not None)
checks["a mark whose depth is not a finite, sane number, or whose outlines leave its own w/h box, is refused (the page keeps its flat mark)"] = (
    "throw new Error('logo3d: a depth the mark cannot be framed at')" in _rt
    and "if (s.d != null && (!fin(s.d) || s.d <= 0 || s.d > 4 * big))" in _rt
    and "throw new Error('logo3d: an outline lies outside the mark')" in _rt
    and "Math.abs(o[i]) > mark.w / 2 + slack || Math.abs(o[i + 1]) > mark.h / 2 + slack" in _rt
    and "throw new Error('logo3d: the outlines do not fill the mark')" in _rt
    and "Number(s.d) || 0.8" not in _rt)
checks["dispose() lets go of the studio's whole render target (framebuffer and depth buffer too), and can let the context go; the buffer follows a change of pixel ratio"] = (
    "const env = pmrem.fromScene(room, 0.03);" in _rt and "scene.environment = studio.texture;" in _rt
    and "undo.push(() => { if (studio) studio.dispose(); });" in _rt and "if (how && how.releaseContext)" in _rt
    and "ext.loseContext()" in _rt and "fromScene(room, 0.03).texture" not in _rt
    and "window.matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`)" in _rt
    and "const onRatio = () => { watchRatio(); resize(); };" in _rt and "if ((window.devicePixelRatio || 1) !== sizedFor) resize();" in _rt)

# One frame for the flat stand-in and the 3D mark, measured in the browser (Chromium, SwiftShader) on these marks:
# the runtime's rest distance with no frame handed (its frameNeed) and with the frame mark_frame() wrote, on
# canvases of 160x160, 80x80, 72x160 and 312x80, steel and matte alike. Python reproduces them to 1e-7.
def _rect(x0, y0, x1, y1):
    return [x0, y0, x1, y0, x1, y1, x0, y1]


def _ring(r, n=48):
    return [round(v, 4) for i in range(n) for v in (r * B.math.cos(2 * B.math.pi * i / n), r * B.math.sin(2 * B.math.pi * i / n))]


_PIN = {
    "disc": {"w": 8.6, "h": 8.6, "bevel": 0.035, "shapes": [{"o": _ring(4.3), "h": [_ring(3.6)], "d": 0.9}, {"o": _ring(2.4), "d": 0.55}]},
    "tall": {"w": 2.88, "h": 6.4, "bevel": 0.04, "shapes": [{"o": _rect(-1.44, -3.2, -0.2, 3.2), "d": 0.54}, {"o": _rect(0.2, -3.2, 1.44, 3.2), "d": 0.54}]},
    "wide": {"w": 10, "h": 2.5, "bevel": 0.04, "shapes": [{"o": _rect(-5 + i * 1.25 + 0.12, -1.25, -5 + i * 1.25 + 1.13, 1.25), "d": 0.85} for i in range(8)]},
}
# (mark, canvas w, h, rest with no frame, rest with the frame) as the browser measured them
_MEASURED = [("disc", 160, 160, 20.849369, 20.881535), ("disc", 80, 80, 21.353274, 21.419207), ("disc", 72, 160, 41.79977, 47.322345),
             ("tall", 72, 160, 18.035386, 18.058521), ("tall", 160, 160, 14.877558, 17.501138),
             ("wide", 312, 80, 7.819218, 7.859721), ("wide", 80, 80, 22.822405, 30.163674)]


def _pinned():
    if not hasattr(B, "frame_need"):
        return False
    frames = {k: B.mark_frame(m) for k, m in _PIN.items()}
    if frames != {"disc": (9.9336, 9.9336), "tall": (3.7699, 8.3776), "wide": (14.0879, 3.522)}:
        return False
    for name, cw, ch, bare, framed in _MEASURED:
        tx, ty = B._TAN * cw / ch * max(0.5, 1 - 4 / cw), B._TAN * max(0.5, 1 - 4 / ch)
        need, deepest = B.frame_need(_PIN[name], tx, ty)
        fw, fh = frames[name]
        if abs(need / bare - 1) > 1e-6 or abs((max(fh / 2 / ty, fw / 2 / tx) + deepest / 2) / framed - 1) > 1e-6:
            return False
    return True


checks["one frame, the same in mark_frame() and the runtime (sway, a fifth of the lean, glints whatever the material, the bevel cut in, 2 px each side): the browser's numbers, pinned"] = (
    _pinned() and (B._SWAY, B._NOD, B._LOOK, B._LEAN, B._ROOM) == (0.42, (0.02, 0.12), (0.35, 0.25), 0.2, 1.0)
    and "const LOOK = [0.35, 0.25];" in _rt and "const LEAN = 0.2;" in _rt and "const ROOM = 1;" in _rt and "const PAD = 2;" in _rt
    and "bevelOffset: -bevel," in _rt and "const half = { w: mark.w / 2, h: mark.h / 2, d: deepest / 2 + bevel * 1.4 };" in _rt
    and ".mark3d>svg{inset:2px;width:calc(100% - 4px);height:calc(100% - 4px);" in css)
checks["the mark leans toward the pointer only as far as that frame holds, so its size never follows the pointer (the camera stands at rest wherever it is)"] = (
    "const fitDistance = () => Math.max(rest, still() ? 0 : swayNeed(state.lookPitch, state.lookYaw), turned());" in _rt
    and "if (swayNeed(pitch, yaw) <= rest) return [pitch, yaw];" in _rt and "asked.yaw = THREE.MathUtils.clamp(nx, -0.5, 0.5) * 2 * LOOK[0] * wide;" in _rt
    and "state.wantLookYaw = THREE.MathUtils.clamp(nx" not in _rt and "room = 1 + Math.max(0.02, 3 / Math.min(w, h));" not in _rt)

import lib.config as _C
_keep = _C.CFG
def _sw(cfg):
    _C.CFG = cfg
    try:
        return B.mark3d_switch()
    finally:
        _C.CFG = _keep
class _Boom:
    def get(self, *a):
        raise RuntimeError("unreadable")
checks["the switch: true or left out is on; false is off; a quoted \"false\", an empty value, a list or an unreadable config is OFF, with the reason"] = (
    _sw({"demo_build": {"mark3d": True}}) == (True, "") and _sw({}) == (True, "") and _sw({"demo_build": {"mark3d_logo": False}}) == (True, "")
    and _sw({"demo_build": {"mark3d": False}}) == (False, "demo_build.mark3d: false")
    and _sw({"demo_build": {"mark3d": "false"}})[0] is False and "not true or false" in _sw({"demo_build": {"mark3d": "false"}})[1]
    and _sw({"demo_build": {"mark3d": None}})[0] is False and _sw({"demo_build": [1]})[0] is False
    and _sw(_Boom()) == (False, "agents/config.yaml is not a set of sections"))

# L14: what looks like a failed attempt to switch it is OFF, never silently on
def _file_sw(text):
    f = ROOT / "switch.yaml"
    f.write_text(text)
    keep_path, keep_cfg = _C.PATH, _C.CFG
    _C.PATH = f
    try:
        _C.CFG = yaml.safe_load(text) or {}
        return (*B.mark3d_switch(), _real_logo_switch())
    finally:
        _C.PATH, _C.CFG = keep_path, keep_cfg
import yaml
checks["the switch: a key the section does not have (mark_3d: false) is OFF and names the key — a typo never leaves the mark on"] = (
    _file_sw("demo_build:\n  mark_3d: false\n")[0] is False and "'mark_3d'" in _file_sw("demo_build:\n  mark_3d: false\n")[1]
    and _sw({"demo_build": {"mark3d": True, "mark3D_logo": True}})[0] is False)
checks["the switch: the section or a key written twice (YAML keeps only the last), an empty section and an empty file are OFF, logo too"] = (
    _file_sw("demo_build:\n  mark3d: false\nother: 1\ndemo_build:\n  mark3d_logo: true\n")[::2] == (False, False)
    and "twice" in _file_sw("demo_build:\n  mark3d: false\nother: 1\ndemo_build:\n  mark3d_logo: true\n")[1]
    and _file_sw("demo_build:\n  mark3d: false\n  mark3d: true\n")[::2] == (False, False)
    and _file_sw("demo_build:\n")[::2] == (False, False) and _file_sw("")[::2] == (False, False) and _file_sw("- a\n- b\n")[::2] == (False, False)
    and _file_sw("demo_build:\n  mark3d: true\n  mark3d_logo: true\n") == (True, "", True)
    and _file_sw("other: 1\n") == (True, "", False) and _file_sw("demo_build:\n  mark3d: false\n  mark3d_logo: true\n")[::2] == (False, False))

_real_cfg = (pathlib.Path(B.__file__).resolve().parent / "config.yaml").read_text()
checks["the switch: a duplicate hidden in quotes, in braces, behind `? key` or a merge (<<) is seen for what it is — their own logo never comes on that way"] = (
    _file_sw('demo_build:\n  mark3d: true\n  mark3d_logo: false\n  "mark3d_logo": true\n')[::2] == (False, False)
    and _file_sw("demo_build: {mark3d_logo: false, mark3d: true, mark3d_logo: true}\n")[::2] == (False, False)
    and _file_sw("demo_build:\n  mark3d: true\n  mark3d_logo: false\n  ? mark3d_logo\n  : true\n")[::2] == (False, False)
    and _file_sw("base: &d\n  mark3d_logo: true\ndemo_build:\n  <<: *d\n  mark3d: true\n")[::2] == (False, False)
    and _file_sw("base: &d\n  mark3d: true\n  mark3d_logo: true\ndemo_build: *d\n")[::2] == (False, False)
    and _file_sw("demo_build:\n  mark3d: true\n  mark3d_logo: !!bool \"true\"\n")[::2] == (False, False)
    and _file_sw("demo_build:\n  mark3d: true\n  mark3d_logo: false\n_n: [&d demo_build]\n*d : {mark3d: true, mark3d_logo: true}\n")[::2] == (False, False)
    and _file_sw("demo_build:\n  mark3d: true\n  mark3d_logo:     # off for now\n    true\n")[::2] == (False, False)
    and _file_sw("demo_build:\n  mark3d: true\n  mark3d_logo: true\n") == (True, "", True))
checks["…and an unrelated edit never switches the mark off: another section with its own mark3d key, a comment, the real config with a section added"] = (
    _file_sw("demo_build:\n  mark3d: true\nreport:\n  mark3d: true   # show the mark line\n") == (True, "", False)
    and _file_sw("# demo_build:\n#   mark3d: false\ndemo_build:\n  mark3d: true  # mark3d_logo: true\n") == (True, "", False)
    and _file_sw(_real_cfg + "\nreport:\n  mark3d: true\n  mark3d_logo: true\n") == (True, "", False)
    and _file_sw(_real_cfg) == (True, "", False))
checks["…but `mark3d: false` in the wrong place is a switch somebody meant to throw: OFF with the place named (it left the seal on without a word)"] = (
    all(_file_sw(t)[0] is False and "outside the demo_build section" in _file_sw(t)[1] and _file_sw(t)[2] is False for t in (
        "client_sites:\n  enabled: true\n  demo_build:\n    mark3d: false\n",                 # the section indented under the one above
        "demo_build:\n  mark3d: true\ndemo_deploy:\n  mark3d: false\n",                        # under another section
        "mark3d: false\ndemo_build:\n  mark3d: true\n",                                         # at the top level
        "Demo_build:\n  mark3d: false\n", "demo_build:\n  mark3d: true\nreport:\n  Mark_3D: off\n",
        _real_cfg + "\nreport:\n  mark3d: false\n"))
    and "client_sites.demo_build.mark3d" in _file_sw("client_sites:\n  enabled: true\n  demo_build:\n    mark3d: false\n")[1]
    and _file_sw("demo_build:\n  mark3d: true\nreport:\n  mark3d_logo: true\n") == (True, "", False)
    and _file_sw("demo_build:\n  mark3d: false\n")[1] == "demo_build.mark3d: false")

_on = B.mark3d_on
B.mark3d_on = lambda: False
s = copy.deepcopy(BASE); s["hero"]["mark"] = {"logo": "notes/logo.svg", "material": "chrome"}
folder("m-off")
rc, out, html = run(s, "m-off")
checks["switched off: no mark; what is wrong with hero.mark is a warning, never a refusal; the build says the mark is off and that the logo asked for is dropped"] = (
    rc == 0 and "data-mark3d" not in html and "WARN: hero.mark.material 'chrome'" in out and "does not exist" in out
    and "MARK 3D off (" in out and "say nothing about a 3D logo" in out and "the spec asks for their logo in 3D" in out)
(ROOT / "m-off" / "index.html").write_text('<div class="mark3d" data-mark3d="3d/logo3d.js"></div>')
rc, out, html = run(BASE, "m-off")
checks["…and a rebuild that drops a mark the page had says so"] = rc == 0 and "data-mark3d" not in html and "this build drops it" in out
B.mark3d_on = _on

s = copy.deepcopy(BASE); s["hero"]["mark"] = False
folder("m-none")
rc, out, html = run(s, "m-none")
checks['"mark": false: no mark, and the build says so (MARK 3D none)'] = rc == 0 and "data-mark3d" not in html and "MARK 3D none" in out
s["hero"]["mark"] = {"off": "false"}
rc, out, html = run(s, "m-none")
checks['"off": "false" (a string) is refused — only true or false'] = rc == 2 and "hero.mark.off 'false': true or false" in out
s["hero"]["mark"] = {"color": "red"}
rc, out, html = run(s, "m-none")
checks["a colour name is refused: #rrggbb only"] = rc == 2 and "hero.mark.color 'red': a colour as #rrggbb" in out
s["hero"]["mark"] = {"initials": "!!!"}
rc, out, html = run(s, "m-none")
checks["initials that set no letter fall back to the name's own, with a warning that says why"] = (
    rc == 0 and "MARK 3D seal BOF" in out and "hero.mark.initials '!!!' cannot be set" in out)
s["hero"]["mark"] = {"initials": "ABCDEFG"}
rc, out, html = run(s, "m-none")
checks["initials cut to three are said so"] = rc == 0 and "MARK 3D seal ABC" in out and "was set as 'ABC'" in out
s["hero"]["mark"] = {"initials": "éé"}
rc, out, html = run(s, "m-none")
checks["accented initials are folded without a false warning"] = rc == 0 and "MARK 3D seal EE" in out and "was set as" not in out
_typed = []
for _v in (0, True, ["A"], 12):
    s["hero"]["mark"] = {"initials": _v}
    rc, out, html = run(s, "m-none")
    _typed.append(rc == 0 and "MARK 3D seal BOF" in out and "1–3 letters in quotes" in out)
checks["initials that are not text (0, true, a list, 12) are never coerced into letters: a warning, and the name's own"] = all(_typed)

LOGO_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 150"><path fill="#2f6b3a" d="M10 10 h120 v130 h-120 z"/>'
            '<path fill="#7a4a22" d="M165 40 h80 v70 h-80 z"/></svg>')
def logo_folder(name, page=SITE + "/", seen="header", salt=""):
    d = folder(name)
    (d / "notes").mkdir()
    (d / "notes/logo.svg").write_text(LOGO_SVG.replace("</svg>", f"<!-- {name}{salt} --></svg>"))
    PS.record(d / "notes", "logo.svg", SITE + "/assets/logo.svg", page, extra={"seen": seen} if seen else None)
    return d
sl = copy.deepcopy(BASE); sl["hero"]["mark"] = {"logo": "notes/logo.svg"}
logo_folder("lg-own")
rc, out, html = run(sl, "lg-own")
checks["their logo, from the header of their own site: it is the mark, and the MARK line says what was checked"] = (
    rc == 0 and 'data-kind="logo"' in html and f"MARK 3D their logo (notes/logo.svg, from the header of {SITE}/ [own-site])" in out)
logo_folder("lg-badge", seen="")
rc, out, html = run(sl, "lg-badge")
checks["a logo with no record of being in their header is not shown as theirs: a warning and the seal"] = (
    rc == 0 and 'data-kind="seal"' in html and "has no record of where on blueoakfarm.com it was" in out and "MARK 3D seal" in out)
logo_folder("lg-hdr", seen="header")
rc, out, html = run(sl, "lg-hdr")
checks["…while one fetch_images.py saw in the header passes the same rail"] = rc == 0 and 'data-kind="logo"' in html
_lg = B.mark3d_logo_on
B.mark3d_logo_on = lambda: False
rc, out, html = run(sl, "lg-own")
B.mark3d_logo_on = _lg
checks["their own logo has its own switch: off, a logo that passes every rail is still not the mark — the seal, a warning, and no 'their logo' line"] = (
    rc == 0 and 'data-kind="seal"' in html and "their own logo in 3D is switched off for now (demo_build.mark3d_logo)" in out
    and "MARK 3D seal" in out and "MARK 3D their logo" not in out)
def _lsw(cfg):
    _C.CFG = cfg
    try:
        return _real_logo_switch()
    finally:
        _C.CFG = _keep
checks["…and only a plain true turns it on (left out, \"true\" in quotes, a missing section, an unreadable config: off)"] = (
    _lsw({"demo_build": {"mark3d_logo": True}}) is True and _lsw({"demo_build": {"mark3d_logo": "true"}}) is False
    and _lsw({"demo_build": {}}) is False and _lsw({}) is False and _lsw({"demo_build": None}) is False and _lsw(_Boom()) is False)
sy = copy.deepcopy(sl); sy["listings"] = ["https://www.yelp.com/biz/blue-oak-farm-placerville"]
logo_folder("lg-yelp", page="https://www.yelp.com/biz/blue-oak-farm-placerville")
rc, out, html = run(sy, "lg-yelp")
checks["a logo that was on their Yelp page, not their own website, is never called their logo: a warning and the seal"] = (
    rc == 0 and 'data-kind="seal"' in html and "was on yelp.com [own-social], not on their own website" in out)
d_twin = logo_folder("lg-twin")
(d_twin / "notes/logo.svg").write_bytes((ROOT / "lg-own" / "notes/logo.svg").read_bytes())
PS.record(d_twin / "notes", "logo.svg", SITE + "/assets/logo.svg", SITE + "/", extra={"seen": "header"})
rc, out, html = run(sl, "lg-twin")
checks["the same logo file in two client folders is another business's logo: a warning and the seal"] = (
    rc == 0 and 'data-kind="seal"' in html and "is the same file as lg-own/notes/logo.svg" in out)
import os as _os
_cwd = _os.getcwd()
_os.chdir(ROOT)
try:
    (ROOT / "lg-twin" / "demo.json").write_text(json.dumps(sl))
    _o = io.StringIO(); _argv = sys.argv; sys.argv = ["build_demo.py", "lg-twin/demo.json"]
    try:
        with contextlib.redirect_stdout(_o):
            rc = B.main()
    finally:
        sys.argv = _argv
    out = _o.getvalue()
finally:
    _os.chdir(_cwd)
checks["…and the same when the spec is given by a relative path, as the help shows it (it raised ValueError)"] = (
    rc == 0 and "is the same file as lg-own/notes/logo.svg" in out and "MARK 3D seal" in out)
d_w = logo_folder("lg-wide")
(d_w / "notes/logo.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 100">'
                                    + "".join(f'<rect fill="#2f6b3a" x="{i * 60}" y="0" width="45" height="100"/>' for i in range(15)) + "</svg>")
PS.record(d_w / "notes", "logo.svg", SITE + "/assets/logo.svg", SITE + "/", extra={"seen": "header"})
rc, out, html = run(sl, "lg-wide")
checks["a wordmark of 9:1 is too wide to be read in the hero on a phone (9–16 px tall, measured): a warning and the seal"] = (
    rc == 0 and 'data-kind="seal"' in html and "is 9:1 — too wide to be read" in out and "seal with their initials is used instead" in out
    and "MARK 3D seal" in out and "MARK 3D their logo" not in out)
d_w4 = logo_folder("lg-wide4")
(d_w4 / "notes/logo.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 100">'
                                     + "".join(f'<rect fill="#2f6b3a" x="{i * 60}" y="0" width="45" height="100"/>' for i in range(7)) + "</svg>")
PS.record(d_w4 / "notes", "logo.svg", SITE + "/assets/logo.svg", SITE + "/", extra={"seen": "header"})
rc, out, html = run(sl, "lg-wide4")
checks["…a 4:1 wordmark is their logo, in the padding above the copy (no corner)"] = (
    rc == 0 and 'data-kind="logo"' in html and 'class="hero full has3d"' in html and "m-corner" not in html.split("<style>")[0] + html.split("</style>")[1])
_fs = B.M3.from_svg
def _boom(path):
    raise RecursionError("too deep")
B.M3.from_svg = _boom
logo_folder("lg-crash")
rc, out, html = run(sl, "lg-crash")
B.M3.from_svg = _fs
checks["nothing the mark's code can throw stops a build: an unexpected error reading the logo is a warning and the seal"] = (
    rc == 0 and 'data-kind="seal"' in html and "it could not be read (RecursionError)" in out)

_P = SITE + "/visit/"
_U = SITE + "/wp-content/uploads/logo.svg"
checks["where a file is on their page: the header, the nav, a link home, elsewhere (a footer badge), or nowhere"] = (
    PS.where_on_page('<header><a href="/"><img src="/wp-content/uploads/logo.svg?v=3"></a></header>', _U, _P) == "header"
    and PS.where_on_page('<div class="site-header"><p>x<a href="/"><img data-src="//www.blueoakfarm.com/wp-content/uploads/logo.svg"></a></div>', _U, _P) == "header"
    and PS.where_on_page('<nav><ul><li><a href="/"><img srcset="/wp-content/uploads/logo.svg 1x, /a.png 2x"></a></nav>', _U, _P) == "nav"
    and PS.where_on_page('<div><a href="https://blueoakfarm.com/"><img src="../wp-content/uploads/logo.svg"></a></div>', _U, _P) == "home-link"
    and PS.where_on_page('<header><img src="/other.svg"></header><footer><img src="/wp-content/uploads/logo.svg"></footer>', _U, _P) == "elsewhere"
    and PS.where_on_page('<footer><div class="subheader-badges"><img src="/wp-content/uploads/logo.svg"></div></footer>', _U, _P) == "elsewhere"
    and PS.where_on_page('<header><img src="https://cdn.partner.com/wp-content/uploads/logo.svg"></header>', _U, _P) == ""
    and PS.where_on_page('<header></header><p>nothing</p>', _U, _P) == "")

ok = True
for k, v in checks.items():
    print("PASS" if v else "FAIL", k)
    ok &= bool(v)
shutil.rmtree(ROOT, ignore_errors=True)
sys.exit(0 if ok else 1)
