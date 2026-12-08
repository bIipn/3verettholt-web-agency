"""Where every demo photo came from. The rule (the owner, 2026-10-28): a demo shows
only photos the business already has on the internet — their site, their own
Facebook / Instagram / Google / Yelp listing, a directory page about them —
never a stand-in from anywhere else ("cheese and wine for an electrical
company" was a builder test that borrowed a dairy's photos; it never shipped,
and now it could not build).

fetch_images.py writes one record per downloaded file into SOURCES.json beside
it: the image URL, the page of theirs it was on, sha256 and pixel size.
build_demo.py reads the records back and refuses a photo with no record, a
file that changed since (other than a recorded resize), a photo another
client's folder already has, a stock / AI / image-search source, or a page
that is not theirs. SOURCES.json is never deployed: deploy_demo.sh publishes
html and images only.
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

SOURCES = "SOURCES.json"
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
# stock libraries, AI image generators, image search and re-pinning sites: never
# the business's own picture, whatever it shows
NOT_THEIRS = re.compile(
    r"unsplash|pexels|pixabay|shutterstock|istock|gettyimages|stock\.adobe|adobestock|depositphotos|dreamstime|"
    r"123rf|freepik|stocksy|alamy|\bcanva\.com|rawpixel|vecteezy|stocksnap|burst\.shopify|picsum|placehold|"
    r"placekitten|lorempixel|dummyimage|midjourney|\bopenai\b|oaidalle|oaiusercontent|\bdall-?e\b|lexica\.art|"
    r"craiyon|stablediffusion|leonardo\.ai|ideogram|firefly\.adobe|pinterest|pinimg|(?<![\w-])images\.google\.|"
    r"(?<![\w-])google\.[a-z.]+/imgres|(?<![\w-])bing\.com/images|wikimedia|wikipedia", re.I)
# (the three search hosts are whole host names: "bing.com/images" unanchored was also gerrskofuhplumbing.com/images/,
# so a plumber's own photos were turned down as stock — fourth check, 2026-11-17)
# hosts many businesses share: a page there is theirs by its path, never by the host
SHARED = {"facebook.com", "m.facebook.com", "fb.com", "instagram.com", "google.com", "maps.google.com", "goo.gl",
          "g.page", "maps.app.goo.gl", "yelp.com", "m.yelp.com", "linktr.ee", "tiktok.com", "x.com", "twitter.com",
          "youtube.com", "linkedin.com", "nextdoor.com", "tripadvisor.com", "etsy.com", "sites.google.com"}
GENERIC = {"the", "and", "of", "a", "an", "llc", "inc", "co", "company", "corp", "corporation", "ltd", "pllc",
           "pc", "lp", "llp"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_of(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def image_size(path: Path):
    """(width, height) from the file header — no PIL on the box. None if unreadable."""
    try:
        data = Path(path).read_bytes()
    except Exception:
        return None
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
            return struct.unpack(">II", data[16:24])
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", data[6:10])
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            kind = data[12:16]
            if kind == b"VP8 " and len(data) >= 30:
                w, h = struct.unpack("<HH", data[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if kind == b"VP8L" and len(data) >= 25:
                b = data[21:25]
                return 1 + (((b[1] & 0x3F) << 8) | b[0]), 1 + (((b[3] & 0xF) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
            if kind == b"VP8X" and len(data) >= 30:
                return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
            return None
        if data[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                m = data[i + 1]
                if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                    i += 2
                    continue
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return w, h
                i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    except Exception:
        return None
    return None


# ── the records ───────────────────────────────────────────────────────────────
def load(folder: Path) -> dict:
    try:
        d = json.loads((Path(folder) / SOURCES).read_text())
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save(folder: Path, recs: dict) -> None:
    (Path(folder) / SOURCES).write_text(json.dumps(recs, indent=2, sort_keys=True) + "\n")


def record(folder: Path, name: str, url: str, page: str, final: str = "", extra: dict | None = None) -> dict:
    """Write (or replace) the record for one downloaded file. extra: what else the download established
    (a logo's {"seen": "header"} — where on their page the file was)."""
    f = Path(folder) / name
    size = image_size(f)
    rec = {"url": url, "page": page, "sha256": sha256_of(f), "fetched": _now()}
    if extra:
        rec.update({k: v for k, v in extra.items() if k not in rec})
    if final and final != url:
        rec["final"] = final
    if size:
        rec["size"] = list(size)
    recs = load(folder)
    recs[name] = rec
    _save(folder, recs)
    return rec


def resized(path: Path) -> tuple[bool, str]:
    """After shrinking a downloaded photo in place: keep its record, if it is
    still the same picture (the same proportions as the one downloaded)."""
    path = Path(path)
    recs = load(path.parent)
    rec = recs.get(path.name)
    if not rec:
        return False, f"{path.name} has no source record — download it with fetch_images.py --page <their page>"
    new = image_size(path)
    if not new or not new[0] or not new[1]:
        return False, f"{path.name} is not a readable image"
    old = rec.get("size")
    if old and old[0] and old[1]:
        r0, r1 = old[0] / old[1], new[0] / new[1]
        if abs(r1 - r0) > 0.02 * r0:
            return False, (f"{path.name} is {new[0]}×{new[1]}, not a resize of the {old[0]}×{old[1]} photo downloaded "
                           f"from {rec.get('page')} — a different photo needs its own download")
    rec.update(sha256=sha256_of(path), size=list(new), resized=_now())
    recs[path.name] = rec
    _save(path.parent, recs)
    return True, f"{path.name}: source kept ({rec.get('page')}), now {new[0]}×{new[1]}"


# ── whose page is it ──────────────────────────────────────────────────────────
def host(u: str) -> str:
    try:
        h = (urlsplit(u if "//" in (u or "") else "https://" + (u or "")).hostname or "").lower()
    except Exception:
        return ""
    return h[4:] if h.startswith("www.") else h


def _bare(u: str) -> str:
    """A URL without scheme, www. and trailing slash — for prefix comparisons."""
    u = re.sub(r"^[a-z][a-z0-9+.-]*://", "", (u or "").strip().lower())
    u = u[4:] if u.startswith("www.") else u
    return u.rstrip("/")


def _under(page: str, base: str) -> bool:
    p, b = _bare(page), _bare(base)
    return bool(b) and (p == b or any(p.startswith(b + c) for c in "/?&#"))


def name_keys(name: str) -> list[str]:
    """What their name looks like inside a URL: 'Juniper Ridge Farms' →
    ['juniperridgefarms', 'juniperridge']. Too short to tell anyone apart → []."""
    s = re.sub(r"['’`]", "", (name or "").lower()).replace("&", " and ")
    words = [w for w in re.findall(r"[a-z0-9]+", s) if w not in GENERIC]
    keys = ["".join(words), "".join(words[:2])] if words else []
    return [k for k in dict.fromkeys(keys) if len(k) >= 6]


def page_is_theirs(page: str, name: str, website: str = "", listings=()) -> tuple[bool, str]:
    """(theirs?, why). Theirs = on their website, under one of their listed
    pages, or a page with their name in its address (facebook.com/BlueOakFarm,
    yelp.com/biz/blue-oak-farm-placerville, a Google Maps place)."""
    if not page:
        return False, "no page recorded"
    if NOT_THEIRS.search(page):
        return False, f"{host(page)} is a stock / AI / image-search source, never theirs"
    if website:
        site = host(website)
        if site in SHARED:
            if _under(page, website):
                return True, "their page"
        elif site and (host(page) == site or host(page).endswith("." + site)):
            return True, "their website"
    for li in listings or ():
        if _under(page, str(li)):
            return True, "one of their listings"
    addr = re.sub(r"[^a-z0-9]", "", unquote(page.split("://", 1)[-1]).lower())
    if any(k in addr for k in name_keys(name)):
        return True, "a page with their name in its address"
    return False, "neither their website nor a page with their name in its address"


def provenance(page: str, website: str = "") -> str:
    """Where a photo's page sits relative to the business: 'own-site' (their website, or a web.archive.org
    snapshot of it), 'own-social' (their page on a shared host — Facebook, Google, Yelp…), 'third-party'
    (someone else's page about them: a tourism board, a state directory, a chamber roster), '' for no page.
    All three pass page_is_theirs — a directory's photo of them is still a photo of THEM — but the email must
    say which it was: 92% of a 2026-11-08 sample were tourism-board photos described as "your own photos"."""
    if not page:
        return ""
    m = re.search(r"web\.archive\.org/web/\d+[a-z_]*/(.*)$", page)
    p = m.group(1) if m else page
    h = host(p)
    site = host(website) if website else ""
    if site and site not in SHARED and (h == site or h.endswith("." + site)):
        return "own-site"
    if site and site in SHARED and _under(p, website):
        return "own-social"
    if h in SHARED or any(h.endswith("." + x) for x in SHARED):
        return "own-social"
    return "third-party"


def page_classes(folder: Path, html: str, website: str = "") -> dict[str, str]:
    """{image file: provenance} for every recorded photo the built page references."""
    out: dict[str, str] = {}
    for name, rec in load(Path(folder) / "img").items():
        if name in (html or ""):
            out[name] = provenance(str(rec.get("page") or ""), website)
    return out


# What names the SITE's header: whole class / id names only. 'entry-header', 'card-header', 'widget-header',
# 'page-header', 'footer-header-badges' and 'brand-logos' hold the word and are none of them the header of the site.
_HEADERISH = re.compile(r"(?:site[-_]?|main[-_]?)?header(?:[-_][\w-]*)?|masthead|navbar(?:[-_][\w-]*)?|nav-bar|dmheader\w*"
                        r"|site[-_](?:branding|logo|title)|shopify-section-header|elementor-location-header", re.I)
_FOOTERISH = re.compile(r"(?:[\w-]*[-_])?footer(?:[-_][\w-]*)?|colophon", re.I)
# A strip of other people's marks, wherever it sits (sponsors in the header, cards in the top bar): a class or id
# with one of these as a whole part of its name ('header-badges', 'partner_logos') — never a longer word that
# merely holds one ('elementor-widget-image' is no strip, and neither is a wrapper named for an announcement bar).
_STRIP_PARTS = frozenset("sponsor sponsors sponsored partner partners badge badges payment payments affiliate affiliates "
                         "affiliations accredited accreditation accreditations award awards testimonial testimonials client "
                         "clients social socials brands carousel slider gallery promo certification certifications "
                         "membership memberships associations".split())
# A file name or alt text that names somebody else's mark, a payment or review brand, or the stock logo a theme
# ships with — whole words only ("Angie's Diner" is not Angi, "Pinstripe" is not Stripe).
_NOT_THEIRS_WORDS = frozenset("sponsor sponsors partner partners badge payment accredited award awards visa mastercard amex paypal "
                              "stripe google facebook instagram twitter youtube tiktok yelp tripadvisor angi bbb nextdoor linkedin "
                              "pinterest member certified usda veteran chamber astra divi elementor oceanwp generatepress kadence "
                              "avada storefront wordpress woocommerce shopify wix squarespace weebly godaddy webflow placeholder "
                              "sample demo default logoipsum".split())
_NOT_THEIRS_RUN = ("shoppay", "applepay", "googlepay", "yourlogo", "logoipsum")
_URL_ATTRS = ("src", "data-src", "data-lazy-src", "data-original", "data-srcset", "data-lazy-srcset", "srcset", "data",
              "href", "xlink:href")
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr", "use", "image"}
_OWN_SECTION = {"article", "section", "main", "aside", "footer"}     # a <header> inside one of these heads THAT, not the site
_PICTURE = re.compile(r"\.(?:svg|svgz|png|jpe?g|gif|webp|avif|ico|bmp)$", re.I)
_SUFFIXES = frozenset("com net org co biz info us uk ca au io app site shop store online co.uk org.uk com.au net.au co.nz com.mx "
                      "square.site business.site wixsite.com squarespace.com myshopify.com weebly.com godaddysites.com "
                      "wordpress.com blogspot.com webflow.io github.io".split())
_TRACKING = re.compile(r"^(?:utm_\w+|gclid|fbclid|msclkid|ref|source)$", re.I)


def _bare_host(h: str) -> str:
    h = (h or "").lower().rstrip(".")
    return h[4:] if h.startswith("www.") else h


def _site_host(site_url: str) -> str:
    """The host of a website as given in a spec ('' when it names no site of anybody's: a bare suffix, a builder's own domain)."""
    from urllib.parse import urlsplit
    try:
        h = _bare_host(urlsplit(site_url if "://" in (site_url or "") else "https://" + (site_url or "")).hostname or "")
    except ValueError:
        return ""
    return h if "." in h and h not in _SUFFIXES else ""


def upload_account(url: str):
    """Where a site builder keeps what ITS CUSTOMERS upload, the address names the customer: the part of it that
    does (host + the leading path), '' for any other host, and None for a file on such a host that belongs to
    nobody's store (the builder's stock art, a parking page's picture). (The builder's OWN artwork lives
    elsewhere — assets.squarespace.com, static.parastorage.com — and is no upload at all.)"""
    from urllib.parse import urlsplit, unquote
    try:
        u = urlsplit(url)
    except ValueError:
        return ""
    h, seg = _bare_host(u.hostname or ""), [x for x in unquote(u.path).split("/") if x]

    def lead(n, must=None):
        return f"{h}/" + "/".join(seg[:n]) + "/" if len(seg) > n and (must is None or seg[:len(must)] == must) else None

    if h.endswith(".files.wordpress.com"):
        return h + "/"
    if re.fullmatch(r"i[0-3]\.wp\.com", h):                         # Photon: a proxy of ANY site's file, named in the path
        return f"wp.com/{_bare_host(seg[0])}/" if len(seg) > 1 and "." in seg[0] else None
    if h == "cdn.shopify.com":                                      # /s/files/1/0262/4071/2726/…: every number names the shop
        n = 2 + sum(1 for _ in __import__("itertools").takewhile(str.isdigit, seg[2:])) if seg[:2] == ["s", "files"] else 0
        return lead(n) if n >= 4 else None
    if h == "res.cloudinary.com":
        return lead(1)
    if h == "images.squarespace-cdn.com":
        return lead(3, ["content"])
    if h == "static1.squarespace.com":
        return lead(2, ["static"])
    if h == "static.wixstatic.com":
        who = seg[1].split("_", 1)[0] if len(seg) > 1 and seg[0] in ("media", "shapes") and "_" in seg[1] else ""
        return f"{h}/{who}_" if who and who not in ("11062b", "nsplsh") else None       # 11062b / nsplsh: Wix's stock library
    if h in ("img1.wsimg.com", "nebula.wsimg.com"):
        return lead(3, ["isteam", "ip"])
    if h in ("cdn.prod.website-files.com", "assets.website-files.com", "uploads-ssl.webflow.com", "irp.cdn-website.com",
             "lirp.cdn-website.com", "cdn11.bigcommerce.com"):
        return lead(1)
    return ""


def on_their_host(file_url: str, site_url: str) -> bool:
    """Whether a file is served from the site's own host (or a subdomain of it), or from a customer's store on the
    site builder it is made with (upload_account — whether that store is THEIRS is for uploads_shared, which
    needs their page). A badge, a directory's or a vector library's file sits on somebody else's host."""
    from urllib.parse import urlsplit
    try:
        f = _bare_host(urlsplit(file_url).hostname or "")
    except ValueError:
        return False
    s = _site_host(site_url)
    if not f or not s:
        return False
    if f == s or f.endswith("." + s):
        return True
    acct = upload_account(file_url)
    if acct and acct.startswith("wp.com/"):
        return acct == f"wp.com/{s}/"                               # the proxy of their own file, never of another site's
    return bool(acct)


def is_front_door(website: str) -> bool:
    """Whether spec.website is a site of the business's own (a bare host, or its front page) and not a page inside
    somebody else's site — a tourism board's listing, a directory entry — whose header carries THAT site's logo."""
    from urllib.parse import urlsplit, parse_qsl
    try:
        u = urlsplit(website if "://" in (website or "") else "https://" + (website or ""))
    except ValueError:
        return False
    plain_query = all(_TRACKING.match(k) for k, _ in parse_qsl(u.query, keep_blank_values=True))
    return bool(_site_host(website)) and u.path.rstrip("/").lower() in ("", "/index.html", "/index.php", "/index.htm", "/home") and plain_query


def _same_file(a: str, b: str) -> bool:
    """Two addresses of one file: the same host (www. or not) and path, whatever the scheme or fragment — and
    whatever the query, when the path itself names a picture (logo.svg?v=3); a script that hands out files
    (/img.php?f=logo.svg) is the same file only with the same query."""
    from urllib.parse import urlsplit, unquote
    pa, pb = urlsplit(a), urlsplit(b)
    if not pa.hostname or _bare_host(pa.hostname) != _bare_host(pb.hostname or "") or unquote(pa.path) != unquote(pb.path) or pa.path in ("", "/"):
        return False
    return bool(_PICTURE.search(pa.path)) or pa.query == pb.query


def _scan(html_text: str, page_url: str):
    """(pictures, every address the page names): each picture with where it sits and what it is called."""
    from html.parser import HTMLParser
    from urllib.parse import urljoin, urlsplit
    base = [page_url]
    root = urlsplit(page_url)
    labels = _bare_host(root.hostname or "").split(".")
    label = (labels[-3] if len(labels) >= 3 and labels[-2] in ("co", "com", "org", "net", "gov", "edu", "ac") else labels[-2]) if len(labels) >= 2 else ""
    pics: list[dict] = []
    every: list[str] = []
    norm = lambda t: re.sub(r"[^a-z0-9]", "", (t or "").lower())

    def target(href: str) -> str:
        """'home', 'away' (another site) or '' (a page of theirs, an anchor, nothing)."""
        try:
            u = urlsplit(urljoin(base[0], href))
        except ValueError:
            return ""
        if u.scheme not in ("http", "https"):
            return ""
        if _bare_host(u.hostname or "") != _bare_host(root.hostname or ""):
            return "away"
        return "home" if u.path.rstrip("/") in ("", "/index.html", "/index.php", "/index.htm", "/home") else ""

    def strip(tok: str) -> bool:
        return any(part in _STRIP_PARTS for part in re.split(r"[-_]+", tok.lower()))

    def logoish(text: str) -> bool:
        return "logo" in text.lower() or any(part in ("brand", "branding") for part in re.split(r"[^a-z0-9]+", text.lower()))

    class P(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack: list[dict] = []
            self.n = {"region": 0, "home": 0, "group": 0}
            self.kinds: dict[int, str] = {}
            self.skip = 0
            self.linked: list = []                      # the regions that hold a link home, in the order they come (None: outside any)

        def new(self, what: str) -> int:
            self.n[what] += 1
            return self.n[what]

        def handle_starttag(self, tag, attrs):
            if tag == "template":
                self.skip += 1                                      # a browser never draws what a <template> holds
            if self.skip:
                return
            a = {k: (v or "") for k, v in attrs}
            if tag == "base" and a.get("href") and base[0] == page_url:
                try:
                    base[0] = urljoin(page_url, a["href"])
                except ValueError:
                    pass
            toks, role = [t for t in (a.get("class", "") + " " + a.get("id", "")).split() if t], a.get("role", "").lower()
            if tag == "main" or role == "main":
                for e in self.stack:                                # a header never closed does not swallow the page
                    if e["kind"] in ("header", "nav"):
                        e["kind"], e["region"] = "", None
            in_region = next((e["region"] for e in self.stack if e["region"]), None)
            kind = ""
            if (tag in ("footer", "aside", "article") or role in ("contentinfo", "complementary")
                    or any(_FOOTERISH.fullmatch(t) or strip(t) for t in toks)):
                kind = "out"
            elif tag == "a" and a.get("href"):
                kind = {"away": "out", "home": "home"}.get(target(a["href"]), "")
            elif (role == "banner" or any(_HEADERISH.fullmatch(t) for t in toks) or a.get("data-elementor-type", "").lower() == "header"
                    or (tag == "header" and not any(e["tag"] in _OWN_SECTION for e in self.stack))):
                kind = "header"
            elif tag == "nav" or role == "navigation":
                kind = "nav"
            style = re.sub(r"\s+", "", a.get("style", "").lower())
            entry = {"tag": tag, "kind": kind, "toks": toks, "region": None, "home": None, "group": None,
                     "hidden": "hidden" in a or a.get("aria-hidden", "").lower() == "true" or "display:none" in style
                               or "visibility:hidden" in style}
            if kind in ("header", "nav") and not in_region:
                entry["region"] = self.new("region")
                self.kinds[entry["region"]] = kind
            if kind == "home":
                entry["home"] = self.new("home")
                if not any(e["kind"] == "out" or e["hidden"] for e in self.stack) and in_region not in self.linked:
                    self.linked.append(in_region)
            if tag == "meta" and a.get("content") and re.search(r"image", a.get("property", "") + a.get("name", ""), re.I):
                try:
                    every.append(urljoin(base[0], a["content"]))
                except ValueError:
                    pass
            if tag == "picture":
                entry["group"] = self.new("group")
            chain = self.stack + [entry]
            if tag not in _VOID:
                self.stack.append(entry)
            urls = set()
            for k in _URL_ATTRS:
                v = a.get(k, "")
                if not v or v.lstrip().startswith(("#", "data:", "javascript:", "mailto:", "tel:")):
                    continue
                for c in ([part.strip().split()[0] for part in v.split(",") if part.strip()] if "srcset" in k else [v.strip()]):
                    try:
                        full = urljoin(base[0], c)
                    except ValueError:
                        continue
                    every.append(full)
                    if not (k == "href" and tag not in ("use", "image")):
                        urls.add(full)
            for u in re.findall(r"url\(\s*['\"]?([^'\")\s]+)", a.get("style", "")):
                try:
                    every.append(urljoin(base[0], u))
                except ValueError:
                    pass
            if not urls or tag in ("a", "link", "script", "iframe", "base", "use"):
                return                                              # <use href="sprite.svg#x"> shows one piece of a file, not the file
            region = next((e["region"] for e in chain if e["region"]), None)
            said = " ".join([a.get("alt", ""), a.get("title", ""), a.get("aria-label", "")])
            files = " ".join(urlsplit(u).path.rsplit("/", 1)[-1].rsplit(".", 1)[0] for u in urls)
            words = set(re.findall(r"[a-z0-9]+", (said + " " + files).lower()))
            named = bool(label) and len(label) >= 4 and (label in norm(said) or label in norm(files)
                                                         or (len(norm(a.get("alt", ""))) >= 4 and norm(a.get("alt", "")) in label))
            inside = [e for e in chain[:-1] if region and e["region"] == region or e["home"]]
            start = next((i for i, e in enumerate(chain) if e["region"] == region and region), len(chain))
            inherited = " ".join(t for e in chain[start:-1] for t in e["toks"]) + " " + " ".join(t for e in chain[:-1] if e["home"] for t in e["toks"])
            pics.append({
                "urls": urls, "order": len(pics), "region": region, "region_kind": self.kinds.get(region, ""),
                "home": next((e["home"] for e in reversed(chain) if e["home"]), None),
                "out": any(e["kind"] == "out" for e in chain), "hidden": any(e["hidden"] for e in chain),
                "not_theirs": bool(words & _NOT_THEIRS_WORDS) or any(r in norm(said + files) for r in _NOT_THEIRS_RUN),
                "own": named or logoish(said + " " + files + " " + " ".join(toks)), "inherited": logoish(inherited),
                "group": next((e["group"] for e in reversed(chain) if e["group"]), None)})

        def handle_startendtag(self, tag, attrs):
            self.handle_starttag(tag, attrs)
            if not self.skip and tag not in _VOID and self.stack and self.stack[-1]["tag"] == tag:
                self.stack.pop()

        def handle_endtag(self, tag):
            if tag == "template" and self.skip:
                self.skip -= 1
                return
            if self.skip:
                return
            for i in range(len(self.stack) - 1, -1, -1):
                if self.stack[i]["tag"] == tag:
                    del self.stack[i:]
                    break

    parser = P()
    try:
        parser.feed(html_text or "")
    except Exception:
        pass
    seen: dict[str, int] = {}                           # one picture written twice (lazy + <noscript>, <picture>): one group
    for p_ in pics:
        g = p_["group"] or next((seen[u] for u in p_["urls"] if u in seen), None) or -(p_["order"] + 1)
        p_["group"] = g
        for u in p_["urls"]:
            seen.setdefault(u, g)
    return pics, every, parser.linked


def where_on_page(html_text: str, file_urls, page_url: str) -> str:
    """Where on a page a file is used as the site's own mark: 'header' or 'nav' (the one picture in the link home of
    the site's header or navigation), 'home-link' (the same on a page with no header to speak of), 'elsewhere'
    (on the page, but not that), or '' (not on the page). One rule, and a plain one, because every cleverer one
    was talked round by a badge: THE LOGO IS THE ONE PICTURE THAT LINKS HOME FROM THE TOP OF THEIR SITE.
    · the site's header is the first header / navigation block that holds a link to the front page (a language
      switcher above it, or a second "header" further down, is not it);
    · the mark is the picture inside that link — and the only one: where the link holds two (a light and a dark
      logo, or a logo and a badge) nobody can say from the markup which is theirs, and neither is taken;
    · a first picture that links nowhere, a picture beside the link, anything under a footer, an aside, an article
      or a strip of other people's marks, anything that links away, anything hidden or inside a <template>, and
      anything named for somebody else (a payment or review brand, a membership, a theme's stock logo — even when
      its alt text also carries the business's name) is 'elsewhere'.
    An honest logo this turns down (an unlinked banner, a theme with two logos) costs a seal instead; a badge it
    let through would be somebody else's mark called theirs."""
    wanted = [u for u in ([file_urls] if isinstance(file_urls, str) else list(file_urls or [])) if u]
    pics, _, linked = _scan(html_text, page_url)
    live = [p for p in pics if not (p["out"] or p["hidden"])]
    site = next((r for r in linked if r), None)         # the first header / navigation that links home
    first_link = next((p["home"] for p in live if p["home"] and (p["region"] == site if site else not p["region"])), None)
    found = []
    for p in pics:
        if not any(_same_file(u, w) for u in p["urls"] for w in wanted):
            continue
        place = "elsewhere"
        if not (p["out"] or p["hidden"] or p["not_theirs"]) and p["home"] and p["home"] == first_link:
            if len({q["group"] for q in live if q["home"] == p["home"]}) == 1:
                place = ("header" if p["region_kind"] == "header" else "nav") if site else "home-link"
        found.append(place)
    for best in ("header", "nav", "home-link", "elsewhere"):
        if best in found:
            return best
    return ""


def _file_family(url: str) -> str:
    """A file's name without its extension and size suffix: logo.svg, logo_300x.svg, logo_x80.svg and logo@2x.png are one picture."""
    from urllib.parse import urlsplit, unquote
    stem = unquote(urlsplit(url).path).rstrip("/").rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
    return re.sub(r"(?:[_-](?:\d+x\d*|x\d+|\d+w)|@\dx|[_-](?:small|medium|large|grande|compact|thumb|pico|icon))+$", "", stem)


def uploads_shared(html_text: str, file_url: str, page_url: str) -> bool:
    """For a file on a site builder's upload store: whether the page shows that store to be THEIRS — some OTHER
    picture, icon, stylesheet or script the page actually loads (an element's own address, or its share image)
    comes from the same customer's store. A badge pasted in from another shop's store, or a proxy of another
    site's file, is the only thing the page loads from where it lives — in however many sizes; and an address
    that only stands in a comment or in a script's data proves nothing. True for a file that is on no upload
    store at all: there is nothing to share."""
    acct = upload_account(file_url)
    if acct == "":
        return True
    if acct is None:
        return False
    _, every, _ = _scan(html_text, page_url)
    mine = _file_family(file_url)
    return any(upload_account(u) == acct and _file_family(u) != mine for u in every)


def same_as_other_client(folder: Path, files, exts=None) -> dict:
    """{file here: the identical photo in ANOTHER client's folder}. Compares
    sizes first, so a build reads only the few files that could match.
    exts: the kinds of file to compare against (default: pictures; {".svg"} for a vector logo)."""
    exts = IMG_EXT if exts is None else {e.lower() for e in exts}
    folder = Path(folder).resolve()
    want: dict[int, list[Path]] = {}
    for f in files:
        try:
            want.setdefault(Path(f).stat().st_size, []).append(Path(f))
        except OSError:
            pass
    hit: dict[Path, Path] = {}
    if not want:
        return hit
    mine: dict[Path, str] = {}
    try:
        siblings = [d for d in folder.parent.iterdir() if d.is_dir() and d.resolve() != folder]
    except OSError:
        return hit
    for d in sorted(siblings):
        for g in [*d.glob("*"), *d.glob("*/*")]:
            if g.suffix.lower() not in exts:
                continue
            try:
                same = want.get(g.stat().st_size) if g.is_file() else None
            except OSError:
                continue
            if not same:
                continue
            gh = sha256_of(g)
            for f in same:
                if f not in hit and mine.setdefault(f, sha256_of(f)) == gh:
                    hit[f] = g
    return hit
