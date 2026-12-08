#!/usr/bin/env python3
"""Download a prospect's real images into the demo folder so they actually render.

The #1 reason demos look generic: the agent finds the business's photos but
hotlinks them (<img src="https://google-cdn/...">), and Google/Instagram/Yelp
CDNs block cross-origin hotlinking + expire URLs, so they render broken and get
dropped. Fix: download them locally into the demo folder and reference with
relative paths (<img src="./img/food-1.jpg">). deploy_demo.sh publishes the
folder's images, so they serve from our own domain — no hotlink block, no expiry.

Their own photos only (the owner, 2026-10-28: "use existing pics of stuff they
already have on the internet [of] that company, not something that isn't
theirs"). --page is the page of THEIRS the photos are on — their site, their
own Facebook / Instagram / Google / Yelp listing, a directory page about them —
and it is recorded beside every file in SOURCES.json (lib/photo_sources.py).
build_demo.py refuses a photo it cannot trace to the business that way.

  python3 agents/fetch_images.py --dest "03 - CLIENTS/cavanas/img" \
      --page "https://cavanas.com/menu" "https://.../hero.jpg" "https://.../dish1.jpg" ...
  # or from a file of URLs (one per line):
  python3 agents/fetch_images.py --dest "<folder>/img" --page "<their page>" --manifest urls.txt
  # after shrinking a downloaded photo in place (same picture, same proportions):
  python3 agents/fetch_images.py --resized "03 - CLIENTS/cavanas/img/img-03.jpg"
  # their VECTOR logo, for the 3D mark at the top of the page (build_demo.py hero.mark.logo):
  python3 agents/fetch_images.py --logo "https://cavanas.com/assets/logo.svg" --page "https://cavanas.com/" \
      --dest "03 - CLIENTS/cavanas"
  # → notes/logo.svg (notes/ is never published: an SVG can carry script, so their file is read for its
  #   shapes and never served) + its source record, and MARK_OK / MARK_REFUSED says whether it can be extruded.
  #   --logo is its own call (no photo URLs with it), and --dest is the client's folder (…/img or …/notes mean
  #   the same); the file is checked BEFORE it is saved, so one that cannot be used never replaces one that can

One call per page they are on; files are numbered on from what is already in
the folder, never overwritten. Prints the RELATIVE paths that landed so the
agent can drop them straight into the spec. Skips failures and non-images;
warns on very large files.
"""
from __future__ import annotations
import argparse
import re
import sys
from pathlib import Path

from lib import photo_sources as PS
from lib.safefetch import safe_get, UnsafeURL, MOBILE_UA

HERE = Path(__file__).resolve().parent

# Any image/* or a generic binary type gets through the door (CDNs label real
# JPEGs image/jpg or binary/octet-stream, and an AVIF never passed the old
# signature list — with this the only road onto a demo, a real photo of theirs
# must not be turned away); the BYTES then decide, and only a raster image is
# saved, named by what it really is. SVG is scriptable and would be
# republished on the demo domain, so it is deliberately NOT allowed
# (code-review finding 6) — it has no raster signature and is skipped.
ALLOWED = ("image/", "application/octet-stream", "binary/octet-stream")
MAX_BYTES = 8 * 1024 * 1024   # hard cap per image (finding 6)
BIG = 4 * 1024 * 1024         # warn above ~4MB (a page of these loads slow)


def kind(data: bytes) -> str | None:
    """The extension the bytes themselves say (raster only), or None."""
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return ".avif"
    return None


def next_index(dest: Path) -> int:
    """The first img-NN number not already taken in this folder."""
    taken = [int(m.group(1)) for f in dest.glob("img-*") if (m := re.match(r"img-(\d+)\.", f.name))]
    return max(taken, default=0) + 1


def fetch_one(url: str, dest: Path, idx: int, page: str = "") -> str | None:
    try:
        final, data, ctype = safe_get(url, max_bytes=MAX_BYTES, allowed_prefixes=ALLOWED)
    except UnsafeURL as e:
        print(f"  skip #{idx}: unsafe/blocked ({e}) — {url[:70]}")
        return None
    except Exception:
        # some hosts drop the desktop UA outright (examplebiz1.com, kitmgimimvm.com
        # 2026-11-03) while serving a phone — try once more as a phone
        try:
            final, data, ctype = safe_get(url, max_bytes=MAX_BYTES, allowed_prefixes=ALLOWED, ua=MOBILE_UA)
        except Exception as e:
            print(f"  skip #{idx}: {type(e).__name__} — {url[:70]}")
            return None
    if len(data) < 1024:
        print(f"  skip #{idx}: too small ({len(data)}b, likely blocked/placeholder) — {url[:70]}")
        return None
    ext = kind(data)
    if not ext:
        print(f"  skip #{idx}: not a raster image ({ctype or 'unknown type'}; magic-byte check — SVG and pages "
              f"are never saved) — {url[:70]}")
        return None
    if PS.NOT_THEIRS.search(final or ""):
        print(f"  skip #{idx}: redirected to {PS.host(final)} — a stock / AI / image-search source, never theirs")
        return None
    name = f"img-{idx:02d}{ext}"
    (dest / name).write_bytes(data)
    PS.record(dest, name, url, page, final=final)
    flag = "  ⚠ large, lazy-load it" if len(data) > BIG else ""
    print(f"  ✓ #{idx}: {name} ({len(data)//1024}kb){flag}")
    return name


