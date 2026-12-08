#!/usr/bin/env python3
"""Build a demo one-pager from a spec. The facts, the words and the art
direction are the agent's (harvested from the prospect's own site and
listings); the craft is this file's — so a demo takes minutes instead of half
an hour, and every cold email can carry one (the owner, 2026-10-28).

  python3 agents/build_demo.py "03 - CLIENTS/<slug>/demo.json"           # validate, write index.html beside it
  python3 agents/build_demo.py --check "03 - CLIENTS/<slug>/demo.json"   # validate only, print the plan
  python3 agents/build_demo.py --example                                 # a complete spec to copy
  python3 agents/build_demo.py --fonts                                   # the type pairs and what each suits

The spec is JSON (or YAML). It names the business and its town, the palette
pulled from ITS photos (dark, accent, highlight — the builder derives the
rest and fixes any contrast that would fail), a type pair, the hero, and the
sections in the order the business reads. Every image is one of THEIR
photos, downloaded into the client folder by fetch_images.py, which records
the page of theirs it came from (SOURCES.json): no hotlinks, no stock, never a
stand-in (the owner, 2026-10-28: "use existing pics of stuff they already have on
the internet"). The hero
picks its form from the photo's real size — full-bleed from 1200 px wide, a
framed photo beside the type below that, type alone when there is no photo
worth the space — so a small-photo site still gets a page that holds up.

Every hero carries a 3D mark the visitor can turn (the owner, 2026-11-17, as on
example.org): the business's OWN logo when its vector file is in the folder
(hero.mark.logo, an .svg downloaded with fetch_images.py --logo, which records
that it was in the header of their own site), otherwise a round seal with
their initials in the page's display face. hero.mark.material is steel, gold,
glass or matte (each type pair has a default); glass and matte take the
palette's highlight colour. On a photo hero the mark sits on a corner — of the
hero, or of the framed photo — and never takes a row above the headline: the
first screen holds what it held without it (measured on every real spec). A
type-led hero has it large beside the type on a desktop, small in the top
corner on a phone. The page shows the mark flat at once; the 3D one
(agents/logo3d, staged into 3d/ by the deploy) loads after the page, in steps
that never hold up a tap, only where WebGL 2 works, and never on a data-saving
connection. hero.mark: false leaves it out; demo_build.mark3d: false in
config.yaml takes it off every build (the build then says MARK 3D off).

Refused (exit 2, nothing written): a link to a section that does not exist, a
visit section with no phone and no email, a missing file or alt text, a hotlinked or
stock image, a photo with no source record, changed since it was downloaded,
taken from a page that is not theirs (their website, their own listings, a
page with their name in its address), or the same photo as another client's
— a review without who said it and where, placeholder text (lorem / [[…]] /
TODO), an unsafe link, or no visit section. Warnings print but build: few
photos, a heavy image, an unknown key (a typo in the spec).
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import quote_plus

from lib import mark3d as M3
from lib import photo_sources as PS
from lib.photo_sources import image_size

# ── type pairs (Google Fonts query strings verified against the CSS2 API) ─────
FONTS = {
    "fraunces-karla": {
        "css": "family=Fraunces:ital,opsz,wght@0,9..144,400;0,9..144,600;1,9..144,400&family=Karla:wght@400;500;700",
        "display": "'Fraunces',Georgia,serif", "body": "'Karla',system-ui,-apple-system,sans-serif",
        "weight": 400, "italic": True, "upper": False, "scale": 1.0, "quote": "display",
        "suits": "farms, food producers, craft makers, B&Bs — warm and editorial"},
    "cormorant-worksans": {
        "css": "family=Cormorant+Garamond:ital,wght@0,500;0,600;1,500&family=Work+Sans:wght@400;500;600",
        "display": "'Cormorant Garamond',Georgia,serif", "body": "'Work Sans',system-ui,-apple-system,sans-serif",
        "weight": 500, "italic": True, "upper": False, "scale": 1.12, "quote": "display",
        "suits": "wineries, inns, wedding venues, florists — elegant"},
    "playfair-sourcesans": {
        "css": "family=Playfair+Display:ital,wght@0,400;0,600;1,400&family=Source+Sans+3:wght@400;600;700",
        "display": "'Playfair Display',Georgia,serif", "body": "'Source Sans 3',system-ui,-apple-system,sans-serif",
        "weight": 400, "italic": True, "upper": False, "scale": 1.0, "quote": "display",
        "suits": "restaurants, cafés, bakeries, bars — classic"},
    "dmserif-dmsans": {
        "css": "family=DM+Serif+Display:ital@0;1&family=DM+Sans:wght@400;500;700",
        "display": "'DM Serif Display',Georgia,serif", "body": "'DM Sans',system-ui,-apple-system,sans-serif",
        "weight": 400, "italic": True, "upper": False, "scale": 1.0, "quote": "display",
        "suits": "shops, studios, salons, galleries — modern and warm"},
    "baskerville-manrope": {
        "css": "family=Libre+Baskerville:ital,wght@0,400;0,700;1,400&family=Manrope:wght@400;500;700",
        "display": "'Libre Baskerville',Georgia,serif", "body": "'Manrope',system-ui,-apple-system,sans-serif",
        "weight": 400, "italic": True, "upper": False, "scale": 0.9, "quote": "display",
        "suits": "insurance, law, accounting, real estate, clinics — trustworthy"},
    "oswald-inter": {
        "css": "family=Oswald:wght@500;600&family=Inter:wght@400;500;700",
        "display": "'Oswald','Arial Narrow',sans-serif", "body": "'Inter',system-ui,-apple-system,sans-serif",
        "weight": 600, "italic": False, "upper": True, "scale": 0.96, "quote": "body",
        "suits": "trades, auto, construction, fitness, outdoors — bold"},
}

SECTION_KEYS = {
    "story": {"paragraphs", "images", "people", "flip", "buttons"},
    "offer": {"intro", "items", "buttons"},
    "band": {"image", "text", "ticks", "buttons"},
    "chips": {"intro", "images", "groups", "buttons"},
    "list": {"text", "items", "note", "image", "buttons"},
    "prices": {"intro", "groups", "note", "buttons"},
    "quotes": {"items", "awards"},
    "gallery": {"items"},
    "visit": {"address", "hours", "phone", "email", "links", "extra", "card", "map"},
    "text": {"paragraphs", "buttons"},
}
COMMON_KEYS = {"type", "id", "nav", "tone", "label", "heading"}
TOP_KEYS = {"name", "brand", "place", "title", "description", "website", "domain", "listings", "fonts", "palette",
            "hero", "numbers", "cta", "sections", "callbar", "footer"}
# "domain": the business's own domain when it no longer opens (expired, parked, forwarding to a stranger) — the
# build never reads it; send_queue.py counts it as a site for the no-site share (outreach.prospecting.no_site_max_share)
HERO_KEYS = {"image", "alt", "focus", "style", "label", "lines", "text", "buttons", "mark"}
MARK_KEYS = {"logo", "material", "initials", "color", "colors", "off"}
LOGO_SEEN = ("header", "nav", "home-link")              # where on their page fetch_images.py --logo found the file
TONES = {"paper", "cream", "dark", "second"}

PLACEHOLDER = re.compile(r"lorem|ipsum|\[\[|\]\]|\bTODO\b|\bTBD\b|\bXXX+\b|placeholder|your text here", re.I)
STOCK = re.compile(r"unsplash|pexels|shutterstock|istock|gettyimages|adobestock|stock\.adobe|depositphotos|"
                   r"dreamstime|123rf|freepik|pixabay|stocksy|alamy", re.I)
HREF_OK = re.compile(r"^(https?://[^\s\"'<>]+|mailto:[^\s\"'<>]+|tel:\+?[\d\-\s().]+|#[a-z0-9-]*)$", re.I)
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
FOCUS_OK = re.compile(r"^(\d{1,3}%|left|right|center|top|bottom)( (\d{1,3}%|left|right|center|top|bottom))?$")
ID_OK = re.compile(r"^[a-z][a-z0-9-]{0,30}$")

WHITE, BLACK = (255.0, 255.0, 255.0), (0.0, 0.0, 0.0)


# ── colour ────────────────────────────────────────────────────────────────────
def _hex(c) -> tuple:
    s = str(c or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        raise ValueError(f"not a hex colour: {c!r}")
    return tuple(float(int(s[i:i + 2], 16)) for i in (0, 2, 4))


def _css(rgb) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v)))) for v in rgb)


def _mix(a, b, t: float) -> tuple:
    return tuple(a[i] * (1 - t) + b[i] * t for i in range(3))


def _lum(rgb) -> float:
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _toward(c, target, against, ratio: float, step: float = 0.05) -> tuple:
    """Move colour c toward target until it reaches `ratio` against every colour in `against`."""
    out = c
    for _ in range(60):
        if all(contrast(out, x) >= ratio for x in against):
            return out
        out = _mix(out, target, step)
    return out


def palette(spec: dict) -> dict:
    """The full palette from three colours of their photos. Accessible by
    construction: white type on the buttons and the dark bands, the accent on
    paper, the muted text on paper and cream all clear WCAG AA."""
    p = spec.get("palette") or {}
    dark = _toward(_hex(p.get("dark") or "#22201c"), BLACK, [WHITE], 10.0)
    accent0 = _hex(p.get("accent") or "#9a4a2a")
    hi = _hex(p["highlight"]) if p.get("highlight") else _mix(accent0, WHITE, 0.55)
    paper = _hex(p["paper"]) if p.get("paper") else _mix(hi, WHITE, 0.93)
    cream = _hex(p["cream"]) if p.get("cream") else _mix(paper, _mix(hi, dark, 0.25), 0.12)
    ink = _mix(dark, BLACK, 0.15)
    accent = _toward(accent0, BLACK, [WHITE, paper, cream], 4.5)
    hi = _toward(hi, WHITE, [dark], 4.5)
    mute = _toward(_mix(ink, paper, 0.42), ink, [paper, cream], 4.6)
    second = _hex(p["second"]) if p.get("second") else _mix(dark, accent, 0.3)
    second = _toward(second, BLACK, [WHITE], 7.0)
    tint = _mix(hi, paper, 0.55)
    rgb = lambda c: "%d,%d,%d" % tuple(int(round(v)) for v in c)
    return {"dark": _css(dark), "accent": _css(accent), "accent_d": _css(_mix(accent, BLACK, 0.18)),
            "hi": _css(hi), "tint": _css(tint), "cream": _css(cream), "paper": _css(paper),
            "ink": _css(ink), "mute": _css(mute), "second": _css(second),
            "footer": _css(_mix(dark, BLACK, 0.3)), "line": f"rgba({rgb(ink)},.14)",
            "nav": f"rgba({rgb(paper)},.94)", "dark_rgb": rgb(dark), "accent_rgb": rgb(accent),
            "_changed": [k for k, before, after in (("accent", accent0, accent),) if _css(before) != _css(after)]}


# ── text ──────────────────────────────────────────────────────────────────────
def E(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def R(s) -> str:
    """Rich text: escaped, *emphasis* → <em>, line breaks kept."""
    t = html.escape(str(s if s is not None else ""), quote=False)
    t = re.sub(r"\*([^*\n]+)\*", r"<em>\1</em>", t)
    return t.replace("\n", "<br>")


def _tel(s: str) -> str:
    d = re.sub(r"[^\d+]", "", str(s or ""))
    if d and not d.startswith("+") and len(d) == 10:
        d = "+1" + d
    return d


class Spec:
    """Validation state while walking a spec: refusals stop the build, warnings do not."""

    def __init__(self, path: Path, data: dict):
        self.path, self.dir, self.d = path, path.parent, data
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.images: list[dict] = []
        self.anchors: list[tuple[str, str]] = []      # (#target, where) — checked against the section ids at the end
        self._sources: dict[Path, dict | None] = {}
        self.mark_off = ""                            # why this build has no 3D mark, when the switch is off

    def err(self, m):
        self.errors.append(m)

    def warn(self, m):
        self.warnings.append(m)

    def keys(self, obj: dict, allowed: set, where: str):
        for k in obj:
            if k not in allowed and not k.startswith("_"):
                self.warn(f"{where}: unknown key {k!r} (ignored — a typo?)")

    def href(self, h, where: str) -> str:
        h = str(h or "").strip()
        if not HREF_OK.match(h):
            self.err(f"{where}: unsafe or malformed link {h!r} (https://, mailto:, tel: or #section only)")
        elif h.startswith("#"):
            self.anchors.append((h[1:], where))
        return h

    def image(self, im, where: str, need_alt: bool = True):
        if isinstance(im, str):
            im = {"src": im}
        if not isinstance(im, dict) or not im.get("src"):
            self.err(f"{where}: image needs a src")
            return None
        src = str(im["src"]).strip()
        if re.match(r"^[a-z]+:", src, re.I) or src.startswith("//"):
            self.err(f"{where}: {src} is a hotlink — download it into the client folder first "
                     f"(python3 agents/fetch_images.py --dest \"<folder>/img\" --page <the page of theirs it is on> "
                     f"<url>); hotlinks break and expire")
            return None
        if STOCK.search(src):
            self.err(f"{where}: {src} looks like a stock photo — their own photographs only (DESIGN_BRIEF)")
            return None
        if src.startswith("/") or ".." in Path(src).parts:
            self.err(f"{where}: {src} must be a path inside the client folder (img/…)")
            return None
        f = self.dir / src
        if f.suffix.lower() not in IMG_EXT:
            self.err(f"{where}: {src} is not an image file ({', '.join(sorted(IMG_EXT))})")
            return None
        if not f.is_file():
            self.err(f"{where}: {src} does not exist in {self.dir}")
            return None
        if need_alt and not str(im.get("alt") or "").strip():
            self.err(f"{where}: {src} needs alt text (what the photo shows, in a few words)")
        rec = self.source(f, src, where)
        if im.get("focus") and not FOCUS_OK.match(str(im["focus"])):
            self.err(f"{where}: focus {im['focus']!r} must look like \"50% 40%\"")
        size = image_size(f)
        kb = f.stat().st_size // 1024
        if kb > 1600:
            self.warn(f"{where}: {src} is {kb} KB — heavy for a phone; shrink it in place (ffmpeg -i {src} -vf "
                      f"scale=1800:-2 -q:v 4 small.jpg && mv small.jpg {src}), then python3 agents/fetch_images.py "
                      f"--resized \"<folder>/{src}\" so its source record follows it")
        out = dict(im, src=src, _size=size, _source=rec, _file=f)
        self.images.append(out)
        return out

    def source(self, f: Path, src: str, where: str, say=None) -> dict | None:
        """The photo's source record, if it proves the photo is theirs; else a refusal (or, for the mark, which
        never holds a page up, whatever `say` does with the reason)."""
        if f in self._sources:
            return self._sources[f]
        self._sources[f] = None
        rec = PS.load(f.parent).get(f.name)
        self_err = say or self.err
        if not rec:
            self_err(f"{where}: {src} has no source record — every photo is one of THEIR photos, downloaded with "
                     f"fetch_images.py --page <the page of theirs it is on>, which records where it came from. "
                     f"Never a stand-in from anywhere else (the owner, 2026-10-28)")
            return None
        if rec.get("sha256") != PS.sha256_of(f):
            self_err(f"{where}: {src} changed since it was downloaded from {rec.get('page')} — after shrinking it run "
                     f"fetch_images.py --resized <file>; a different photo needs its own download")
            return None
        for k in ("url", "final"):
            if PS.NOT_THEIRS.search(str(rec.get(k) or "")):
                self_err(f"{where}: {src} came from {PS.host(rec[k])} — a stock / AI / image-search source is never theirs")
                return None
        ok, why = PS.page_is_theirs(str(rec.get("page") or ""), str(self.d.get("name") or ""),
                                    str(self.d.get("website") or ""), self.d.get("listings") or [])
        if not ok:
            self_err(f"{where}: {src} came from {rec.get('page') or 'no recorded page'} — {why}. Their own photos "
                     f"only: from their website (spec.website), their own listings (spec.listings), or a page "
                     f"with their name in its address")
            return None
        self._sources[f] = rec
        return rec


def _walk_text(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("src", "image", "href") or k.startswith("_"):
                continue
            yield from _walk_text(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk_text(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        yield path, obj


# ── rendering ─────────────────────────────────────────────────────────────────
def _ext(href: str) -> str:
    return ' rel="noopener"' if href.startswith("http") else ""


def buttons(sp: Spec, items, where: str, extra: str = "") -> str:
    out = []
    for i, b in enumerate(items or []):
        if not isinstance(b, dict) or not b.get("label") or not b.get("href"):
            sp.err(f"{where}.buttons[{i}]: needs label and href")
            continue
        h = sp.href(b["href"], f"{where}.buttons[{i}]")
        cls = "btn" + {"line": " line", "dark": " dark"}.get(str(b.get("style") or ""), "")
        out.append(f'<a class="{cls}" href="{E(h)}"{_ext(h)}>{R(b["label"])}</a>')
    return f'<div class="btns{extra}">' + "".join(out) + "</div>" if out else ""


def img_tag(im: dict, cls: str = "", lazy: bool = True, style: str = "", attrs: str = "") -> str:
    a = f'<img src="{E(im["src"])}" alt="{E(im.get("alt") or "")}"'
    if cls:
        a += f' class="{cls}"'
    a += ' loading="lazy" decoding="async"' if lazy else ' fetchpriority="high"'
    st = (f"object-position:{E(im['focus'])};" if im.get("focus") else "") + style
    if st:
        a += f' style="{st}"'
    if im.get("_size"):
        a += ' width="%d" height="%d"' % tuple(im["_size"])
    return a + attrs + ">"


def head(s: dict) -> str:
    out = ""
    if s.get("label"):
        out += f'<div class="label rv">{R(s["label"])}</div>'
    if s.get("heading"):
        out += f'<h2 class="rv">{R(s["heading"])}</h2>'
    if s.get("intro"):
        out += f'<p class="mute intro rv">{R(s["intro"])}</p>'
    return out


def r_story(sp, s, w):
    ims = [x for x in (sp.image(im, f"{w}.images[{i}]") for i, im in enumerate(s.get("images") or [])) if x]
    if not s.get("paragraphs"):
        sp.err(f"{w}: a story needs paragraphs (their real story, verified)")
    paras = ""
    for i, p in enumerate(s.get("paragraphs") or []):
        cls = ' class="mute"' if i else ""
        paras += f"<p{cls}>{R(p)}</p>"
    people = ""
    if s.get("people"):
        people = '<div class="people">' + "".join(
            f'<div><b>{R(x.get("name"))}</b><span>{R(x.get("role"))}</span></div>' for x in s["people"]) + "</div>"
    lab = f'<div class="label">{R(s["label"])}</div>' if s.get("label") else ""
    h2 = f'<h2>{R(s["heading"])}</h2>' if s.get("heading") else ""
    copy = f'<div class="rv copy">{lab}{h2}{paras}{people}{buttons(sp, s.get("buttons"), w)}</div>'
    if not ims:
        return f'<div class="wrap narrow">{copy}</div>'
    pics = '<div class="rv stack">' + img_tag(ims[0], style="aspect-ratio:4/3")
    if len(ims) > 1:
        pics += img_tag(ims[1], cls="b", style="aspect-ratio:5/4")
    pics += "</div>"
    return f'<div class="wrap two">{copy + pics if s.get("flip") else pics + copy}</div>'


def r_offer(sp, s, w):
    items = s.get("items") or []
    if not items:
        sp.err(f"{w}: an offer needs items (their real services/products, real prices if public)")
    n = len(items)
    cols = n if n <= 4 else (4 if n % 4 == 0 else 3)
    cards = ""
    for i, it in enumerate(items):
        if not it.get("title"):
            sp.err(f"{w}.items[{i}]: needs a title")
        im = sp.image({"src": it["image"], "alt": it.get("alt"), "focus": it.get("focus")}, f"{w}.items[{i}]") if it.get("image") else None
        ph = f'<div class="ph">{img_tag(im)}</div>' if im else ""
        price = ""
        if it.get("price"):
            unit = f' <small>{R(it["unit"])}</small>' if it.get("unit") else ""
            price = f'<div class="price">{R(it["price"])}{unit}</div>'
        txt = f'<p>{R(it["text"])}</p>' if it.get("text") else ""
        meta = f'<div class="meta">{R(it["meta"])}</div>' if it.get("meta") else ""
        cards += f'<article class="rv{"" if ph else " noimg"}">{ph}<div class="tx">{price}<h3>{R(it.get("title"))}</h3>{txt}{meta}</div></article>'
    return f'<div class="wrap">{head(s)}<div class="cards c{max(cols, 1)}">{cards}</div>{buttons(sp, s.get("buttons"), w, " rv mt")}</div>'


def r_band(sp, s, w):
    im = sp.image({"src": s.get("image"), "alt": s.get("alt"), "focus": s.get("focus")}, w) if s.get("image") else None
    if not im:
        sp.err(f"{w}: a band needs an image (a wide photo of theirs)")
        return ""
    ticks = "".join(f"<li>{R(t)}</li>" for t in s.get("ticks") or [])
    lab = f'<div class="label">{R(s["label"])}</div>' if s.get("label") else ""
    h2 = f'<h2>{R(s["heading"])}</h2>' if s.get("heading") else ""
    txt = f'<p>{R(s["text"])}</p>' if s.get("text") else ""
    ul = f'<ul class="ticks">{ticks}</ul>' if ticks else ""
    return f'{img_tag(im, attrs=" data-par")}<div class="wrap"><div class="in rv">{lab}{h2}{txt}{ul}{buttons(sp, s.get("buttons"), w)}</div></div>'


def r_chips(sp, s, w):
    ims = [x for x in (sp.image(im, f"{w}.images[{i}]") for i, im in enumerate((s.get("images") or [])[:3])) if x]
    figs = ""
    for i, im in enumerate(ims):
        cls = ' class="w"' if i == 0 and len(ims) != 2 else ""
        cap = f'<figcaption>{R(im["caption"])}</figcaption>' if im.get("caption") else ""
        figs += f"<figure{cls}>{img_tag(im)}{cap}</figure>"
    groups = ""
    if not s.get("groups"):
        sp.err(f"{w}: chips need groups of items")
    for g in s.get("groups") or []:
        if g.get("title"):
            groups += f'<h3>{R(g["title"])}</h3>'
        cls = "chips dark" if g.get("dark") else "chips"
        groups += f'<ul class="{cls}">' + "".join(f"<li>{R(x)}</li>" for x in g.get("items") or []) + "</ul>"
    flav = f'<div class="flav rv">{groups}{buttons(sp, s.get("buttons"), w)}</div>'
    body = f'<div class="grid"><div class="pics rv">{figs}</div>{flav}</div>' if figs else flav
    return f'<div class="wrap">{head(s)}{body}</div>'


def r_list(sp, s, w):
    if not s.get("items"):
        sp.err(f"{w}: a list needs items")
    lab = f'<div class="label">{R(s["label"])}</div>' if s.get("label") else ""
    h2 = f'<h2>{R(s["heading"])}</h2>' if s.get("heading") else ""
    txt = f'<p>{R(s["text"])}</p>' if s.get("text") else ""
    items = "".join(f"<li>{R(x)}</li>" for x in s.get("items") or [])
    note = f'<p class="mute note">{R(s["note"])}</p>' if s.get("note") else ""
    copy = f'<div class="rv copy">{lab}{h2}{txt}<ul class="list">{items}</ul>{note}{buttons(sp, s.get("buttons"), w)}</div>'
    im = sp.image(s["image"], f"{w}.image") if s.get("image") else None
    if not im:
        return f'<div class="wrap narrow">{copy}</div>'
    return f'<div class="wrap two">{copy}<div class="rv stack">{img_tag(im, style="aspect-ratio:4/3")}</div></div>'


def r_prices(sp, s, w):
    groups = s.get("groups") or []
    if not groups:
        sp.err(f"{w}: prices need groups (their real menu / price list)")
    cols = ""
    for gi, g in enumerate(groups):
        rows = ""
        for ii, it in enumerate(g.get("items") or []):
            if not it.get("name"):
                sp.err(f"{w}.groups[{gi}].items[{ii}]: needs a name")
            price = f'<i></i><span>{R(it["price"])}</span>' if it.get("price") else ""
            desc = f'<p>{R(it["desc"])}</p>' if it.get("desc") else ""
            rows += f'<li><div class="row"><b>{R(it.get("name"))}</b>{price}</div>{desc}</li>'
        title = f'<h3>{R(g["title"])}</h3>' if g.get("title") else ""
        cols += f'<div class="rv">{title}<ul>{rows}</ul></div>'
    note = f'<p class="mute note rv">{R(s["note"])}</p>' if s.get("note") else ""
    one = " one" if len(groups) == 1 else ""
    return f'<div class="wrap">{head(s)}<div class="menu{one}">{cols}</div>{note}{buttons(sp, s.get("buttons"), w, " rv mt")}</div>'


def r_quotes(sp, s, w):
    items = s.get("items") or []
    if not items:
        sp.err(f"{w}: quotes need items — or leave the section out (a missing section beats a fake one)")
    qs = ""
    for i, q in enumerate(items):
        if not q.get("text") or not q.get("cite") or not q.get("source"):
            sp.err(f"{w}.items[{i}]: a review needs text, cite (the reviewer's displayed name) and source "
                   f"(Google / Yelp / Facebook / their site) — verbatim and real, never written for them")
            continue
        qs += f'<blockquote class="rv"><p>{R(q["text"])}</p><cite>{R(q["cite"])} · {R(q["source"])}</cite></blockquote>'
    n = len(items)
    awards = ""
    if s.get("awards"):
        awards = '<div class="awards rv">' + "".join(
            f'<div><b>{R(a.get("title"))}</b><span>{R(a.get("text"))}</span></div>' for a in s["awards"]) + "</div>"
    return f'<div class="wrap">{head(s)}<div class="quotes q{min(n, 3) if n != 2 else 2}">{qs}</div>{awards}</div>'


def r_gallery(sp, s, w):
    ims = [x for x in (sp.image(im, f"{w}.items[{i}]") for i, im in enumerate(s.get("items") or [])) if x]
    if len(ims) < 2:
        sp.err(f"{w}: a gallery needs at least two of their photos")
        return ""
    n = len(ims)
    if n in (3, 5):
        ims = sorted(ims, key=lambda im: -((im.get("_size") or (0, 0))[0] * (im.get("_size") or (0, 0))[1]))
        cls = "gal m%d" % n
    else:
        cls = "gal even c%d" % (2 if n in (2, 4) else 3)
    figs = ""
    for i, im in enumerate(ims):
        cap = f'<figcaption>{R(im["caption"])}</figcaption>' if im.get("caption") else ""
        figs += f'<figure class="g{i + 1} rv">{img_tag(im)}{cap}</figure>'
    return f'<div class="wrap">{head(s)}<div class="{cls}">{figs}</div></div>'


def r_visit(sp, s, w, name):
    rows = []
    addr = str(s.get("address") or "").strip()
    if addr:
        rows.append(("Address", R(addr)))
    if s.get("hours"):
        hrs = s["hours"] if isinstance(s["hours"], list) else [s["hours"]]
        rows.append(("Hours", "<br>".join(R(x) for x in hrs)))
    for x in s.get("extra") or []:
        rows.append((x.get("term", ""), R(x.get("text"))))
    if s.get("phone"):
        t = _tel(s["phone"])
        if len(t.lstrip("+")) < 10:
            sp.err(f"{w}: phone {s['phone']!r} does not look like a full number")
        rows.append(("Phone", f'<a href="tel:{E(t)}">{R(s["phone"])}</a>'))
    if s.get("email"):
        em = str(s["email"]).strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", em, re.I):
            sp.err(f"{w}: email {em!r} is not an address")
        rows.append(("Email", f'<a href="mailto:{E(em)}">{R(em)}</a>'))
    if s.get("links"):
        ls = []
        for i, l in enumerate(s["links"]):
            h = sp.href(l.get("href"), f"{w}.links[{i}]")
            ls.append(f'<a href="{E(h)}"{_ext(h)}>{R(l.get("label"))}</a>')
        rows.append(("Follow", " · ".join(ls)))
    if not (s.get("phone") or s.get("email")):
        sp.err(f"{w}: no way to reach them — the visit section needs their phone or their email, as their own site "
               f"would have (the owner, 2026-10-30: the demo works like their site)")
    if not addr:
        sp.warn(f"{w}: no address — if they have a storefront it belongs here; a service business says its area in visit.extra")
    if not s.get("hours"):
        sp.warn(f"{w}: no hours — if they publish any, they belong here")
    dl = '<dl class="rv">' + "".join(f"<dt>{R(t)}</dt><dd>{d}</dd>" for t, d in rows) + "</dl>"
    one_line = re.sub(r"\s*\n\s*", ", ", addr)
    directions = ("https://www.google.com/maps/dir/?api=1&destination=" + quote_plus(one_line)) if addr else ""
    mp = ""
    if addr and s.get("map", True):
        mp = (f'<iframe class="map rv" title="Map to {E(name)}" loading="lazy" referrerpolicy="no-referrer-when-downgrade" '
              f'src="https://www.google.com/maps?q={quote_plus(one_line)}&amp;output=embed"></iframe>')
    if s.get("card"):
        c = s["card"]
        btns = list(c.get("buttons") or [])
        if directions and not any("maps" in str(b.get("href", "")) for b in btns):
            btns.append({"label": "Get directions", "href": directions, "style": "line"})
        card = (f'<div class="card rv"><h3>{R(c.get("title"))}</h3>' + (f'<p>{R(c["text"])}</p>' if c.get("text") else "")
                + buttons(sp, btns, f"{w}.card") + "</div>")
        return f'<div class="wrap">{head(s)}<div class="vgrid"><div>{dl}</div><div>{card}</div></div>{mp}</div>'
    left = dl + (buttons(sp, [{"label": "Get directions", "href": directions}], w, " rv") if directions else "")
    if mp:
        return f'<div class="wrap">{head(s)}<div class="vgrid"><div>{left}</div><div class="mapcol">{mp}</div></div></div>'
    return f'<div class="wrap narrow">{head(s)}{left}</div>'


def r_text(sp, s, w):
    paras = "".join(f'<p class="rv">{R(p)}</p>' for p in s.get("paragraphs") or [])
    if not (paras or s.get("heading")):
        sp.err(f"{w}: a text section needs a heading or paragraphs")
    return f'<div class="wrap narrow">{head(s)}{paras}{buttons(sp, s.get("buttons"), w, " rv")}</div>'


RENDER = {"story": r_story, "offer": r_offer, "band": r_band, "chips": r_chips, "list": r_list,
          "prices": r_prices, "quotes": r_quotes, "gallery": r_gallery, "text": r_text}


def mark3d_switch() -> tuple[bool, str]:
    """(on, why not). demo_build.mark3d in agents/config.yaml is the one switch that takes the 3D mark off every
    build. Left out, the mark is on. A config that cannot be read, a value that is not a plain true/false, a key
    the section does not have or a section written twice is OFF with the reason (lib.config.demo_build): a kill
    switch that fails open is not one."""
    try:
        from lib import config as C
        on, _, why = C.demo_build()
        return on, why
    except Exception as e:
        return False, f"agents/config.yaml could not be read ({type(e).__name__})"


def mark3d_on() -> bool:
    return mark3d_switch()[0]


def mark3d_logo_on() -> bool:
    """demo_build.mark3d_logo: whether a business's own vector logo may be the mark. Off (or left out, or anything
    but a plain true, or the mark itself off) every mark is the seal: reading someone's logo is the part that must
    be exactly right, and it has its own switch so that the seal does not wait on it."""
    try:
        from lib import config as C
        return C.demo_build()[1] is True
    except Exception:
        return False


def _beside(sp: Spec, f: Path, inside: bool = False) -> str:
    """A file named as the builder's reader knows it: from the client folder (inside) or from the folder that
    holds all the clients — whichever way the spec's own path was given (relative, as the help shows, or not)."""
    base = sp.dir.resolve() if inside else sp.dir.resolve().parent
    try:
        return str(Path(f).resolve().relative_to(base))
    except ValueError:
        return Path(f).name


