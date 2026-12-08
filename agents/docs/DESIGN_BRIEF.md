# 🎬 Design Brief — how a demo must look before it's allowed to ship

The demo *is* the product. A generic-looking page kills the pitch no matter how
good the email is. This brief is the difference between "an AI made this" and
"someone designed this for my winery." The agent reads it before every build.

## The builder — every demo starts here (2026-10-28)

Every cold email carries a demo, so a demo has to take minutes, not half an
hour. `agents/build_demo.py` turns a spec (`03 - CLIENTS/<slug>/demo.json` —
`--example` prints the shape) into a page that already follows everything
below: editorial type pairs, a palette from three colours of THEIR photos
with contrast fixed by construction, one hero moment (full-bleed, framed or
type-led, chosen from the photo's real size), restrained reveal-on-scroll,
mobile-first layout with a call bar, a map and directions, real reviews only.
It refuses what this brief forbids — stock and hotlinked photos, a photo it
cannot trace to the business (fetch_images.py records the page of theirs each
one came from; another client's photo, a stock or AI source, a page that is not
theirs are refused), placeholder text, a review without who and where, a page
with no way to reach them. Your
work is the facts, the photos and the art direction; polish the generated
`index.html` by hand when a prospect deserves it. The $1,200 test still
decides whether it ships.

## The one rule above all others: use THEIR real photographs

Before writing a line of markup, harvest the prospect's actual images — their
existing site, Google Business profile, Instagram, Yelp. The vineyard at golden
hour. The dining room. The owner's face. Their bottles.

A winery owner seeing **their own place** rendered beautifully is what sells.
For a restaurant, photos of the actual food are the single biggest conversion
lever — a page drenched in their real plates beats any typography. Stock photos
and gradient placeholders are the #1 tell of a template.

**How to actually use them (this is where it usually fails):** do NOT hotlink
(`<img src="https://their-google-cdn/...">`) — Google/Instagram/Yelp CDNs block
cross-origin hotlinking and expire the URLs, so they render broken and you're
forced to drop them. Instead DOWNLOAD them into the demo folder and reference
relative paths. Use the helper:

    python3 agents/fetch_images.py --dest "03 - CLIENTS/<slug>/img" \
        --page "<the page of theirs they are on>" \
        "<direct-image-url-1>" "<direct-image-url-2>" ...

It saves them locally, records where each came from (`img/SOURCES.json`) and
prints the paths for the spec. Their **vector logo** — the one in their own
site's header, never a badge or a partner's — goes the same road with
`--logo` (→ `notes/logo.svg`, read for its shapes and never published): when
the build then prints `MARK 3D their logo`, the page carries it in 3D —
steel, gold, glass or matte, turned by the visitor's cursor or finger (that
line is the proof, not the download: while `demo_build.mark3d_logo` is off,
or when the builder turns the file down, the page carries the seal). With no
vector logo the builder sets their initials in a seal; that is our ornament,
never their logo. deploy_demo.sh publishes them from our own
domain — no block, no expiry. Get **direct image URLs** (right-click → copy image
address; the business's own website is more reliable than Google/IG CDNs). Grab
8-15: hero shot, several dishes/bottles, the room, the exterior — all of them
THEIRS. A photo from another business, a stock site or an image generator never
goes on their page, not even as a stand-in while you look (the owner, 2026-10-28:
"use existing pics of stuff they already have on the internet [of] that
company, not something that isn't theirs").

If a download genuinely returns nothing usable, fall back to rich color fields +
type — **never** generic stock people or fake produce. But exhaust the download
path first; missing food photos on a restaurant demo is a lost sale. A SMALL
photo is not "nothing usable": the builder frames a photo under 1200 px beside
the type instead of stretching it full-bleed, and "no photos above 620 px" is
never a reason to skip a prospect (it closed the demo tier for a week in
October).

## Harvest their real data first — this is what makes it feel custom-built

Before designing, collect the actual facts. An owner who sees their own menu,
their own hours, their own words knows you looked at *them*. Pull from their
site, Google Business profile, Yelp, Instagram, Facebook.

**Every business:** exact legal/trading name and spelling · tagline in their own
words · full address · phone · hours (incl. seasonal closures) · owner or family
names if public · founding year · social links · any awards or press.

**Restaurants:** real dish names, descriptions, and prices — use their actual
menu language, not invented items · cuisine and style · signature dishes they
highlight themselves · reservation link/policy · takeout/delivery.

**Wineries:** actual wine list with varietals, vintages, and prices · tasting
room hours and fee · appointment policy · club membership if any · estate/
vineyard details (acreage, elevation, dry-farmed, organic) · the winemaker.

**Inns/lodging:** room types and rates · amenities · check-in/out · booking link.

**Reviews — real ones only.** Pull 2-3 genuine reviews from Google/Yelp, quote
them **verbatim** with the reviewer's displayed name and source. Do not invent a
review, do not embellish or "clean up" a real one, do not write one that merely
"sounds real." A fabricated testimonial is illegal (FTC), and the moment an owner
reads praise they've never seen, they know the whole page is fake and the pitch
is dead. Real ones are more persuasive precisely because they recognize them.
If you can't find real reviews, omit the section entirely — a missing section
beats a fake one.

**Same standard for every fact.** If it isn't verifiable from their own listings,
it doesn't go on the page. No invented founding years, awards, or family history.
When something is unknown, design around the gap rather than filling it.

## Art direction

**Editorial, not "website."** Think a printed wine magazine spread, not a
landing page. Big asymmetric margins. Text that sits confidently in whitespace.
Let things breathe.

**Type carries the design.** One display serif for the name and pull-quotes at
genuinely large size (clamp up to 8-10vw), one clean sans for body. Real
typographic hierarchy — a 12px label above a 72px headline. Never all-medium,
all-gray, evenly-spaced text; that's the generic look in one sentence.

**Palette from their photos, not from a template.** Pull 3-4 colors out of their
own imagery — the oak of a barrel room, the dust-green of vines, the amber of
their zinfandel. Dark, warm, and restrained beats bright and busy for food/wine.
Two accent colors maximum.

**One hero moment, then restraint.** Pick ONE showpiece effect for the top of the
page — a curtain reveal on the vineyard, a text mask over the tasting room, a
slow zoom parallax. After that, calm down. Ten effects stacked is a demo reel;
one effect plus disciplined layout is design. Every module must justify itself.

**Motion should feel like weight, not decoration.** Slow, eased, subtle
(600-1200ms, generous easing). Reveals on scroll should feel inevitable, not
springy. Nothing bounces. Nothing spins.

## Structure that actually converts for a local business

1. **Hero** — their best photograph, their name, one line of what they are and
   where. Not a slogan; a fact with atmosphere. ("Family-grown zinfandel in the
   Sierra foothills since 1989.")
2. **The story** — 2-3 short paragraphs of *their real story*, verified. Family,
   years, the specific thing they do differently. This is the emotional core.
3. **What they offer** — wines, dishes, rooms. Real names, real prices if public.
4. **Proof** — a real review pulled from Google/Yelp, quoted with attribution.
5. **Visit** — hours, address, an embedded map, phone as a tappable link.
6. **One clear action** — book a tasting / reserve a table / call. One, not five.

## Non-negotiables

- **Mobile-first.** They will open this on a phone at the tasting bar. Test that
  mental model: no horizontal overflow, tap targets ≥44px, type readable at arm's
  length, hero legible on a 390px screen.
- **Fast.** Single file, deferred images, no framework. It should paint instantly.
- **Real facts only.** Never invent a founding year, an award, a family name, or
  a review. Every fact must be verified from their own site or listing. A made-up
  detail in front of the owner destroys the pitch instantly.
- **Accessible contrast.** Beautiful and unreadable is not beautiful.

## The test before you ship

Ask honestly: *would a designer charge $1,200 for this?* If it looks like a
template with the client's name swapped in, it is one — rebuild it. If you would
be proud to put it in a portfolio, send it.