LOGO_TYPES = ("image/svg", "text/xml", "application/xml", "text/plain", "application/octet-stream", "binary/octet-stream")


LOGO_PLACES = ("header", "nav", "home-link")     # where on their page a file has to sit to be their logo


def logo_switch_on() -> bool:
    """demo_build.mark3d_logo, read as the builder reads it: only a plain true is on."""
    try:
        from lib import config as C
        return C.demo_build()[1] is True
    except Exception:
        return False


def logo_place(url: str, final: str, page: str) -> tuple[str, str]:
    """(where, why not): where on --page the file sits — 'header', 'nav' or 'home-link' — or ('', the reason it is
    not shown as their logo). The logo in the header of their own site is theirs; a badge in the footer, a
    partner's or a payment mark is on the page too, and is not. The page is read here so that the record can say
    where the file was, which is what the builder asks for before it calls a mark their logo. Three things have
    to hold: the page is still theirs once it has loaded (a domain that now forwards to a parking page or to a
    listing proves nothing), the file is served from their own host or from THEIR store on their site builder (a
    badge, a directory's, another shop's or a vector library's file is not), and it is the one picture that links
    home from the site's header (photo_sources.where_on_page)."""
    if not page:
        return "", "--logo needs --page: the page of theirs whose header carries the logo"
    kw = dict(max_bytes=3_000_000, allowed_prefixes=("text/html", "application/xhtml"))
    try:
        pfinal, body, _ = safe_get(page, **kw)
    except UnsafeURL as e:
        return "", f"{page[:70]} is unsafe/blocked ({e})"
    except Exception:
        try:
            pfinal, body, _ = safe_get(page, ua=MOBILE_UA, **kw)
        except Exception as e:
            return "", f"{page[:70]} could not be read ({type(e).__name__}) to see where the logo sits on it"
    pfinal = pfinal or page
    a, b = (re.sub(r"^www\.", "", PS.host(u) or "") for u in (pfinal, page))
    if not (a == b or a.endswith("." + b) or b.endswith("." + a)):    # www or a subdomain of theirs is still their site
        return "", (f"{page[:70]} now forwards to {PS.host(pfinal)} — whatever is in THAT site's header is not their logo "
                    f"(a parked domain, a listing, a new owner)")
    text = body.decode("utf-8", "replace")
    site = "https://" + (b if a.endswith("." + b) else a)             # their site: the shorter of the two hosts
    for u in dict.fromkeys((url, final or url)):
        if not PS.on_their_host(u, site):
            return "", (f"{u[:70]} is served from {PS.host(u)}, not from {PS.host(site)} or its site builder's uploads — "
                        f"a badge, a directory's or a vector library's file is not their logo")
        if not PS.uploads_shared(text, u, pfinal):
            return "", (f"{u[:70]} sits in a site builder's upload store, and nothing else on {page[:70]} comes from the same "
                        f"customer's store — a file pasted in from another shop's or another site's uploads is not their logo")
    seen = PS.where_on_page(text, [url, final], pfinal)
    if seen in LOGO_PLACES:
        return seen, ""
    if seen:
        return "", (f"{url[:70]} is on {page[:70]} but not as the site's own mark (the one picture that links home from its "
                    f"header or navigation) — a badge, a sponsor's, a partner's or a payment mark is not their logo, and where "
                    f"the link home holds two pictures neither is taken")
    return "", f"{url[:70]} is not used on {page[:70]} — --page is the page of theirs whose header carries the logo"