# The 3D mark at rest: how far the idle sway turns it and how far it nods, the lens, the most it leans toward the
# pointer (yaw, pitch), the share of that lean the frame holds and the air left round it. agents/logo3d/logo3d.js
# holds the same numbers (SWAY, NOD, FOV, LOOK, LEAN, ROOM, the 1.6 that makes a wide mark swing less) — keep
# them equal. The flat stand-in is inset 2 px each side (.mark3d>svg) and so is the 3D mark (PAD there).
_SWAY, _NOD, _TAN = 0.42, (0.02, 0.12), math.tan(math.radians(28 / 2))
_LOOK, _LEAN, _ROOM = (0.35, 0.25), 0.2, 1.0


def _glint_spots(mark: dict, w: float, h: float) -> list:
    """Where the runtime puts its glints (the outline's furthest points up and out) and how much of each shows:
    (x, y, rx, ry). The frame leaves room for them whatever the material, as the runtime's frame does."""
    span = min(max(w, h), 1.6 * min(w, h))
    pts = [(o[i], o[i + 1]) for s in mark["shapes"] if isinstance(s, dict) and isinstance(s.get("o"), list)
           for o in [s["o"]] for i in range(0, len(o) - 1, 2)]
    picked = []
    for dx, dy in ((-1, 1), (1, 1), (0, 1), (-1, -0.7), (1, -0.7)):
        best, score = None, -math.inf
        for p in pts:
            v = p[0] * dx + p[1] * dy
            if v > score:
                score, best = v, p
        if best and not any(math.hypot(q[0] - best[0], q[1] - best[1]) < max(w, h) * 0.18 for q in picked):
            picked.append(best)
    out = []
    for i, (x, y) in enumerate(picked[:4]):
        size = (0.16 if i < 2 else 0.1) * span
        out.append((x, y, 0.5 * size, 0.24 * size))
    return out


def mark_frame(mark: dict) -> tuple[float, float]:
    """(w, h) in the mark's units: what is in view around the mark, at its face, while it rests — the room the idle
    sway needs while the mark leans up to _LEAN of the way toward any corner, with its glints, worked out from the
    corners of the mark's box exactly as the runtime does (frameNeed there). The flat stand-in is drawn in this
    frame and the runtime is handed it (mark.frame), so the 3D mark comes up the size of the picture it replaces,
    and it leans toward the pointer only as far as this frame holds, so it keeps that size."""
    w, h = float(mark["w"]), float(mark["h"])
    need, deepest = frame_need(mark, _TAN * w / h, _TAN)
    fh = 2 * _TAN * (need - deepest / 2)
    return round(fh * w / h, 4), round(fh, 4)


def frame_need(mark: dict, tan_x: float, tan_y: float) -> tuple[float, float]:
    """(how far back the camera stands for the frame at rest, the deepest shape's depth) for a lens that takes in
    tan_x across and tan_y up at a unit's distance: the runtime's frameNeed(), number for number."""
    w, h = float(mark["w"]), float(mark["h"])
    bevel = max(0.008, min(0.08, float(mark.get("bevel") or 0.04)))

    def area(o):
        n = len(o) - len(o) % 2
        return abs(sum(o[i] * o[(i + 3) % n] - o[(i + 2) % n] * o[i + 1] for i in range(0, n, 2))) / 2
    kept = [s for s in mark["shapes"] if isinstance(s, dict) and isinstance(s.get("o"), list) and len(s["o"]) >= 6
            and area(s["o"]) >= 1e-9]
    deepest = max([max(0.05, 0.8 if s.get("d") is None else float(s["d"])) for s in kept] or [0.8])
    hw, hh, hd = w / 2, h / 2, deepest / 2 + bevel * 1.4   # the bevel is cut into the outline, not added round it
    gz = deepest / 2 + 0.06
    spots = _glint_spots(mark, w, h)
    wide = min(1.0, 1.6 * h / max(w, 1e-6))
    swing = _SWAY * wide
    need = 0.0
    for lp in (-1, 0, 1):
        for ly in (-1, 0, 1):
            for k in (-1, -0.5, 0, 0.5, 1):
                for nod in _NOD:
                    pitch, yaw = nod + lp * _LEAN * _LOOK[1], k * swing + ly * _LEAN * _LOOK[0] * wide
                    cy, sy, cp, sn = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
                    for x in (-hw, hw):
                        for y in (-hh, hh):
                            for z in (-hd, hd):
                                x1, z1 = x * cy + z * sy, z * cy - x * sy
                                y2, z2 = y * cp - z1 * sn, y * sn + z1 * cp
                                need = max(need, z2 + abs(y2) / tan_y, z2 + abs(x1) / tan_x)
                    for gx, gy, rx, ry in spots:
                        x1, z1 = gx * cy + gz * sy, gz * cy - gx * sy
                        y2, z2 = gy * cp - z1 * sn, gy * sn + z1 * cp
                        need = max(need, z2 + (abs(y2) + ry) / tan_y, z2 + (abs(x1) + rx) / tan_x)
    return need * _ROOM, deepest