def theirs_to_take(client_dir: Path, page: str) -> str:
    """'' unless the client's spec is already written and says --page is not their own website: the builder would
    turn the logo down for that anyway (only the logo in the header of THEIR site is theirs — a directory's page
    about them carries the directory's logo), so it is said here, before anything is saved."""
    import json
    try:
        website = str((json.loads((client_dir / "demo.json").read_text()) or {}).get("website") or "")
    except Exception:
        return ""
    if not website or not page:
        return ""
    if PS.provenance(page, website) != "own-site":
        return (f"{page[:70]} is not on their own website ({PS.host(website)}, from demo.json) — the logo in another "
                f"site's header is that site's, not theirs")
    if not PS.is_front_door(website):
        return (f"demo.json gives their website as a page inside {PS.host(website)}, not a site of their own — the logo in "
                f"that site's header is the site's, not theirs")
    return ""


def fetch_logo(url: str, client_dir: Path, page: str) -> int:
    """Their vector logo → <client>/notes/logo.svg with its source record. 0 = saved and it can be extruded,
    2 = not saved or not usable (the builder then makes the seal with their initials). The download is read
    BEFORE anything is written: a file that is no SVG at all is never saved, and one that cannot be extruded never
    replaces a logo already there. And it is saved only when it sits in the header of --page (logo_place): the
    record says so, and the builder shows a mark as their logo on that record alone."""
    from lib import mark3d as M3
    try:
        final, data, ctype = safe_get(url, max_bytes=M3.MAX_SVG_BYTES, allowed_prefixes=LOGO_TYPES)
    except UnsafeURL as e:
        print(f"MARK_REFUSED: unsafe/blocked ({e}) — {url[:70]}")
        return 2
    except Exception:
        try:
            final, data, ctype = safe_get(url, max_bytes=M3.MAX_SVG_BYTES, allowed_prefixes=LOGO_TYPES, ua=MOBILE_UA)
        except Exception as e:
            print(f"MARK_REFUSED: {type(e).__name__} — {url[:70]}")
            return 2
    if kind(data):
        print(f"MARK_REFUSED: {url[:70]} is a picture ({kind(data)}), not a vector file — a logo that exists only as a "
              f"picture is never traced by eye; the builder uses the seal with their initials")
        return 2
    if PS.NOT_THEIRS.search(final or ""):
        print(f"MARK_REFUSED: redirected to {PS.host(final)} — a stock / AI / image-search source, never theirs")
        return 2
    dest = client_dir / "notes"
    name = "logo.svg"
    mark, why = None, ""
    try:
        mark = M3.from_bytes(data, name)                 # read first; nothing is on disk yet
    except M3.NotSVG as e:                               # a web page, a broken file: not their logo file at all
        print(f"MARK_REFUSED: {url[:70]} is not an SVG this can read ({ctype or 'unknown type'}): {e} — nothing saved; "
              f"the builder uses the seal with their initials")
        return 2
    except M3.MarkError as e:
        why = str(e)
    except Exception as e:                               # from_bytes promises MarkError; the ornament never stops a run
        why = f"{name} could not be read ({type(e).__name__})"
    if mark is None and (dest / name).is_file():
        print(f"MARK_REFUSED: {why} — NOT saved: the notes/{name} already there is kept, with its source record "
              f"(a download that cannot be extruded never replaces it); the builder will use the seal unless the "
              f"spec names that one")
        return 2
    seen, why_not = "", theirs_to_take(client_dir, page)
    if not why_not:
        seen, why_not = logo_place(url, final or url, page)
    if not seen:
        print(f"MARK_REFUSED: {why_not} — nothing saved; the builder uses the seal with their initials")
        return 2
    dest.mkdir(parents=True, exist_ok=True)
    (dest / name).write_bytes(data)
    PS.record(dest, name, url, page, final=final, extra={"seen": seen})        # logo_place has checked that --page did not forward away
    if mark is None:
        print(f"MARK_REFUSED: {why} — kept in notes/ with its source record, but the builder will use the seal")
        return 2
    if not logo_switch_on():
        # MARK_OK is what lets an email or a reply say "your logo in 3D": never printed while no build can show it.
        print(f"MARK_KEPT notes/{name} ({len(data) // 1024 or 1} KB, {len(mark['shapes'])} shape(s)) — their own logo in 3D is "
              f"switched off for now (demo_build.mark3d_logo): the file is kept for when it is on. Today's build uses the "
              f"seal with their initials; say nothing about their logo in 3D and do not offer it")
        return 0
    print(f"MARK_OK notes/{name} ({len(data) // 1024 or 1} KB, {len(mark['shapes'])} shape(s)) — in demo.json: "
          f"\"hero\": {{\"mark\": {{\"logo\": \"notes/{name}\"}}}} (the build has the last word: only its "
          f"'MARK 3D their logo' line lets an email say \"your logo\")")
    if mark.get("note"):                                 # colours stacked on each other: how the spec keeps them apart
        print(f"  note: {mark['note']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", help="folder to save into (e.g. '03 - CLIENTS/slug/img')")
    ap.add_argument("--logo", metavar="URL", help="their vector logo (.svg) for the 3D mark: saved to <--dest>/notes/logo.svg "
                    "(--dest is the CLIENT folder here), never published; needs --page like any photo")
    ap.add_argument("--page", default="", help="the page of THEIRS these photos are on (their site, their own "
                    "Facebook / Instagram / Google / Yelp listing, a directory page about them) — recorded per file")
    ap.add_argument("--manifest", help="file with one image URL per line")
    ap.add_argument("--resized", metavar="FILE", help="a downloaded photo you shrank in place: keep its source record")
    ap.add_argument("urls", nargs="*", help="image URLs")
    args = ap.parse_args()

    BASE = (HERE.parent / "03 - CLIENTS").resolve()
    if args.resized:
        f = Path(args.resized)
        f = (f if f.is_absolute() else HERE.parent / f).resolve()
        if BASE not in f.parents:
            print(f"REFUSED — --resized must name a file inside '03 - CLIENTS/', got: {f}")
            return 3
        ok, why = PS.resized(f)
        print(("RESIZED " if ok else "REFUSED — ") + why)
        return 0 if ok else 3
    if not args.dest:
        print("REFUSED — --dest is required (the client's img folder)")
        return 3
    page = args.page.strip()
    if not re.match(r"^https?://\S+$", page):
        print("REFUSED — --page is required: the page of THEIRS these photos are on (their website, their own "
              "Facebook / Instagram / Google / Yelp listing, a directory page about them). Their own photos only — "
              "a photo from anywhere else never goes on their demo (the owner, 2026-10-28)")
        return 3
    if PS.NOT_THEIRS.search(page):
        print(f"REFUSED — {PS.host(page)} is a stock / AI / image-search source: never their own photos")
        return 3

    urls = list(args.urls)
    if args.manifest:
        urls += [l.strip() for l in Path(args.manifest).read_text().splitlines()
                 if l.strip() and not l.strip().startswith("#")]
    if not urls and not args.logo:
        print("no URLs given")
        return 1

    stock = [u for u in urls if PS.NOT_THEIRS.search(u)]
    if stock:
        print(f"REFUSED — {len(stock)} URL(s) on a stock / AI / image-search source ({PS.host(stock[0])}): never "
              f"their own photos")
        return 3

    # (finding 9) contain --dest under the clients folder — the value is built
    # from untrusted business names, so refuse traversal / absolute escapes.
    dest = Path(args.dest)
    dest = dest if dest.is_absolute() else (HERE.parent / dest)
    dest = dest.resolve()
    if BASE != dest and BASE not in dest.parents:
        print(f"REFUSED — --dest must be inside '03 - CLIENTS/', got: {dest}")
        return 3
    if args.logo:
        if PS.NOT_THEIRS.search(args.logo):
            print(f"REFUSED — {PS.host(args.logo)} is a stock / AI / image-search source: never their own logo")
            return 3
        if urls:
            print(f"REFUSED — --logo is its own call: {len(urls)} photo URL(s) came with it and would not have been "
                  f"downloaded. Run the photos (--dest \"<client>/img\") and the logo (--logo, --dest \"<client>\") "
                  f"as two commands; nothing was fetched")
            return 3
        if dest.name in ("img", "notes"):
            dest = dest.parent                      # --dest "<folder>/img" out of habit: the client folder is meant
        if dest.parent != BASE:
            # the logo is held to <client>/notes/, the one folder no deploy publishes: anywhere else an SVG of
            # theirs (it can carry script) would be served from the demo, under a path the spec line does not name
            print(f"REFUSED — --logo needs --dest \"03 - CLIENTS/<slug>\" (the client's folder; …/img or …/notes mean "
                  f"the same): the file goes to <slug>/notes/logo.svg and nowhere else, got: {dest}")
            return 3
        return fetch_logo(args.logo.strip(), dest, page)
    dest.mkdir(parents=True, exist_ok=True)
    print(f"↓ downloading {len(urls)} image(s) from {page} into {dest}")
    landed = []
    start = next_index(dest)
    for i, u in enumerate(urls, start):
        name = fetch_one(u, dest, i, page)
        if name:
            landed.append(name)

    print(f"\n{len(landed)}/{len(urls)} usable — use them in demo.json by these paths:")
    rel = dest.name  # e.g. "img"
    for n in landed:
        print(f'  "{rel}/{n}"')
    if landed:
        print(f"SOURCES={dest / PS.SOURCES} ({len(landed)} photo(s) recorded as from {page})")
    if not landed:
        print("  NONE landed — the source blocks downloads. Try the business's own")
        print("  website images (not Google/Instagram CDN), or design around it.")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