def _fold(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def _why(e: Exception) -> str:
    return str(e) if isinstance(e, M3.MarkError) else f"it could not be read ({type(e).__name__})"


def hero_mark(sp: Spec, d: dict, fonts_key: str, pal: dict) -> dict | None:
    """The hero's 3D mark: {"html", "kind", "material", "label", "source", "page", "seen"} or None. Their own logo
    when its vector file is in notes/, was the site's own mark in the header of their own website, is served from
    their own host and can be read exactly; else the seal with their initials. A logo that cannot be used — no
    record, a record that no longer matches the file, somebody else's page or host — is a warning and the seal,
    never a refusal: the page is not held up by its ornament, and nothing the mark's code can throw stops a build.
    (What is wrong with the SPEC — a path outside the folder, a material that does not exist — is still refused.)"""
    h = d.get("hero") or {}
    m = h.get("mark")
    on = mark3d_on()
    why_off = "" if on else (mark3d_switch()[1] or "switched off")
    # With the switch off the mark's spec is still read, but what is wrong with it is a warning, and neither the
    # logo nor the seal is made: the switch never holds a page up, and never runs the code it was thrown to stop.
    bad = sp.err if on else sp.warn
    if not on:
        sp.mark_off = why_off
        had = (sp.dir / "index.html").is_file() and "data-mark3d=" in (sp.dir / "index.html").read_text(errors="replace")
        if isinstance(m, dict) and m.get("logo"):
            sp.warn("hero.mark.logo: the spec asks for their logo in 3D and the 3D mark is switched off — this build "
                    "has no mark; the email says nothing about a logo in 3D")
        elif had and m is not False:
            sp.warn("the page in this folder has a 3D mark and the 3D mark is switched off — this build drops it")
    if m is False:
        return None
    if m is None or m is True:
        m = {}
    if not isinstance(m, dict):
        bad("hero.mark: an object ({\"logo\": \"notes/logo.svg\", \"material\": \"steel\"}) or false")
        return None
    sp.keys(m, MARK_KEYS, "hero.mark")
    if "off" in m and not isinstance(m["off"], bool):
        bad(f"hero.mark.off {m['off']!r}: true or false (or leave the mark out with \"mark\": false)")
    if m.get("off") is True:
        return None
    material = str(m.get("material") or M3.MATERIAL_FOR.get(fonts_key, "steel"))
    if material not in M3.MATERIALS:
        bad(f"hero.mark.material {material!r}: one of {', '.join(M3.MATERIALS)}")
        material = "steel"
    brand = pal["hi"]
    if m.get("color"):
        if re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})", str(m["color"]).strip()) and M3.color(str(m["color"]).strip()):
            brand = M3.color(str(m["color"]).strip())
        else:
            bad(f"hero.mark.color {m['color']!r}: a colour as #rrggbb (a name such as 'red' is not one)")
    colors = str(m.get("colors") or "brand")
    if colors not in ("brand", "own"):
        bad(f"hero.mark.colors {colors!r}: brand (the palette's highlight) or own (each shape keeps its colour in their logo)")
    name = str(d.get("name") or "")
    mark, source, page, seen = None, "", "", ""
    if m.get("logo"):
        src = str(m["logo"]).strip()
        f = sp.dir / src
        seal_instead = "the seal with their initials is used instead"
        try:
            there = f.is_file()
        except OSError:                                  # a name no file system takes
            there = False
        if (not isinstance(m["logo"], str) or re.match(r"^[a-z]+:", src, re.I) or src.startswith(("/", "//")) or "\\" in src
                or ".." in Path(src).parts or Path(src).parts[:1] != ("notes",)):
            bad(f"hero.mark.logo: {src[:80]} must be a file in the client folder's notes/ (notes/logo.svg) — download "
                f"their vector logo with fetch_images.py --logo (it lands there, and notes/ is never published)")
        elif f.suffix.lower() != ".svg":
            bad(f"hero.mark.logo: {src[:80]} is not an .svg — only their vector file gives the exact shape; a logo that "
                f"exists only as a picture is never traced by eye. Leave hero.mark.logo out and the seal is used")
        elif not there:
            bad(f"hero.mark.logo: {src[:80]} does not exist in {sp.dir}")
        elif on and not mark3d_logo_on():
            sp.warn(f"hero.mark.logo: their own logo in 3D is switched off for now (demo_build.mark3d_logo) — "
                    f"{src} is left where it is, the seal with their initials is used, and the email says nothing "
                    "about their logo in 3D")
        elif on:
            website = str(d.get("website") or "")
            rec = sp.source(f, src, "hero.mark.logo", say=lambda t: sp.warn(f"{t} — {seal_instead}"))
            if rec is not None:
                page = str(rec.get("page") or "")
                seen = str(rec.get("seen") or "")
                where = PS.provenance(page, website)
                elsewhere = [u for u in dict.fromkeys(str(rec.get(k) or "") for k in ("url", "final")) if u and not PS.on_their_host(u, website)]
                twin = PS.same_as_other_client(sp.dir, [f], exts={".svg"}).get(f)
                if where != "own-site":
                    sp.warn(f"hero.mark.logo: {src} was on {PS.host(page) or 'no recorded page'}"
                            + (f" [{where}]" if where else "") + ", not on their own website (spec.website) — only the "
                            f"logo in their own site's header is shown as their logo; {seal_instead}")
                elif not PS.is_front_door(website):
                    sp.warn(f"hero.mark.logo: spec.website is a page inside {PS.host(website)}, not a site of their own — "
                            f"the logo in that site's header is the site's, not theirs; {seal_instead}")
                elif seen not in LOGO_SEEN:
                    sp.warn(f"hero.mark.logo: {src} "
                            + (f"was on {PS.host(page)} but not as the site's own mark (its record says: {seen[:20]!r})" if seen
                               else f"has no record of where on {PS.host(page)} it was")
                            + " — only the logo in their own site's header is shown as their logo (never a badge, a "
                            "partner's or a directory's): download it again with fetch_images.py --logo, which checks; "
                            + seal_instead)
                elif elsewhere:
                    sp.warn(f"hero.mark.logo: {src} was served from {PS.host(elsewhere[0])}, not from their own site "
                            f"({PS.host(website)}) or its site builder's uploads — a badge, a directory's or a vector "
                            f"library's file is not their logo; {seal_instead}")
                elif twin:
                    sp.warn(f"hero.mark.logo: {src} is the same file as {_beside(sp, twin)} — another "
                            f"business's logo is never shown as theirs; {seal_instead}")
                else:
                    try:
                        mark = M3.from_svg(f)
                        source = src
                    except Exception as e:
                        sp.warn(f"hero.mark.logo: {src} {_why(e)} — {seal_instead}")
                    else:
                        ar = mark["w"] / mark["h"]
                        if ar > 6 or ar < 0.5:
                            # Measured on a 320 px phone: a 12:1 wordmark is 9–16 px tall in the hero, an 8:1 one
                            # 15–26 px — a smudge, and on a framed photo it hangs off the edge. The seal reads.
                            sp.warn(f"hero.mark.logo: {src} is " + (f"{ar:.0f}:1" if ar > 6 else f"1:{1 / ar:.0f}")
                                    + " — too " + ("wide" if ar > 6 else "tall") + " to be read at the size the hero gives "
                                    f"the mark on a phone; {seal_instead} (their logo can still go in the page as a picture)")
                            mark, source = None, ""
                        elif mark.get("note") and not (colors == "own" and material in ("matte", "glass")):
                            sp.warn(f"hero.mark.logo: {mark['note']}")
    if not on:
        return None
    if mark is None:
        face = M3.FACE.get(fonts_key, "fraunces")
        want = ""
        if isinstance(m.get("initials"), str):
            want = m["initials"].strip()
        elif m.get("initials") is not None:
            sp.warn(f"hero.mark.initials {m['initials']!r}: 1–3 letters in quotes (\"BO\") — the seal carries the name's own initials")
        if want:
            try:
                mark = M3.seal(name, face, want)
            except Exception as e:
                sp.warn(f"hero.mark.initials {want!r} cannot be set (1–3 of A–Z, 0–9, &) — the seal carries the name's own initials")
            else:
                if mark["label"] != re.sub(r"[^A-Z0-9&]", "", _fold(want).upper()):
                    sp.warn(f"hero.mark.initials {want!r} was set as {mark['label']!r} (1–3 of A–Z, 0–9, &)")
        if mark is None:
            try:
                mark = M3.seal(name, face)
            except Exception as e:
                sp.warn(f"hero.mark: {_why(e)} — no mark on this page")
                return None
            note = getattr(M3, "initials_note", lambda n: "")(name)
            if note:
                sp.warn(f"hero.mark: {note} — set hero.mark.initials if other letters suit them better")
    own = colors == "own" and mark["kind"] == "logo" and material in ("matte", "glass")
    what = f"{name} logo" if mark["kind"] == "logo" else f"{name} seal"
    # The canvas is not a tab stop and has no name until the 3D mark is really on screen: the loader gives it
    # both when it goes live and takes them back if the context is lost (a 3D mark is never announced where none is).
    # One frame for both pictures: the flat stand-in is drawn in it and the runtime shows it at rest (mark.frame).
    fw, fh = mark_frame(mark)
    flat = re.sub(r'viewBox="[^"]*"', f'viewBox="{-fw / 2:g} {-fh / 2:g} {fw:g} {fh:g}"', M3.flat_svg(mark, material, brand, own), count=1)
    data = M3.to_json(mark)
    data = '{' + f'"frame":[{fw:g},{fh:g}],' + data[1:] if data.startswith("{") else data
    html_ = (f'<div class="mark3d" data-mark3d="3d/logo3d.js" data-kind="{mark["kind"]}" data-material="{material}" '
             f'data-color="{E(brand)}"' + (' data-own="1"' if own else "")
             + f' data-label="{E("The " + what + " in 3D. Drag it, or use the arrow keys, to turn it.")}"'
             + f' style="--ar:{fw / fh:.3f}">'
             + flat
             + '<canvas aria-hidden="true" hidden></canvas>'
             + f'<script type="application/json">{data}</script></div>')
    return {"html": html_, "kind": mark["kind"], "material": material, "label": mark["label"], "source": source, "page": page,
            "seen": seen if mark["kind"] == "logo" else "", "wants_logo": bool(m.get("logo")), "ar": fw / fh}


def r_hero(sp: Spec, d: dict, mark: dict | None = None) -> tuple[str, str]:
    h = d.get("hero") or {}
    sp.keys(h, HERO_KEYS, "hero")
    stage = mark["html"] if mark else ""
    has3d = " has3d" if mark else ""
    # A round or square mark has the hero's top corner on a desktop, as large as the strip beside the widest
    # headline allows (the mark is given the headline's own face and size, so 14ch means the same to both) and
    # never under 80 px, which fits in the padding above the copy. A wider or taller one stays in that padding.
    # Either way nothing can run under it, at any text size, and the copy is laid out as it is without it. (The
    # desktop rules are asked for in em, and the large corner size of the hero's own width in rem, so a reader
    # whose browser is set to large text, or whose page has an enlarged root font, gets the small mark.)
    # The label keeps clear of the corner mark by the mark's own width (--mar is its ratio), no more. A type
    # hero takes two columns by its own width in rem too, so with enlarged text it keeps one column.
    corner = " m-corner" if mark and 0.8 <= mark["ar"] <= 1.1 else ""
    im = sp.image({"src": h["image"], "alt": h.get("alt"), "focus": h.get("focus")}, "hero") if h.get("image") else None
    want = str(h.get("style") or "auto")
    if want not in ("auto", "full", "framed", "type"):
        sp.err(f"hero.style {want!r}: auto, full, framed or type")
    size = (im or {}).get("_size")
    if want != "auto":
        style = want if (im or want == "type") else "type"
    elif not im:
        style = "type"
    elif not size:
        style = "framed"
    elif size[0] >= 1200:
        style = "full"
    elif size[0] >= 480:
        style = "framed"
    else:
        style = "type"
        sp.warn(f"hero: {h['image']} is {size[0]} px wide — too small to carry the page; a type-led hero is used. "
                f"Look for the original (srcset, wp-json media, Wayback, their Facebook) and rebuild")
    if style == "full" and size and size[0] < 1200:
        sp.warn(f"hero: {h['image']} is {size[0]} px wide, full-bleed will look soft on a desktop; style auto would frame it")
    if im and style == "framed" and size and size[0] < 1200:
        sp.warn(f"hero: {h['image']} is {size[0]} px wide — framed beside the type (a 1200 px original would go full-bleed)")
    lines = h.get("lines") or [d.get("name")]
    if not isinstance(lines, list):
        lines = [lines]
    h1 = "".join(f'<span class="ln"><span>{R(l)}</span></span>' for l in lines[:3])
    mar = f' style="--mar:{mark["ar"]:.3f}"' if corner and style == "full" else ""
    label = f'<div class="label"{mar}>{R(h.get("label") or d.get("place"))}</div>'
    text = f'<p>{R(h["text"])}</p>' if h.get("text") else ""
    btns = buttons(sp, h.get("buttons"), "hero")
    if style == "full":
        # The mark is out of the flow on a photo hero (a corner of the hero, a corner of the framed photo): it
        # never takes a row above the headline, so the first screen holds what it held without it.
        return (f'<header class="hero full{has3d}{corner}">{img_tag(im, lazy=False)}{stage}<div class="wrap">{label}<h1>{h1}</h1>'
                f'{text}{btns}</div></header>'), style
    if style == "framed":
        fw = min(640, max(320, int(size[0] * 1.1))) if size else 560
        return (f'<header class="hero framed{has3d}"><div class="wrap"><div class="copy">{label}<h1>{h1}</h1>{text}{btns}</div>'
                f'<figure style="--fw:{fw}px">{img_tag(im, lazy=False)}{stage}</figure></div></header>'), style
    if mark:   # no photo to carry the page: the mark is its picture, large, beside the type
        return (f'<header class="hero type has3d"><div class="wrap"><div class="copy">{label}<h1>{h1}</h1>{text}{btns}</div>'
                f'{stage}</div></header>'), style
    return f'<header class="hero type"><div class="wrap">{label}<h1>{h1}</h1>{text}{btns}</div></header>', style


CSS = r"""
:root{--dark:@@dark@@;--accent:@@accent@@;--accent-d:@@accent_d@@;--hi:@@hi@@;--tint:@@tint@@;--cream:@@cream@@;--paper:@@paper@@;--ink:@@ink@@;--mute:@@mute@@;--second:@@second@@;--line:@@line@@}
*{box-sizing:border-box;margin:0;padding:0}
html{scroll-behavior:smooth}
body{background:var(--paper);color:var(--ink);font-family:@@body@@;font-size:17px;line-height:1.65;-webkit-font-smoothing:antialiased;overflow-x:hidden}
img{display:block;max-width:100%;height:auto}
a{color:inherit}
h1,h2,h3{font-family:@@display@@;font-weight:@@weight@@;line-height:1.04;letter-spacing:-.01em;@@case@@}
em{font-style:@@em@@}
.wrap{max-width:1180px;margin:0 auto;padding:0 24px}
.wrap.narrow{max-width:820px}
.label{font-size:.72rem;letter-spacing:.26em;text-transform:uppercase;color:var(--accent);font-weight:700}
nav{position:sticky;top:0;z-index:20;background:@@nav@@;-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}
nav .wrap{display:flex;justify-content:space-between;align-items:center;height:64px;gap:20px}
.brand{font-family:@@display@@;font-size:1.3rem;text-decoration:none;color:var(--dark);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;@@case@@}
.brand span{color:var(--accent);font-style:@@em@@}
nav ul{display:flex;gap:28px;list-style:none;font-size:.76rem;letter-spacing:.14em;text-transform:uppercase;font-weight:700;white-space:nowrap}
nav ul a{text-decoration:none;color:var(--mute)}nav ul a:hover{color:var(--ink)}
.navcta{display:none;text-decoration:none;font-weight:700;color:var(--accent);font-size:.9rem;white-space:nowrap}
@media(max-width:860px){nav ul{display:none}.navcta{display:inline-flex;min-height:44px;align-items:center}}

.hero{position:relative;min-height:calc(92vh - 64px);display:flex;align-items:flex-end;color:#fff;overflow:hidden;background:var(--dark)}
.hero .wrap{position:relative;z-index:2;padding-top:100px;padding-bottom:70px;width:100%}
.hero .label{color:var(--hi)}
.hero h1{font-size:calc(@@scale@@ * clamp(2.9rem,8vw,6.9rem));margin:18px 0 22px;max-width:14ch}
.hero h1 .ln{display:block;overflow:hidden;padding-bottom:.08em}
.hero h1 .ln>span{display:block;transform:translateY(108%);animation:rise 1.2s cubic-bezier(.2,.7,.2,1) forwards}
.hero h1 .ln:nth-child(2)>span{animation-delay:.18s}.hero h1 .ln:nth-child(3)>span{animation-delay:.36s}
.hero h1 em{color:var(--hi)}
.hero p{font-size:1.15rem;max-width:37rem;color:rgba(255,255,255,.9);opacity:0;animation:fade 1.2s .6s ease forwards}
.hero .btns{opacity:0;animation:fade 1.2s .8s ease forwards}
.hero.full>img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;transform:scale(1.12);animation:settle 3.2s cubic-bezier(.2,.7,.2,1) forwards}
.hero.full:after{content:"";position:absolute;inset:0;background:linear-gradient(90deg,rgba(@@dark_rgb@@,.62),rgba(@@dark_rgb@@,.18) 55%,transparent 75%),linear-gradient(180deg,rgba(@@dark_rgb@@,.3),rgba(@@dark_rgb@@,.1) 35%,rgba(@@dark_rgb@@,.9))}
@media(max-width:860px){.hero.full:after{background:linear-gradient(180deg,rgba(@@dark_rgb@@,.35),rgba(@@dark_rgb@@,.25) 30%,rgba(@@dark_rgb@@,.92) 75%)}}
.hero.framed{align-items:center}
.hero.framed .wrap{display:grid;grid-template-columns:1.05fr .95fr;gap:64px;align-items:center;padding-top:72px;padding-bottom:80px}
.hero.framed figure{position:relative;justify-self:end;width:100%;max-width:var(--fw,560px)}
.hero.framed figure:before{content:"";position:absolute;inset:16px -16px -16px 16px;border:1px solid var(--hi);opacity:.45}
.hero.framed figure img{position:relative;width:100%;clip-path:inset(0 0 100% 0);animation:curtain 1.4s .2s cubic-bezier(.7,0,.2,1) forwards;box-shadow:0 30px 60px rgba(0,0,0,.35)}
@media(max-width:900px){.hero.framed .wrap{grid-template-columns:1fr;gap:36px;padding-top:36px}.hero.framed figure{justify-self:start;order:-1;max-width:min(100%,var(--fw,560px))}.hero.framed figure:before{inset:10px -8px -10px 10px}}
.hero.type{align-items:center;background:radial-gradient(110% 90% at 85% 0%,rgba(@@accent_rgb@@,.38),transparent 62%),var(--dark)}
.hero.type .wrap{padding-top:96px;padding-bottom:96px}
.hero.type h1{font-size:calc(@@scale@@ * clamp(3.1rem,9.5vw,8.2rem));max-width:13ch}
.mark3d{position:relative;z-index:3;aspect-ratio:var(--ar,1);width:min(var(--mw,100%),calc(var(--mh,80px) * var(--ar,1)));height:auto;margin:0}
.mark3d>svg,.mark3d>canvas{position:absolute;inset:0;width:100%;height:100%;display:block}
.mark3d>canvas[hidden]{display:none}
.mark3d>svg{inset:2px;width:calc(100% - 4px);height:calc(100% - 4px);filter:drop-shadow(0 8px 16px rgba(0,0,0,.4));transition:opacity .5s ease}
.mark3d>canvas{opacity:0;transition:opacity .6s ease;outline-offset:4px;-webkit-tap-highlight-color:transparent}
.mark3d.is-live>canvas{opacity:1}.mark3d.is-live>svg{opacity:0}
.hero.full>.mark3d,.hero.type.has3d .mark3d{position:absolute;left:20px;top:10px;--mw:min(calc(100% - 40px),360px)}
.hero.full>.mark3d{left:max(20px,calc(50% - 570px))}
.hero.type.has3d .mark3d{top:8px}
.hero.framed figure .mark3d{position:absolute;left:-18px;bottom:-26px;--mh:clamp(72px,9vw,124px);--mw:60%}
@media(min-width:901px){.hero.framed figure .mark3d{left:auto;right:-18px;bottom:auto;top:-26px}}
@media(max-height:500px){.hero.framed figure .mark3d{bottom:auto;top:-18px}}
.hero.full>.mark3d[data-kind="seal"]:before,.hero.framed figure .mark3d[data-kind="seal"]:before{content:"";position:absolute;inset:1%;border-radius:50%;background:radial-gradient(closest-side,rgba(6,8,12,.5) 0,rgba(6,8,12,.46) 72%,rgba(6,8,12,0) 100%);pointer-events:none;transition:opacity .25s ease}
.mark3d[data-kind="seal"]:active:before{opacity:.3}
.hero.full.m-corner{container-type:inline-size}
@media(min-width:68.75em){.hero.full>.mark3d{left:auto;right:max(24px,calc(50% - 566px));--mw:min(36%,460px)}
@container (min-width:68.75rem){.hero.full.m-corner .label{max-width:calc(100% - clamp(120px,20vh,200px) * var(--mar,1.1) - 24px)}
.hero.full.m-corner>.mark3d{top:14px;font-family:@@display@@;font-weight:@@weight@@;font-size:calc(@@scale@@ * clamp(2.9rem,8vw,6.9rem));--mh:max(80px,min(clamp(120px,20vh,200px),calc(min(100vw - 48px,1132px) - 14ch - 40px)))}}}
.hero.type.has3d{container-type:inline-size}
@media(min-height:40em){@container (min-width:63rem){.hero.type.has3d .wrap{display:grid;grid-template-columns:1.25fr .75fr;gap:48px;align-items:center}
.hero.type.has3d .mark3d{position:relative;left:auto;top:auto;--mw:min(100%,500px);--mh:min(62vh,520px);justify-self:end}
.hero.type.has3d h1{font-size:calc(@@scale@@ * clamp(2.8rem,6.2vw,5.4rem))}}}
@keyframes settle{to{transform:scale(1)}}@keyframes rise{to{transform:none}}@keyframes fade{to{opacity:1}}@keyframes curtain{to{clip-path:inset(0 0 0 0)}}

.btns{display:flex;flex-wrap:wrap;gap:12px;margin-top:30px}
.btn{display:inline-flex;align-items:center;justify-content:center;min-height:50px;padding:0 26px;background:var(--accent);color:#fff;text-decoration:none;font-weight:700;font-size:.8rem;letter-spacing:.12em;text-transform:uppercase;text-align:center}
.btn:hover{background:var(--accent-d)}
.btn.line{background:none;border:1px solid currentColor;color:inherit}
.btn.line:hover{background:rgba(127,127,127,.12)}
.btn.dark{background:var(--dark)}
.mt{margin-top:36px}

.nums{background:var(--dark);color:rgba(255,255,255,.86)}
.nums .wrap{display:grid}
.nums .n1{grid-template-columns:1fr}.nums .n2{grid-template-columns:repeat(2,1fr)}.nums .n3{grid-template-columns:repeat(3,1fr)}.nums .n4{grid-template-columns:repeat(4,1fr)}
.nums .wrap>div{padding:38px 24px;border-left:1px solid rgba(255,255,255,.1)}
.nums .wrap>div:first-child{border-left:0;padding-left:0}
.nums b{display:block;font-family:@@display@@;font-weight:@@weight@@;font-size:clamp(2rem,3.6vw,3rem);color:var(--hi);line-height:1}
.nums span{display:block;margin-top:10px;font-size:.9rem;max-width:15rem;opacity:.82}
@media(max-width:860px){.nums .n3,.nums .n4{grid-template-columns:1fr 1fr}.nums .wrap>div{padding:26px 16px}.nums .wrap>div:nth-child(3){border-left:0;padding-left:0}.nums .wrap>div:nth-child(n+3){border-top:1px solid rgba(255,255,255,.1)}}

section{padding:112px 0}
@media(max-width:860px){section{padding:72px 0}}
h2{font-size:calc(@@scale@@ * clamp(2.2rem,4.8vw,3.8rem));margin:14px 0 22px}
h2 em{color:var(--accent)}
p+p{margin-top:16px}
.mute{color:var(--mute)}
.intro{max-width:46rem}
.rv{opacity:0;transform:translateY(26px);transition:opacity 1.1s ease,transform 1.1s cubic-bezier(.2,.7,.2,1)}
.rv.in{opacity:1;transform:none}
.tone-cream{background:var(--cream)}
.tone-dark{background:var(--dark);color:rgba(255,255,255,.9);--h3c:#fff}
.tone-second{background:var(--second);color:rgba(255,255,255,.9);--h3c:#fff}
.tone-dark .label,.tone-second .label,.tone-dark h2 em,.tone-second h2 em{color:var(--hi)}
.tone-dark .mute,.tone-second .mute{color:rgba(255,255,255,.74)}

.two{display:grid;grid-template-columns:1.05fr 1fr;gap:76px;align-items:center}
@media(max-width:900px){.two{grid-template-columns:1fr;gap:40px}}
.two img{width:100%;object-fit:cover}
.stack{position:relative}
.stack .b{position:absolute;right:-24px;bottom:-40px;width:40%;border:8px solid var(--paper);box-shadow:0 20px 40px rgba(0,0,0,.18)}
.tone-cream .stack .b{border-color:var(--cream)}.tone-dark .stack .b{border-color:var(--dark)}.tone-second .stack .b{border-color:var(--second)}
@media(max-width:900px){.stack .b{right:-8px;bottom:-26px;border-width:6px}.stack{margin-bottom:26px}}
.people{display:grid;grid-template-columns:1fr 1fr;gap:18px 26px;margin-top:28px}
.people div{border-top:1px solid var(--line);padding-top:12px}
.tone-dark .people div,.tone-second .people div{border-color:rgba(255,255,255,.18)}
.people b{font-family:@@display@@;font-weight:600;font-size:1.1rem;display:block}
.people span{font-size:.92rem;color:var(--mute)}
@media(max-width:540px){.people{grid-template-columns:1fr}}

.cards{display:grid;gap:22px;margin-top:50px}
.cards.c1{grid-template-columns:1fr;max-width:560px}.cards.c2{grid-template-columns:repeat(2,1fr)}.cards.c3{grid-template-columns:repeat(3,1fr)}.cards.c4{grid-template-columns:repeat(4,1fr)}
.cards article{background:#fff;border:1px solid var(--line);display:flex;flex-direction:column;color:var(--ink)}
.cards article.noimg{border-top:3px solid var(--accent)}
.cards .ph{overflow:hidden;aspect-ratio:4/3;background:var(--tint)}
.cards .ph img{width:100%;height:100%;object-fit:cover;transition:transform 1.3s cubic-bezier(.2,.7,.2,1)}
.cards article:hover .ph img{transform:scale(1.05)}
.cards .tx{padding:20px 20px 24px;display:flex;flex-direction:column;flex:1}
.cards .price{font-family:@@display@@;font-size:2rem;color:var(--accent);line-height:1}
.cards .price small{font-family:@@body@@;font-size:.8rem;color:var(--mute);letter-spacing:.06em}
.cards .tx h3{font-size:calc(@@scale@@ * 1.4rem);margin:10px 0 8px;color:var(--dark)}
.cards .tx h3:first-child{margin-top:0}
.cards p{font-size:.93rem;color:var(--mute)}
.cards .meta{margin-top:auto;padding-top:14px;font-size:.78rem;letter-spacing:.12em;text-transform:uppercase;font-weight:700;color:var(--accent)}
@media(max-width:1000px){.cards.c3,.cards.c4{grid-template-columns:1fr 1fr}}
@media(max-width:560px){.cards.c2,.cards.c3,.cards.c4{grid-template-columns:1fr}}

.band{position:relative;min-height:78vh;display:flex;align-items:center;color:#fff;overflow:hidden;background:var(--dark);padding:0}
.band>img{position:absolute;inset:-12% 0;width:100%;height:124%;object-fit:cover;will-change:transform}
.band:after{content:"";position:absolute;inset:0;background:linear-gradient(90deg,rgba(@@dark_rgb@@,.92),rgba(@@dark_rgb@@,.6) 55%,rgba(@@dark_rgb@@,.15))}
.band .wrap{position:relative;z-index:2;width:100%;padding-top:96px;padding-bottom:96px}
.band .in{max-width:34rem}
.band .label,.band h2 em{color:var(--hi)}
.band p{color:rgba(255,255,255,.88)}
@media(max-width:860px){.band:after{background:linear-gradient(180deg,rgba(@@dark_rgb@@,.55),rgba(@@dark_rgb@@,.92))}}
.ticks{list-style:none;margin-top:24px}
.ticks li{padding:12px 0 12px 30px;border-top:1px solid rgba(255,255,255,.16);position:relative}
.ticks li:before{content:"";position:absolute;left:0;top:23px;width:14px;height:2px;background:var(--hi)}

.s-chips .grid{display:grid;grid-template-columns:1.2fr 1fr;gap:60px;align-items:start;margin-top:20px}
@media(max-width:900px){.s-chips .grid{grid-template-columns:1fr;gap:36px}}
.pics{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.pics figure{position:relative;overflow:hidden;background:var(--tint);aspect-ratio:1/1}
.pics figure.w{grid-column:span 2;aspect-ratio:16/9}
.pics img{width:100%;height:100%;object-fit:cover}
figcaption{position:absolute;left:0;right:0;bottom:0;padding:36px 14px 12px;color:#fff;font-size:.85rem;line-height:1.4;background:linear-gradient(180deg,transparent,rgba(0,0,0,.72))}
.flav h3{font-size:calc(@@scale@@ * 1.25rem);margin:26px 0 10px;color:var(--h3c,var(--dark))}
.flav h3:first-child{margin-top:0}
.chips{display:flex;flex-wrap:wrap;gap:8px;list-style:none}
.chips li{border:1px solid var(--line);padding:6px 12px;font-size:.88rem;background:#fff;color:var(--ink)}
.chips.dark li{background:var(--dark);color:var(--hi);border-color:var(--dark)}

.list{list-style:none;margin-top:22px;columns:2;column-gap:28px}
.list li{padding:9px 0;border-top:1px solid var(--line);break-inside:avoid;font-size:.95rem}
.tone-dark .list li,.tone-second .list li{border-color:rgba(255,255,255,.18)}
@media(max-width:540px){.list{columns:1}}
.note{margin-top:22px}

.menu{display:grid;grid-template-columns:repeat(2,1fr);gap:34px 64px;margin-top:44px}
.menu.one{grid-template-columns:1fr;max-width:760px}
@media(max-width:860px){.menu{grid-template-columns:1fr}}
.menu h3{font-size:calc(@@scale@@ * 1.5rem);margin-bottom:8px;color:var(--h3c,var(--dark))}
.menu ul{list-style:none}
.menu li{padding:12px 0;border-top:1px solid var(--line)}
.tone-dark .menu li,.tone-second .menu li{border-color:rgba(255,255,255,.16)}
.menu .row{display:flex;gap:12px;align-items:baseline}
.menu .row b{font-weight:700}
.menu .row i{flex:1;border-bottom:1px dotted currentColor;opacity:.35;transform:translateY(-4px)}
.menu .row span{font-family:@@display@@;color:var(--accent);white-space:nowrap;font-size:1.1rem}
.tone-dark .menu .row span,.tone-second .menu .row span{color:var(--hi)}
.menu p{font-size:.92rem;color:var(--mute);margin-top:4px}

.quotes{display:grid;grid-template-columns:1fr 1fr;gap:28px;margin-top:44px}
.quotes.q1{grid-template-columns:1fr;max-width:760px}
.quotes.q3{grid-template-columns:repeat(3,1fr)}
@media(max-width:960px){.quotes.q3{grid-template-columns:1fr}}
@media(max-width:860px){.quotes{grid-template-columns:1fr}}
blockquote{background:#fff;border:1px solid var(--line);padding:34px 32px;position:relative;color:var(--ink)}
blockquote:before{content:"\201C";position:absolute;top:-6px;left:24px;font-family:@@display@@;font-size:5rem;color:var(--accent);line-height:1}
blockquote p{font-family:@@quote@@;font-size:1.2rem;line-height:1.5;color:var(--dark)}
blockquote cite{display:block;margin-top:16px;font-style:normal;font-size:.8rem;letter-spacing:.16em;text-transform:uppercase;color:var(--mute);font-weight:700}
.awards{display:grid;grid-template-columns:repeat(4,1fr);margin-top:44px;border-top:1px solid var(--line)}
.awards div{padding:24px 22px 26px 0}
.awards b{display:block;font-family:@@display@@;font-weight:600;font-size:1.12rem;color:var(--h3c,var(--dark));margin-bottom:6px}
.awards span{font-size:.9rem;color:var(--mute)}
@media(max-width:860px){.awards{grid-template-columns:1fr 1fr}}

.gal{display:grid;grid-template-columns:repeat(6,1fr);grid-auto-rows:210px;gap:14px;margin-top:46px}
.gal figure{position:relative;overflow:hidden;background:var(--tint)}
.gal img{width:100%;height:100%;object-fit:cover;transition:transform 1.4s cubic-bezier(.2,.7,.2,1)}
.gal figure:hover img{transform:scale(1.05)}
.gal.m5 .g1{grid-column:span 4;grid-row:span 2}.gal.m5 .g2{grid-column:span 2;grid-row:span 2}.gal.m5 .g3,.gal.m5 .g4,.gal.m5 .g5{grid-column:span 2}
.gal.m3 .g1{grid-column:span 4;grid-row:span 2}.gal.m3 .g2,.gal.m3 .g3{grid-column:span 2}
.gal.even{grid-template-columns:repeat(3,1fr);grid-auto-rows:260px}
.gal.even.c2{grid-template-columns:repeat(2,1fr);grid-auto-rows:320px}
@media(max-width:860px){.gal,.gal.even,.gal.even.c2{grid-template-columns:1fr 1fr;grid-auto-rows:180px}.gal figure{grid-column:span 1!important;grid-row:span 1!important}.gal.m5 .g1,.gal.m3 .g1{grid-column:span 2!important;grid-row:span 2!important}}

.vgrid{display:grid;grid-template-columns:1.1fr 1fr;gap:60px;margin-top:20px;align-items:start}
@media(max-width:900px){.vgrid{grid-template-columns:1fr;gap:36px}}
dl{display:grid;grid-template-columns:120px 1fr;gap:14px 20px}
dt{font-size:.72rem;letter-spacing:.2em;text-transform:uppercase;color:var(--mute);padding-top:4px}
dd a{color:var(--accent);font-weight:700;text-decoration:none}
.tone-dark dd a,.tone-second dd a{color:var(--hi)}
@media(max-width:420px){dl{grid-template-columns:1fr;gap:4px}dd{margin-bottom:12px}}
.card{background:var(--dark);color:rgba(255,255,255,.88);padding:34px}
.tone-dark .card{background:rgba(255,255,255,.06)}
.card h3{font-size:calc(@@scale@@ * 1.6rem);margin-bottom:12px;color:#fff}
.card .btns{margin-top:24px}
.card .btn.line{color:#fff}
.map{width:100%;height:320px;border:0;margin-top:40px;display:block;background:var(--tint)}
.mapcol .map{margin-top:0;height:100%;min-height:340px}

footer{background:@@footer@@;color:rgba(255,255,255,.66);font-size:.85rem;padding:30px 0}
footer .wrap{display:flex;justify-content:space-between;gap:20px;flex-wrap:wrap}
.callbar{display:none}
@media(max-width:860px){.callbar{display:grid;position:fixed;left:0;right:0;bottom:0;z-index:30}.callbar.cb1{grid-template-columns:1fr}.callbar.cb2{grid-template-columns:1fr 1fr}.callbar a{display:flex;align-items:center;justify-content:center;min-height:56px;background:var(--accent);color:#fff;text-decoration:none;font-weight:700;font-size:.82rem;letter-spacing:.1em;text-transform:uppercase}.callbar a+a{background:var(--dark)}body.has-cb footer{padding-bottom:86px}}
@media(prefers-reduced-motion:reduce){.hero.full>img,.hero h1 .ln>span,.hero p,.hero .btns,.hero.framed figure img{animation:none;transform:none;opacity:1;clip-path:none}.mark3d>svg,.mark3d>canvas{transition:none}.rv{opacity:1;transform:none;transition:none}[data-par]{transform:none!important}}
"""

JS = r"""(function(){var els=document.querySelectorAll('.rv');
if(!('IntersectionObserver' in window)){els.forEach(function(e){e.classList.add('in')});}
else{var io=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){e.target.classList.add('in');io.unobserve(e.target)}})},{threshold:.12});els.forEach(function(e){io.observe(e)})}
if(window.matchMedia('(prefers-reduced-motion: reduce)').matches)return;
var ps=[].slice.call(document.querySelectorAll('[data-par]'));if(!ps.length)return;var t=false;
function u(){var h=window.innerHeight;ps.forEach(function(p){var r=p.parentNode.getBoundingClientRect();if(r.bottom>0&&r.top<h){var k=(r.top+r.height/2-h/2)/h;p.style.transform='translateY('+(k*-8)+'%)'}});t=false}
window.addEventListener('scroll',function(){if(!t){t=true;requestAnimationFrame(u)}},{passive:true});u()})();"""


# The 3D mark's loader: the flat mark is already on the page; three.js is fetched only where it can draw (the
# canvas is asked for its WebGL 2 context then — the one the runtime goes on to use, so it is made once), only
# once the page has loaded and the hero is still near the screen (a page opened at #visit scrolls away first),
# and never on a data-saving or 2G connection. The canvas is a tab stop with a name only while the 3D mark shows.
JS_MARK = r"""const stage=document.querySelector('[data-mark3d]'),net=navigator.connection||{};
if(stage&&!net.saveData&&!/(^|-)2g$/.test(net.effectiveType||'')){
const canvas=stage.querySelector('canvas'),data=stage.querySelector('script[type="application/json"]');
const webgl2=()=>{try{return !!canvas.getContext('webgl2',{alpha:true,depth:true,stencil:false,antialias:true,premultipliedAlpha:true,preserveDrawingBuffer:false,powerPreference:'high-performance'})}catch(e){return false}};
const idle=(fn)=>('requestIdleCallback' in window?requestIdleCallback(fn,{timeout:1500}):setTimeout(fn,250));
let held=false;
const unhold=()=>{stage.removeEventListener('blur',unhold);stage.removeAttribute('tabindex');stage.removeAttribute('role');stage.removeAttribute('aria-label')};
const live=(on)=>{stage.classList.toggle('is-live',on);
if(on){canvas.tabIndex=0;canvas.setAttribute('role','img');canvas.setAttribute('aria-label',stage.dataset.label||'');canvas.removeAttribute('aria-hidden');if(held&&document.activeElement===stage)canvas.focus({preventScroll:true});held=false;unhold()}
else{if(document.activeElement===canvas){held=true;stage.tabIndex=-1;stage.setAttribute('role','img');stage.setAttribute('aria-label',(stage.dataset.label||'').replace(/ in 3D\..*$/,''));stage.focus({preventScroll:true});stage.addEventListener('blur',unhold)}canvas.removeAttribute('tabindex');canvas.removeAttribute('role');canvas.removeAttribute('aria-label');canvas.setAttribute('aria-hidden','true')}};
const off=()=>{canvas.hidden=true;live(false)};
const load=()=>{if(!webgl2())return;canvas.hidden=false;
import('./'+stage.dataset.mark3d).then(({mountLogo})=>mountLogo(canvas,{mark:JSON.parse(data.textContent),material:stage.dataset.material,color:stage.dataset.color,ownColors:stage.dataset.own==='1',
follow:stage.closest('.hero'),view:matchMedia('(prefers-reduced-motion: reduce)').matches?'hero':'front',
onReady(){live(true)},onLost(){live(false)},onFail:off})).catch(off)};
let io=null,near=!('IntersectionObserver' in window),busy=false;
const kick=()=>{if(busy||!near||document.readyState!=='complete')return;busy=true;setTimeout(()=>idle(()=>{if(!near){busy=false;return}if(io)io.disconnect();load()}),location.hash?1200:0)};
if(!near){io=new IntersectionObserver((es)=>{near=es[es.length-1].isIntersecting;kick()},{rootMargin:'300px 0px'});io.observe(stage)}
if(document.readyState==='complete')kick();else addEventListener('load',kick,{once:true})}"""


def _brand(d: dict) -> str:
    b = d.get("brand")
    if isinstance(b, list) and b:
        first = R(b[0])
        rest = " ".join(str(x) for x in b[1:])
        return first + (f" <span>{R(rest)}</span>" if rest else "")
    words = str(d.get("name") or "").split()
    if len(words) >= 2:
        return R(" ".join(words[:-1])) + f" <span>{R(words[-1])}</span>"
    return R(d.get("name"))


def build(spec_path: Path, write: bool = True) -> tuple[int, Spec, str]:
    try:
        raw = spec_path.read_text()
        if spec_path.suffix.lower() in (".yaml", ".yml"):
            import yaml
            data = yaml.safe_load(raw) or {}
        else:
            data = json.loads(raw)
    except Exception as e:
        sp = Spec(spec_path, {})
        sp.err(f"cannot read the spec: {type(e).__name__}: {str(e)[:160]}")
        return 2, sp, ""
    sp = Spec(spec_path, data)
    if not isinstance(data, dict):
        sp.err("the spec must be an object")
        return 2, sp, ""
    sp.keys(data, TOP_KEYS, "spec")
    name = str(data.get("name") or "").strip()
    place = str(data.get("place") or "").strip()
    if not name:
        sp.err("spec.name: the business name, exactly as they spell it")
    if not place:
        sp.err("spec.place: their town and state (\"Donahue, Iowa\")")
    if "domain" in data:
        # their own domain that no longer opens — send_queue.py counts it as a site for the no-site share, so a
        # placeholder ("n/a", "TBD"), an address or a shared host must never pass as one
        dom = str(data.get("domain") or "").strip().lower()
        dom = re.sub(r"^https?://", "", dom).split("/")[0]
        dom = dom[4:] if dom.startswith("www.") else dom
        if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}", dom or "-"):
            sp.err(f"spec.domain: {str(data.get('domain'))[:60]!r} is not a domain — their own domain that no longer "
                   f"opens, bare (\"theirfarm.com\"), or leave the key out")
    site = data.get("website")
    if site is not None and (not isinstance(site, str) or not re.match(r"^https?://", site) or not HREF_OK.match(site)
                             or PS.NOT_THEIRS.search(site)):
        sp.err(f"spec.website {site!r}: their own site, as https://their-domain.com")
    listings = data.get("listings")
    if listings is not None and (not isinstance(listings, list) or any(
            not isinstance(x, str) or not re.match(r"^https?://", x) or not HREF_OK.match(x) or PS.NOT_THEIRS.search(x)
            for x in listings)):
        sp.err("spec.listings: a list of their own pages as https:// links (their Facebook page, Google listing, "
               "Yelp page, a directory page about them)")
    for where, text in _walk_text(data):
        if PLACEHOLDER.search(text):
            sp.err(f"{where}: placeholder text ({PLACEHOLDER.search(text).group(0)!r}) — every word on the page is theirs or about them")
    fonts_key = str(data.get("fonts") or "fraunces-karla")
    if fonts_key not in FONTS:
        sp.err(f"spec.fonts {fonts_key!r}: one of {', '.join(FONTS)} (--fonts)")
        fonts_key = "fraunces-karla"
    F = FONTS[fonts_key]
    try:
        pal = palette(data)
    except ValueError as e:
        sp.err(f"spec.palette: {e}")
        pal = palette({})
    if pal["_changed"]:
        sp.warn(f"palette: the accent was darkened to {pal['accent']} so white type on buttons stays readable (WCAG AA)")

    mark = hero_mark(sp, data, fonts_key, pal)
    hero_html, hero_style = r_hero(sp, data, mark)

    numbers = ""
    if data.get("numbers"):
        cells = "".join(f'<div><b>{R(x.get("big"))}</b><span>{R(x.get("text"))}</span></div>' for x in data["numbers"][:4])
        numbers = f'<div class="nums"><div class="wrap n{min(4, len(data["numbers"]))}">{cells}</div></div>'

    secs, nav, ids, has_visit = [], [], set(), False
    for i, s in enumerate(data.get("sections") or []):
        w = f"sections[{i}]"
        if not isinstance(s, dict):
            sp.err(f"{w}: must be an object")
            continue
        t = s.get("type")
        if t not in SECTION_KEYS:
            sp.err(f"{w}.type {t!r}: one of {', '.join(SECTION_KEYS)}")
            continue
        extra = {"image", "alt", "focus"} if t == "band" else set()
        sp.keys(s, SECTION_KEYS[t] | COMMON_KEYS | extra, w)
        sid = str(s.get("id") or (t if t not in ids else f"{t}-{i}"))
        if not ID_OK.match(sid) or sid in ids:
            sp.err(f"{w}.id {sid!r}: lowercase letters, digits and dashes, unique")
        ids.add(sid)
        tone = str(s.get("tone") or "paper")
        if tone not in TONES:
            sp.err(f"{w}.tone {tone!r}: one of {', '.join(sorted(TONES))}")
        if t == "visit":
            has_visit = True
            inner = r_visit(sp, s, w, name)
        else:
            inner = RENDER[t](sp, s, w)
        cls = "band" if t == "band" else f"tone-{tone} s-{t}"
        secs.append(f'<section id="{E(sid)}" class="{cls}">{inner}</section>')
        if s.get("nav"):
            nav.append((sid, s["nav"]))
    if len(secs) < 2:
        sp.err("spec.sections: at least two sections — a hero alone is not a site")
    if not has_visit:
        sp.err("spec.sections: a visit section is required — how to reach them is the one action every page needs")
    for tgt, where in sp.anchors:
        if tgt and tgt != "top" and tgt not in ids:
            sp.err(f"{where}: the link #{tgt} goes nowhere — no section has that id (sections: {', '.join(sorted(ids)) or 'none'})")

    cta = data.get("cta") or {}
    cta_html = ""
    if cta:
        h = sp.href(cta.get("href"), "cta")
        cta_html = f'<a class="navcta" href="{E(h)}">{R(cta.get("label"))}</a>'
    nav_html = (f'<nav><div class="wrap"><a class="brand" href="#top">{_brand(data)}</a>'
                + ("<ul>" + "".join(f'<li><a href="#{E(i)}">{R(l)}</a></li>' for i, l in nav) + "</ul>" if nav else "")
                + cta_html + "</div></nav>")

    cb = list(data.get("callbar") or [])
    if not cb:
        if cta:
            cb.append(cta)
        phone = next((s.get("phone") for s in data.get("sections") or [] if isinstance(s, dict) and s.get("type") == "visit" and s.get("phone")), "")
        if phone and not any(str(x.get("href", "")).startswith("tel:") for x in cb):
            cb.append({"label": "Call", "href": "tel:" + _tel(phone)})
    cb = cb[:2]
    cb_html = ""
    if cb:
        links = "".join(f'<a href="{E(sp.href(x.get("href"), "callbar"))}">{R(x.get("label"))}</a>' for x in cb)
        cb_html = f'<div class="callbar cb{len(cb)}">{links}</div>'

    foot = data.get("footer") or f"Design preview, built from {name}’s own words and photographs."
    footer = f'<footer><div class="wrap"><span>© {R(name)} · {R(place)}</span><span>{R(foot)}</span></div></footer>'

    files = list(dict.fromkeys(im["_file"] for im in sp.images))
    for f, other in PS.same_as_other_client(sp.dir, files).items():
        sp.err(f"{_beside(sp, f, inside=True)} is the same photo as {_beside(sp, other)} — another "
               f"business's picture never goes on their demo")

    site_for_class = str(data.get("website") or "")
    classes = {PS.provenance(str((im.get("_source") or {}).get("page") or ""), site_for_class) for im in sp.images}
    if sp.images and classes <= {"third-party", ""}:
        hosts = sorted({PS.host(str((im.get("_source") or {}).get("page") or "")) for im in sp.images} - {""})
        sp.warn(f"every photo on the page is from a directory listing about them ({', '.join(hosts)}) — theirs to show, "
                f"but not 'your own photos': the §0b demo line says 'from the photos on your {hosts[0] if hosts else 'directory'} "
                f"listing and your own words' (the queue holds an email that calls them their own)")
    if not sp.images:
        sp.warn("no photo of theirs on the page — it is type-led. Look once more (their Facebook page, Google Business Profile, "
                "Instagram, Yelp, the directory that listed them: fetch_images.py --page <their page>); if there is truly none "
                "anywhere, the page still goes out built from their facts and the EMAIL asks for three or four photos "
                "(CLOSING_PLAYBOOK §0b, the no-photos line) — Your Name, 2026-11-08. No photos AND no facts = not a prospect")
    elif len(sp.images) < 3:
        sp.warn(f"only {len(sp.images)} photo(s) on the page — their own photos are what sells it; look again "
                f"(their Facebook, Google Business Profile, Instagram, Yelp owner photos)")

    title = data.get("title") or f"{name} · {place}"
    desc = data.get("description") or ((data.get("hero") or {}).get("text") or f"{name}, {place}.")
    css = CSS
    tokens = dict(pal)
    tokens.update({"display": F["display"], "body": F["body"], "weight": str(F["weight"]),
                   "case": "text-transform:uppercase;letter-spacing:.01em" if F["upper"] else "",
                   "em": "italic" if F["italic"] else "normal", "scale": str(F["scale"]),
                   "quote": F["display"] if F["quote"] == "display" else F["body"]})
    for k, v in tokens.items():
        if not k.startswith("_"):
            css = css.replace(f"@@{k}@@", str(v))
    leftover = re.findall(r"@@\w+@@", css)
    if leftover:
        sp.err(f"internal: unfilled style tokens {leftover}")
    body_cls = ' class="has-cb"' if cb_html else ""
    page = ("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            f"<title>{E(title)}</title>\n<meta name=\"description\" content=\"{E(str(desc)[:300])}\">\n"
            f"<meta name=\"theme-color\" content=\"{pal['dark']}\">\n"
            "<link rel=\"preconnect\" href=\"https://fonts.googleapis.com\">\n"
            "<link rel=\"preconnect\" href=\"https://fonts.gstatic.com\" crossorigin>\n"
            f"<link href=\"https://fonts.googleapis.com/css2?{F['css']}&amp;display=swap\" rel=\"stylesheet\">\n"
            f"<style>{css}</style>\n<noscript><style>.rv{{opacity:1;transform:none}}</style></noscript>\n</head>\n"
            f"<body id=\"top\"{body_cls}>\n{nav_html}\n{hero_html}\n{numbers}\n"
            + "\n".join(secs) + f"\n{footer}\n{cb_html}\n<script>{JS}</script>\n"
            + (f"<script type=\"module\">{JS_MARK}</script>\n" if mark else "") + "</body>\n</html>\n")
    pages: dict[str, int] = {}
    page_class: dict[str, str] = {}
    for f in files:
        rec = sp._sources.get(f)
        if rec:
            pages[rec.get("page", "")] = pages.get(rec.get("page", ""), 0) + 1
            page_class[rec.get("page", "")] = PS.provenance(str(rec.get("page") or ""), site_for_class)
    sp.plan = {"hero": hero_style, "sections": len(secs), "images": len(sp.images), "fonts": fonts_key, "pages": pages,
               "mark": {k: mark[k] for k in ("kind", "material", "label", "source", "page", "seen", "wants_logo")} if mark else None,
               "mark_off": sp.mark_off,
               "page_class": page_class,
               "palette": {k: v for k, v in pal.items() if k in ("dark", "accent", "hi", "paper", "cream", "second")}}
    if sp.errors:
        return 2, sp, ""
    if write:
        out = spec_path.parent / "index.html"
        out.write_text(page)
    return 0, sp, page


EXAMPLE = {
    "name": "[[Business name, exactly as they spell it]]",
    "brand": ["[[first words]]", "[[last word]]"],
    "place": "[[Town, State]]",
    "title": "[[Name — what they are · Town, State]]",
    "description": "[[one sentence in their words for search results]]",
    "website": "https://[[their-domain.com]]",
    "listings": ["https://www.facebook.com/[[their page]]", "https://www.google.com/maps/place/[[their listing]]"],
    "fonts": "fraunces-karla",
    "palette": {"dark": "#2b1d17", "accent": "#a4512b", "highlight": "#f1cf7d", "second": "#3f4a36"},
    "hero": {"image": "img/[[their best wide photo]].jpg", "alt": "[[what the photo shows]]", "focus": "50% 45%",
             "label": "[[Town, State · a fact: since 1968 / family owned]]",
             "lines": ["[[A fact with atmosphere,]]", "*[[the second line in italics]]*"],
             "text": "[[one or two sentences, their words]]",
             "buttons": [{"label": "[[their main action]]", "href": "#visit"},
                         {"label": "[[second action]]", "href": "https://[[their booking / shop link]]", "style": "line"}]},
    "numbers": [{"big": "[[1968]]", "text": "[[the year they opened]]"}, {"big": "[[3]]", "text": "[[generations]]"}],
    "cta": {"label": "[[Call / Book / Order]]", "href": "#visit"},
    "sections": [
        {"type": "story", "id": "story", "nav": "Our story", "label": "Our story", "heading": "[[A heading,]] *[[with an italic turn.]]*",
         "paragraphs": ["[[their real story, verified]]", "[[a second paragraph]]"],
         "images": [{"src": "img/[[photo]].jpg", "alt": "[[…]]"}, {"src": "img/[[detail]].jpg", "alt": "[[…]]"}],
         "people": [{"name": "[[owner]]", "role": "[[what they do]]"}]},
        {"type": "offer", "id": "services", "nav": "Services", "tone": "cream", "label": "[[What we do]]", "heading": "[[…]]",
         "intro": "[[one line]]",
         "items": [{"image": "img/[[photo]].jpg", "alt": "[[…]]", "price": "[[$17]]", "unit": "[[/ person]]",
                    "title": "[[service name]]", "text": "[[their description]]", "meta": "[[By appointment]]"}],
         "buttons": [{"label": "[[Ask about it]]", "href": "mailto:[[their email]]"}]},
        {"type": "band", "id": "how", "image": "img/[[wide photo]].jpg", "alt": "[[…]]", "label": "[[…]]",
         "heading": "[[…]]", "text": "[[…]]", "ticks": ["[[a specific fact]]", "[[another]]"]},
        {"type": "prices", "id": "menu", "nav": "Menu", "label": "[[Menu]]", "heading": "[[…]]",
         "groups": [{"title": "[[Starters]]", "items": [{"name": "[[dish]]", "desc": "[[their words]]", "price": "[[$9]]"}]}]},
        {"type": "quotes", "id": "words", "label": "[[What people say]]", "heading": "[[…]]",
         "items": [{"text": "[[a real review, verbatim]]", "cite": "[[reviewer's displayed name]]", "source": "[[Google review]]"}]},
        {"type": "gallery", "id": "gallery", "nav": "Gallery", "tone": "cream", "label": "[[…]]", "heading": "[[…]]",
         "items": [{"src": "img/[[a]].jpg", "alt": "[[…]]", "caption": "[[…]]"}, {"src": "img/[[b]].jpg", "alt": "[[…]]"}]},
        {"type": "visit", "id": "visit", "nav": "Visit", "label": "Visit", "heading": "Find us in *[[Town]].*",
         "address": "[[street]]\n[[Town, ST 00000]]", "hours": ["[[Mon–Fri 8 am – 5 pm]]", "[[Sat by appointment]]"],
         "phone": "[[(555) 555-0100]]", "email": "[[them@their-domain.com]]",
         "links": [{"label": "Facebook", "href": "https://www.facebook.com/[[their page]]"}],
         "card": {"title": "[[Plan your visit]]", "text": "[[one practical line]]",
                  "buttons": [{"label": "[[Call us]]", "href": "tel:+1[[0000000000]]"}]}},
    ],
    "footer": "Design preview, built from [[Name]]’s own words and photographs.",
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec", nargs="?", help="03 - CLIENTS/<slug>/demo.json")
    ap.add_argument("--check", action="store_true", help="validate and print the plan; write nothing")
    ap.add_argument("--example", action="store_true", help="print a complete spec to copy (every [[…]] must be replaced)")
    ap.add_argument("--fonts", action="store_true", help="list the type pairs")
    a = ap.parse_args()
    if a.example:
        print(json.dumps(EXAMPLE, indent=2, ensure_ascii=False))
        return 0
    if a.fonts:
        for k, f in FONTS.items():
            print(f"{k:<22} {f['suits']}  · 3D mark: {M3.MATERIAL_FOR[k]}")
        return 0
    if not a.spec:
        ap.print_help()
        return 1
    rc, sp, page = build(Path(a.spec), write=not a.check)
    for w in sp.warnings:
        print(f"WARN: {w}")
    if rc:
        for e in sp.errors:
            print(f"REFUSED: {e}")
        print(f"BUILD_REFUSED={len(sp.errors)} problem(s) — nothing written")
        return rc
    plan = sp.plan
    verb = "CHECKED" if a.check else "BUILT"
    print(f"{verb}={Path(a.spec).parent / 'index.html'} hero={plan['hero']} sections={plan['sections']} "
          f"images={plan['images']} fonts={plan['fonts']} kb={len(page.encode()) // 1024}")
    print("PALETTE " + " ".join(f"{k}={v}" for k, v in plan["palette"].items()))
    mk = plan.get("mark")
    if plan.get("mark_off"):
        print(f"MARK 3D off ({plan['mark_off']}) — this page has no mark; say nothing about a 3D logo and do not offer one")
    elif mk and mk["kind"] == "logo":
        place = {"header": "the header", "nav": "the navigation", "home-link": "the link home"}.get(mk.get("seen"), "the header")
        print(f"MARK 3D their logo ({mk['source']}, from {place} of {mk['page']} [own-site]) in {mk['material']} — "
              f"the email may say \"your logo\"")
    elif mk:
        hint = ("" if mk.get("wants_logo") or not mark3d_logo_on() else
                " (their vector logo, if their own site's header has one: fetch_images.py --logo, then hero.mark.logo)")
        print(f"MARK 3D seal {mk['label']} in {mk['material']} — our design element, never called their logo{hint}")
    else:
        print("MARK 3D none — this page has no mark; say nothing about a 3D logo")
    for page, n in plan["pages"].items():
        print(f"PHOTOS FROM {page} ({n})" + (f" [{plan['page_class'][page]}]" if plan.get("page_class", {}).get(page) else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
