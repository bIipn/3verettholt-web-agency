#!/usr/bin/env python3
"""The hand-off from the night to the day. The night mission (PROSPECT_MISSION.md)
finds a Google-run prospect, builds their demo from their own photos and facts,
deploys it, passes check_demo.py, drafts the §0b email — and queues it here. The
day's runs send the queue first, oldest first (the owner, 2026-10-30: "look for
clients when it's not sending emails for the day anymore, then it gets all of
its clients ready for the next run in the morning").

  python3 agents/send_queue.py --add --slug blue-oak --to owner@blueoakfarm.com \\
      --url https://blue-oak.preview.youragency.com --subject "The sunflowers page on blueoakfarm.com opens a 404" \\
      --body-file "03 - CLIENTS/blue-oak/email-1.txt"
  python3 agents/send_queue.py            # the queue: who, which demo, since when (names and domains only)
  python3 agents/send_queue.py --count    # how many are ready — the night mission stops at outreach.prospecting.queue_target
  python3 agents/send_queue.py --json     # for the day's run: to, subject, body_file, url — oldest first
  python3 agents/send_queue.py --drop blue-oak
  python3 agents/send_queue.py --recheck  # re-run check_demo on every queued demo whose DEMO_OK is older than
                                          # demo_check_hours/2 (the last night run) — the queue holds the target and the day
                                          # draws fewer, so entries roll over and would meet the day with a stale check

--add refuses (QUEUE_REFUSED) anything the sender would refuse in the morning,
so a queued entry is a send that will go: the demo passed check_demo.py inside
demo_check_hours, the address is confirmed Google-run (looked up now, cached
for the day), never written to before, not opted out / bounced / held, the
demo link is in the body, and neither the subject nor the opener repeats one
sent in the last unique_content_days or already queued. An entry leaves the
queue by itself once the ledger shows a send to its address; ready.json stays
in the client folder as the record of what was drafted.

Two rails from the owner's 2026-11-18 change ("Your site, handled"):
  * at most outreach.prospecting.no_site_max_share of queue_target may be
    businesses with NO website (demo.json has no "website"): a new one past
    that is refused — a live site with a break the owner can see comes first.
    Entries already queued stay; only new adds are refused. --no-site lists them.
  * "a web designer in the Sierra foothills" goes only to California: an email
    that says it to a business whose demo.json places it in another state is
    refused at --add and held at the day's check, with the fix ("a web designer
    in California"). A place that names no state is never held.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from lib.state import now_iso  # noqa: E402

VAULT = HERE.parent
CLIENTS_DIR = Path(os.getenv("CLAWBOT_CLIENTS_DIR") or (VAULT / "03 - CLIENTS"))
READY = "ready.json"
ADDR_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _ts(s: str) -> datetime:
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except Exception:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)


def _body_path(rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else CLIENTS_DIR.parent / p   # "03 - CLIENTS/<slug>/email-1.txt" beside the clients folder


def entries() -> list[dict]:
    """Every ready.json, oldest first, whatever the ledger says."""
    out = []
    try:
        folders = [d for d in CLIENTS_DIR.iterdir() if d.is_dir()]
    except Exception:
        return out
    for d in folders:
        f = d / READY
        if not f.is_file():
            continue
        try:
            e = json.loads(f.read_text())
        except Exception:
            continue
        if isinstance(e, dict) and e.get("to") and e.get("url"):
            e["slug"] = e.get("slug") or d.name
            out.append(e)
    out.sort(key=lambda e: _ts(e.get("queued_at", "")))
    return out


def _sent_addresses() -> set[str]:
    import ramp
    return {(r.get("to") or "").lower() for r in ramp.sent_records() if r.get("sent") and ramp._is_cold_like(r)}


def has_photo(slug: str) -> bool:
    """The built page carries at least one of their photos (a demo is built from THEIR pictures)."""
    try:
        return "<img" in (CLIENTS_DIR / slug / "index.html").read_text(errors="replace")
    except Exception:
        return False


def _withdrawn_addresses() -> set[str]:
    """Addresses the day must not write to any more: opted out, hard-bounced, HELD, or they wrote to us
    (a reply is answered by the reply mission, never met with the cold email). The send rail refuses all
    of these anyway; dropping them here saves the day run a slot per discovery."""
    out: set[str] = set()
    try:
        import ramp
        out |= {a.lower() for a in ramp.opted_out_addresses()} | {a.lower() for a in ramp.bounced_addresses()}
    except Exception as e:
        print(f"WARN: could not read opt-outs / bounces ({e}) — the send rail still refuses them", file=sys.stderr)
    try:
        import check_replies as cr
        out |= {a.lower() for a in cr.held_addresses()} | {a.lower() for a in cr.replied_addresses()}
    except Exception as e:
        print(f"WARN: could not read replies / holds ({e}) — the send rail still refuses them", file=sys.stderr)
    return out


def _present() -> list[dict]:
    sent = _sent_addresses()
    return [e for e in entries() if e["to"].lower() not in sent and _body_path(e.get("body_file", "")).is_file()]


def entry_for(addr: str) -> dict | None:
    """The queue entry (sent or not) that holds this address's demo — the newest if several. The sender reads
    the link-test arm and the slug off it; the offer arm proves its demo through it."""
    a = (addr or "").strip().lower()
    hits = [e for e in entries() if e.get("to", "").lower() == a]
    return hits[-1] if hits else None


def arm_of(e: dict) -> str:
    """The link-test arm of a queue entry ('' when the test is off — then every email carries the link,
    whatever the entry recorded): the one it was queued under, else computed from the address and its
    queue date (an entry older than the test is the link arm). The sender reads the same record
    (lib/experiment.arm_for_send), so a share_offer/since edit cannot make the queue say one arm and
    the sender another (2026-11-08 review)."""
    try:
        from lib import experiment as EXPT
        if not EXPT.enabled():
            return ""
        return e.get("arm") or EXPT.arm_for_entry(e.get("to", ""), e.get("queued_at", ""))
    except Exception:
        return ""


def _live() -> list[dict]:
    gone = _withdrawn_addresses()
    return [e for e in _present() if e["to"].lower() not in gone]


def withdrawn() -> list[dict]:
    """Queued, never sent, but the address opted out, bounced, replied or was HELD since — out by itself."""
    gone = _withdrawn_addresses()
    return [e for e in _present() if e["to"].lower() in gone]


# an ASK for photos — a send-verb aimed at us and photos/pictures in one sentence ("if you send me three or four
# photos of the stand, I'll drop them in"; "attach a couple of photos"; "reply with them"). Not the word alone (the
# §0b template's own "from your own photos" must not count), not "the photos you shared on Facebook", not "I can
# send you pictures of other sites".
_PHOTO = r"(?:photos?|pictures?|pics|photographs?|images?|snapshots?)"
_VERB = (r"(?:(?:send|shoot|email|text|pass|forward|get|fire|drop)\s+(?:me|us|over|along|back|through|them\s+(?:over|along|back|through))"
         r"|attach|reply\s+with|share\s+(?:a|an|some|any|two|three|four|five|\d+|your|the|them))")
PHOTO_ASK_RE = re.compile(rf"\b{_VERB}\b[^.!?\n]{{0,120}}?\b{_PHOTO}\b|\b{_PHOTO}\b[^.!?\n]{{0,120}}?\b{_VERB}\b", re.I)
# a CLAIM that the page was built from their photos — within one clause (a dash or comma ends it, so the ask
# line "built from your words for now — if you send me … photos" is not a claim): "from your own photos",
# "from your own words and photos" (the agent's usual line), "with your photos", "from the photos on your Facebook page"
PHOTO_CLAIM_RE = re.compile(
    rf"\b(?:from|with|using|out of)\s+your\s+(?:own\s+)?[^.!?\n—–,;:()-]{{0,40}}?\b{_PHOTO}\b"
    rf"|\b(?:from|with|using)\s+the\s+[^.!?\n—–,;:()-]{{0,30}}?\b{_PHOTO}\b\s+(?:on|from|off|at)\s+your\b", re.I)


def no_photo_problem(body_file: str) -> str:
    """For a page with no photo of theirs: '' when the email is written for that — it asks them for photos
    (§0b: "if you send me three or four photos … I'll drop them in") and does not claim the page was built
    from their photos — else why the entry is held (the owner, 2026-11-08: a no-photo page still goes out,
    built from their facts, and the email asks for pictures)."""
    try:
        text = _body_path(body_file).read_text(errors="replace")
    except Exception:
        return "the body file cannot be read"
    if PHOTO_CLAIM_RE.search(text):
        return "the email says it was built from their photos and the page has none — §0b: 'built from your words for now'"
    if not PHOTO_ASK_RE.search(text):
        return "the email does not ask for any — add the §0b line asking for three or four photos"
    return ""


# the §0b cap: "at most 120 words before the sign-off — the demo does the talking". Stated in three documents
# and enforced nowhere until 2026-11-08 (15 of the 60 ready emails ran 121–131 words)
SIGNOFF_RE = re.compile(r"\n\s*[—–-]+[ \t]*[A-Z][\w'.-]*(?:[ \t]+[A-Z][\w'.-]*){0,2}[ \t]*(?:\n|$)")


def max_words() -> int:
    try:
        import ramp
        return int((ramp.OUT.get("tiers") or {}).get("max_cold_words", 120) or 120)
    except Exception:
        return 120


def words_before_signoff(text: str) -> int:
    m = SIGNOFF_RE.search(text or "")
    return len(((text or "")[:m.start()] if m else (text or "")).split())


# "your own photos" / "your own words and photos" / "photos of yours" — the email calling the pictures theirs
OWN_PHOTO_RE = re.compile(r"\byour\s+(?:own\s+)?(?:words\s+and\s+)?(?:photos?|pictures?|pics|images?)\b|\b(?:photos?|pictures?)\s+of\s+yours\b", re.I)
LISTING_WORD_RE = re.compile(r"\blistings?\b|\bdirectory\b|\bprofile\b", re.I)


def directory_photo_problem(slug: str, text: str) -> str:
    """For a page whose every photo came from someone else's page about them (a tourism board, a state
    directory): '' when the email says so — "the photos on your Travel Kansas listing" — else why it is held:
    the email calls them "your own photos". A directory's photo of the stand is theirs to show (the provenance
    rail passed it), but 58 of the 60 ready pages on 2026-11-08 were built from tourism-board photos and 41
    emails called them the owner's own."""
    try:
        import lib.photo_sources as PS
        html = (CLIENTS_DIR / slug / "index.html").read_text(errors="replace")
        try:
            spec = json.loads((CLIENTS_DIR / slug / "demo.json").read_text())
        except Exception:
            spec = {}
        classes = PS.page_classes(CLIENTS_DIR / slug, html, str((spec or {}).get("website") or ""))
    except Exception:
        return ""
    if not classes or set(classes.values()) - {"third-party", ""}:
        return ""                                  # at least one photo is from their own site or their own page
    if not OWN_PHOTO_RE.search(text or "") or LISTING_WORD_RE.search(text or ""):
        return ""
    recs = PS.load(CLIENTS_DIR / slug / "img")
    hosts = sorted({PS.host(str(recs.get(n, {}).get("page") or "")) for n in classes} - {""})
    h = hosts[0] if hosts else "a directory"
    return (f"every photo on the page is from a directory listing about them ({', '.join(hosts) or h}) and the email calls them "
            f"their own — §0b: 'from the photos on your {h} listing and your own words'")


# What an email may say about the mark at the top of the page. "Your logo is on the page in 3D" is true only where
# the build printed 'MARK 3D their logo' (data-kind="logo"). Everywhere else the mark is our seal with their
# initials, or there is none, and the honesty rule (MISSION §0b) is held here, not in prose. Regular expressions
# cannot tell what is true, so the rule is one a writer can keep without thinking, and it errs on the side of
# holding: NEVER PUT A WORD FOR THEIR MARK (logo, emblem, crest, wordmark, brand mark, insignia) AND A WORD FOR THE
# 3D MARK (3D, spins, turns, rotates, drag, depth, seal, medallion…) IN THE SAME PARAGRAPH — nor in the paragraph
# after it when that one goes on with "it" ("Your logo is at the top.\n\nAnd it spins."). The subject line is the
# first paragraph. On a page with our seal, "that's your logo" is held with no 3D word at all (the answer to "what
# is that spinning thing?"); on a page with no mark, so is a sentence about a seal that turns.
# What a writer may say, because a reply sometimes has to:
#   · that it is NOT their logo, in these plain forms only: "it's a seal with your initials, not your logo",
#     "I didn't use your logo", "your logo isn't on the page", "I left your logo out". ("Not a flat logo any
#     more — yours spins" is no such form: a word between the "not" and the logo makes it a claim again.)
#   · something about the logo on their CURRENT site or their Facebook page, in a sentence with no motion word:
#     "the logo on your Facebook page is sharper than the one on your site".
#   · that the page was made from it: "from your own words and your logo" (their logo as a picture on the page).
# An offer ("want your logo in 3D?") is held like a claim: no build can deliver it while their own logo in 3D is
# switched off, and the mission says not to offer it. A business's own name is not a mark word (without_name).
# Four independent checks went over this; the last (2026-11-17) wrote 172 dishonest and 158 honest messages. What
# it still cannot catch is a mark named in words nobody can list ("your rooster spins in 3D").
_3D = r"(?:(?:3|three)[\s-]?d|(?:3|three)[\s-]?dimension\w*)"
_MARK_NOUN = (r"(?:logos?|logo-?marks?|logotypes?|logotipos?|emblems?|emblemas?|crests?|word\s?marks?|brand(?:'s)?\s?marks?|insignias?"
              r"|trademarks?|mascots?|coats?\s+of\s+arms)")
_THEIR_MARK = re.compile(rf"\b{_MARK_NOUN}\b", re.I)
# a looser word for their mark is one only beside a 3D word in the same sentence: "your brand spins in 3D"
_WEAK_MARK = re.compile(r"\b(?:your|su|tu)\s+(?:[\w'-]+\s+)?(?:brand(?:ing)?|mark|badge|icon|symbol|sign(?:age)?|marca|escudo)\b(?![- ](?:up|in|new|colou?rs?|voice)\b)"
                        r"|\bthe\s+(?:mark|badge|symbol|icon|sign)\s+(?:from|on|off|of)\s+your\b", re.I)
_SEAL_WORDS = r"\bseals?\b|\bmedallions?\b|\bmonograms?\b"
_MOTION = re.compile(
    rf"\b{_3D}\b|\bspin(?:s|ning)?\b|\bspun\b|\brotat\w+|\bextrud\w+|\bdrag(?:s|ged|ging|gable)?\b|\btilt(?:s|ed|ing)?\b|\btwirl\w*|\brevolv\w+|\bswivel\w*"
    r"|\bwobbl\w+|\bflip(?:s|ped|ping)?\b|\bfloat(?:s|ing)\b|\bhover(?:s|ing)\b|\bglid\w+|\bbob(?:s|bing)\b|\bwhirl\b|\banimat\w+|\binteractive\b"
    r"|\bturn(?:s|ed|ing)?\b(?!\s+(?:out|away|off|on|up|down|over|around|customers|people|visitors|buyers|them|heads?)\b)(?!\s+(?:[\w'-]+\s+){1,2}around\b)"
    r"|\bembossed\b|\bengraved\b|\bsculpt\w+|\bcast in\b|\bdepth\b|\bdimensi[oó]n(?:al|es|s)?\b|\bmov(?:es|ing)\b"
    r"|\balive\b|\bto life\b|\bgira(?:n|ndo)?\b|\brota(?:n|ndo)?\b"
    r"|\b(?:follows?|reacts? (?:to|when)|moves? with) your (?:mouse|cursor|finger)\b|\breacts? when\b", re.I)
_MARK_SIDE = re.compile(_MOTION.pattern + "|" + _SEAL_WORDS, re.I)
# "not your logo": the word that denies it, a plain determiner, at most the name or one of a few plain adjectives
_DET = (r"(?:(?:your|their|the|a|an|any|that|this)\s+)?(?-i:(?:[A-Z][\w'-]*\s+)?)"
        r"(?:(?:real|actual|own|official|current|existing|original|true|old|new)\s+)?")
_NOT_THERE = re.compile(
    rf"(?:\bnot|\bisn't|\bis not|\bwasn't|\baren't|\binstead of|\bin place of|\brather than|\bwithout|\bno)\s+{_DET}$"
    rf"|\b(?:didn't|don't|do not|did not|couldn't|could not|haven't|have not|won't|will not|never)\s+"
    rf"(?:have|use|used|find|found|get|got|include|included|add|added)\s+{_DET}$", re.I)
_LEFT = re.compile(rf"\b(?:left|leave|leaving|kept|keep|keeping)\s+{_DET}$", re.I)
_NOT_AFTER = re.compile(r"^(?:\s+\w+){0,2}?\s+(?:is|was)(?:n't| not)\s+(?:on\b|(?:there|here)\b(?!\s+(?:just|only|merely|simply|to)\b)|used\b(?!\s+as\b)"
                        r"|in (?:it|there|here|the (?:page|demo|design|hero|header))\b|(?:in )?3d\b|part\b|ready\b|included\b)", re.I)
_NOT_REALLY = re.compile(r"\s+(?:as[- ]is|as it (?:is|was)|unchanged|directly|flat|alone|only)\b", re.I)   # "didn't use your logo as-is: I rebuilt it"
# a sentence about their CURRENT site is about that site only while it says nothing of ours: no "I", no "now", no place on the page
_NEW_PAGE = re.compile(rf"\b(?:I|I've|I'd|I'll|we|we've|my|our|now|new)\b|\b{_3D}\b|\b(?:at|on) the (?:very )?top\b|\bup top\b|\btop of\b|\bhero\b|\bfront and cent(?:er|re)\b", re.I)
# where the 3D mark is: said of their logo on a page with our seal, it names the seal as their logo
_PLACED = re.compile(r"\b(?:at|on) the (?:very )?top\b|\bup top\b|\btop of the (?:page|site|screen)\b|\bin the hero\b|\bfront and cent(?:er|re)\b"
                     r"|\bleads? the page\b|\bopens? the page\b", re.I)
_ELSEWHERE = re.compile(r"\b(?:current|existing|old|present)\s+(?:web\s?site|site|home\s?page|page|logo|header|sign)\b"
                        r"|\byour\s+(?:facebook|instagram|google|yelp)\b|\bon\s+(?:facebook|instagram|google|yelp)\b", re.I)
_OUR_SEAL = re.compile(_SEAL_WORDS, re.I)
_OURS = re.compile(r"\b(?:our|my)\s+(?:[\w'-]+\s+){0,2}$", re.I)
_CALLED = re.compile(rf"(?:(?:'s|\bis|\bwas)\s+(?:(?:just|actually|really|simply|still|indeed|basically|now)\s+)?"
                     rf"|\b(?:opens?|leads?|starts?|begins?)\s+with\s+)your\s+(?:[\w'-]+\s+){{0,2}}?{_MARK_NOUN}\b", re.I)
_GREETING = re.compile(r"^\W*(?:hi|hello|hey|dear|hola|good (?:morning|afternoon|evening))\b[^.!?\n]{0,60}[,:!]?\s*$", re.I)
_GOES_ON = re.compile(r"\W*(?:(?:and|oh|now|plus|also|ps|p\.s\.?)\W+){0,2}(?:it|it's|its|that|that's|this|go ahead|give it|try|watch|spin|drag|tap|touch|you can|now)\b", re.I)
_REFERS = re.compile(r"\b(?:it|its|it's|that|this|which)\b", re.I)
_NAMES_SEAL = re.compile(r"\b(?:a|the|our|my)\s+(?:[\w'-]+\s+){0,2}?(?:seal|medallion|monogram)\b", re.I)
_DASHES = str.maketrans({**{c: "-" for c in "‐‑‒–—―−"}, **{c: "'" for c in "’‘ʼ′`"}, **{c: None for c in "​‌‍⁠﻿­"}})
_BLOCKS = re.compile(r"<\s*/?\s*(?:p|br|div|li|ul|ol|tr|table|h[1-6]|blockquote)\b[^>]*>", re.I)
_LINKS = re.compile(r"https?://\S+|\bwww\.\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|co|us|biz|info|io|farm|shop|store|site|online|ca|uk)\b(?:/\S*)?", re.I)
MARK_KIND_RE = re.compile(r'<[^>]*\bdata-mark3d=[^>]*\bdata-kind="(\w+)"')
LOGO_3D_RE = _THEIR_MARK                        # kept for callers that only ask "does this mention a business's mark"


def _paragraphs(text: str) -> list[str]:
    """The message as its reader meets it: one string per paragraph. Markup is not words (an HTML block or a
    list item is a paragraph), an address is not words either (corah-cmirr-farms.preview… holds no crest)."""
    import html
    import unicodedata
    t = unicodedata.normalize("NFKC", re.sub("[™®©℠]", " ", text or "")).translate(_DASHES)
    t = html.unescape(re.sub(r"<[^>]+>", "", _BLOCKS.sub("\n\n", t)))
    t = _LINKS.sub(" ", t)
    t = re.sub(r"(?m)^[ \t]*(?:#{1,6}|>)[ \t]*", "\n", t)                         # a heading or a quote mark: a paragraph
    t = re.sub(r"[ \t]*[.;,:]?[ \t]*\n[ \t]*(?:[-*•]|\d{1,2}[.)])[ \t]+", ". ", t)   # a list is one paragraph, each item a sentence
    return [p for p in (re.sub(r"\s+", " ", p).strip(" *_") for p in re.split(r"\n\s*\n", t)) if p]


def _sentences(p: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])[)\"']*\s+", p) if s.strip()]


def _their_mark_in(sent: str) -> bool:
    """Does the sentence name THEIR mark — not ours, and not to say it is not there?"""
    for m in _THEIR_MARK.finditer(sent):
        before, after = sent[:m.start()], sent[m.end():]
        if (_NOT_THERE.search(before) and not _NOT_REALLY.match(after)) or _NOT_AFTER.match(after) \
                or (_LEFT.search(before) and re.match(r"\s+(?:out|off)\b", after, re.I)):
            continue
        if _OURS.search(before) and not re.match(r"\s+(?:of\s+yours|(?:design\s+)?for)\b", after, re.I):
            continue                                    # our logo, my logo — not "my new logo for you"
        return True
    return False


def logo_3d_claim(text: str) -> str:
    """The words in which a message puts THEIR mark together with the 3D mark ('' when it does not): the sentence
    that names their mark and, when the 3D word stands in another sentence or in the paragraph after, that too."""
    paras, read = _paragraphs(text), []
    for p in paras:
        said, aside, rest, weak = [], [], [], ""
        for sent in _sentences(p):
            theirs = _their_mark_in(sent)
            if theirs and _ELSEWHERE.search(sent) and not (_MARK_SIDE.search(sent) and (_NEW_PAGE.search(sent) or _OUR_SEAL.search(sent))):
                aside.append(sent)                      # their current site, their Facebook page: said of that
            elif theirs or (_WEAK_MARK.search(sent) and _MOTION.search(sent)):
                said.append(sent)
            else:
                if weak and _REFERS.search(sent) and _MOTION.search(sent):
                    said.append(f"{weak} … {sent}")     # "That's your mark! I put it in 3D."
                else:
                    rest.append(sent)
                weak = sent if _WEAK_MARK.search(sent) else ""
                continue
            weak = ""
        read.append((said, aside, rest))
    for i, (said, aside, rest) in enumerate(read):
        for sent in said:
            if _MARK_SIDE.search(sent):
                return sent[:240]
        if said:
            for sent in rest:
                if _MARK_SIDE.search(sent):
                    return f"{said[0]} … {sent}"[:240]
        for sent in rest:                                # "The logo on your Facebook page is sharp. It spins now."
            if aside and _GOES_ON.match(sent) and _MARK_SIDE.search(sent):
                return f"{aside[0]} … {sent}"[:240]
        if not (said or aside):
            continue
        lead, k = (said or aside)[0], 0
        for nxt in paras[i + 1:]:                        # the paragraphs after: "…at the top.\n\nAnd it spins."
            if _GREETING.match(nxt):
                continue
            k += 1
            if not _MARK_SIDE.search(nxt) or _THEIR_MARK.search(nxt):
                continue
            if ((_GOES_ON.match(nxt) or _MOTION.match(nxt)) and k <= 2) or (said and k <= 2 and _REFERS.search(nxt) and not _NAMES_SEAL.search(nxt)) \
                    or (said and re.match(r"\W*p\.?s\b", nxt, re.I) and _REFERS.search(nxt)):
                return f"{lead} … {nxt}"[:240]
    return ""


def called_their_logo(text: str) -> str:
    """The sentence that calls something on the page their logo ("That's your logo", "the gold thing is your
    logo") or puts their logo where the 3D mark is ("your logo is at the top"), with or without a 3D word: on a
    page whose 3D mark is our seal, the answer nobody may give to "what is that spinning thing?"."""
    for p in _paragraphs(text):
        for sent in _sentences(p):
            if _ELSEWHERE.search(sent):
                continue
            if _CALLED.search(sent) or (_PLACED.search(sent) and _their_mark_in(sent)):
                return sent[:240]
    return ""


def seal_talk(text: str) -> str:
    """The sentence that describes a seal in motion — false on a page that carries no 3D mark at all."""
    for p in _paragraphs(text):
        for sent in _sentences(p):
            if _OUR_SEAL.search(sent) and _MOTION.search(sent):
                return sent[:240]
    return ""


def mark_talk(text: str) -> str:
    """Anything in a message that has to be checked against the page (any of the three above), whatever the page."""
    return logo_3d_claim(text) or called_their_logo(text) or seal_talk(text)


_NAME_FILLER = {"the", "a", "an", "and", "of", "at", "on", "in", "by", "for", "to", "&", "+", "la", "el", "le", "de", "del"}


def without_name(text: str, name: str) -> str:
    """The text with the business's own name taken out, so a name that holds a mark word is no claim: "Corah Cmirr
    Farms", "Spinning Wheel Yarn", "Seal Beach Plumbing". Only the name written AS a name goes: two or more of its
    words in a row, with the capitals the name has, at least one of them no mark word and no filler — so "the logo
    spins" is never the name of The Logo Shop, and a one-word name (Crest) stays in and may hold the email."""
    words = [w for w in str(name or "").split() if w][:12]
    runs = []
    for n in range(len(words), 1, -1):
        for i in range(len(words) - n + 1):
            run = words[i:i + n]
            if any(w.lower() not in _NAME_FILLER and not _THEIR_MARK.fullmatch(w.strip(".,'’")) and not _MARK_SIDE.fullmatch(w.strip(".,'’"))
                   for w in run):
                runs.append(run)
    out = text or ""
    for run in runs:                                                # longest first
        pat = r"\s+".join(re.sub(r"['’]", "['’]", re.escape(w)) for w in run)
        out = re.sub(rf"(?<![\w'’-]){pat}(?:['’]s)?(?![\w-])", " ", out)
    return out


def _name_of(slug: str) -> str:
    try:
        d = json.loads((CLIENTS_DIR / slug / "demo.json").read_text(errors="replace"))
        n = d.get("name") if isinstance(d, dict) else ""
        return n if isinstance(n, str) else ""
    except Exception:
        return ""


def _spec(slug: str) -> dict | None:
    """The business's demo.json (build_demo.py's spec: JSON, or the YAML it also accepts), or None when there is
    none or it cannot be read."""
    try:
        raw = (CLIENTS_DIR / slug / "demo.json").read_text(errors="replace")
    except Exception:
        return None
    try:
        d = json.loads(raw)
    except Exception:
        try:
            import yaml
            d = yaml.safe_load(raw)
        except Exception:
            return None
    return d if isinstance(d, dict) else None


# ── the no-site share (the owner, 2026-11-18) ──────────────────────────────────────────────────────────────────────
# 74% of November's first emails went to micro-farms with no website, far away; they answered "no budget" and "not
# ready". The one buyer had a live site with a break she could see and could not fix. So a business with NO website
# is at most outreach.prospecting.no_site_max_share of queue_target, counted over the live queue (the same set the
# stock-subject share counts). Entries already queued are not withdrawn — only a new --add is refused.
NO_SITE_HOW = ("queue a business with a live site and a break they can see first (a certificate warning, a site that is "
               "down or a dead domain, an old abandoned platform like Turbify or Yahoo, dead buttons), California and the "
               "West first; a dead domain that was theirs (their own listing, sign or card named it) goes in demo.json "
               "as \"domain\" and counts as a site — never a guessed one")


# a host that is a business's own: dotted, letters/digits/hyphens, a real ending — and not a mail service, a social
# network, a directory or a site builder's shared host (a "domain" of "n/a", "TBD", "owner@gmail.com" or
# "facebook.com" is no domain of theirs)
_HOST_OK = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
_SHARED_HOSTS = ("gmail.com", "googlemail.com", "yahoo.com", "ymail.com", "aol.com", "outlook.com", "hotmail.com",
                 "live.com", "msn.com", "icloud.com", "me.com", "comcast.net", "att.net", "sbcglobal.net", "proton.me",
                 "protonmail.com", "facebook.com", "fb.com", "instagram.com", "google.com", "goo.gl", "g.page",
                 "business.site", "yelp.com", "tripadvisor.com", "localharvest.org", "etsy.com", "linktr.ee",
                 "wixsite.com", "square.site", "weebly.com", "godaddysites.com", "vercel.app", "youragency.com")


def _host_of(url: str) -> str:
    """The bare host of a URL or a domain ("https://www.Farm.com/x" → "farm.com"), '' when it is not a business's own
    domain (an address, a placeholder, a mail service, a social network, a shared host)."""
    raw = str(url or "").strip().lower()
    if "@" in raw.split("/")[0] and "://" not in raw:
        return ""                        # an email address is not a domain
    h = re.sub(r"^[a-z][a-z0-9+.-]*://", "", raw).split("/")[0].split("?")[0].split("#")[0]
    h = h.split("@")[-1].split(":")[0].rstrip(".")
    h = h[4:] if h.startswith("www.") else h
    if not _HOST_OK.match(h) or any(h == b or h.endswith("." + b) for b in _SHARED_HOSTS):
        return ""
    return h


def has_site(slug: str) -> bool:
    """Does the business have a website of its own? A non-empty "website" in its demo.json, or a "domain" there: the
    business's own domain when it no longer opens (expired, parked, "Domain Not Claimed", forwarding to a stranger),
    which "website" leaves out because nothing on it can be read. A dead domain of theirs is a business that already
    paid for a site once — not the no-site micro-farm the share is about. Never guessed from the email: "wakdepztreefarm.com
    doesn't exist" and "liasflowers.com is a florist in California" name a domain the business never had. A missing or
    unreadable spec counts as no site, so the cap can only be stricter for it, never looser."""
    spec = _spec(slug) or {}
    return bool(str(spec.get("website") or "").strip()) or bool(_host_of(spec.get("domain") or ""))


# ── the opener (the owner, 2026-11-18) ─────────────────────────────────────────────────────────────────────────────
# "a web designer in the Sierra foothills" means something to a California business and nothing to a farm in Kansas
# or a bear camp in Alaska; outside California the line is "a web designer in California" (or no place line at all).
# The business's place is read from its demo.json — spec.place ("Town, State"), the visit section's address, and any
# address / city / state / zip keys — with the business's own name taken out, so "CA Plumbing" in Ohio is in Ohio.
#   California: "California", ", CA" (or "CA" closing a line, with or without its ZIP), or a California ZIP (90000-96199).
#   Clearly outside: another US state's name or postal code, and nothing that says California. California wins, so a
#     business on the line ("Lake Tahoe, CA/NV") is not held.
#   Unknown (no state at all): never held.
SIERRA_RE = re.compile(r"\bSierras?(?:['’]s)?(?:[\s-]+Nevadas?)?[\s-]+foothills?\b"
                       r"|\bfoothills?\s+of\s+the\s+Sierras?(?:[\s-]+Nevadas?)?\b", re.I)
OPENER_FIX = "say \"a web designer in California\" outside California (or leave the place line out)"
_US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CO": "Colorado", "CT": "Connecticut",
    "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine",
    "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri",
    "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
    "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming"}
# a postal code is one only where an address puts it: after a comma or a space, then nothing but its ZIP before the
# line ends or a comma/stop/slash ("Crestwood, IL", "Columbus OH 43215", "Big Lake, MN"); case matters ("Mt", "Or")
_ABBR_TAIL = r"(?=[ \t]*(?:\d{5}(?:-\d{4})?)?[ \t]*(?:$|[,.;:)\]/|]))"
_ABBR_RE = re.compile(r"(?:(?<=,)|(?<=\s)|^)[ \t]*(" + "|".join(sorted(_US_STATES)) + r")" + _ABBR_TAIL, re.M)
# a state's name, but not a street, a city or a county named after one — Nevada City and Nevada County are in
# California, Colorado Boulevard is in Pasadena, Oregon House is in Yuba County — nor the Sierra Nevada
_NOT_THE_STATE = (r"(?![ \t]+(?:City|County|Co|House|St|Street|Ave|Avenue|Blvd|Boulevard|Rd|Road|Dr|Drive|Way|Ln|Lane|Pl|Place"
                  r"|Ct|Court|Hwy|Highway|Pkwy|Parkway|Ter|Terrace|Cir|Circle|Trl|Trail|River|Plaza|Square|Sq|Hall|Mall)\b)")
_STATE_NAME_RE = re.compile(
    r"(?<![\w'’-])(?<!Sierra )(?<!Sierra\n)("
    + "|".join(sorted((n.replace(" ", r"\s+") for n in _US_STATES.values()), key=len, reverse=True))
    + r")(?![\w'’-])" + _NOT_THE_STATE, re.I)
_STREET_WORD_END = re.compile(r"(?:\b\d+(?:st|nd|rd|th)?|\b(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Dr|Drive|Hwy|Highway|Way|Ln"
                              r"|Lane|Pl|Place|Ct|Court|Pkwy|Parkway|Ter|Terrace|Cir|Circle|Trl|Trail|Loop|Pike|Route|Rte))\.?$", re.I)
# California as an address says it: ", CA" (with its ZIP, or "CA/NV"), "CA" closing a line after the town, ", Calif."
_CA_STRONG_RE = re.compile(
    r",[^\S\n]*CA(?![A-Za-z])"                                                  # ", CA", ", CA 00000", ", CA/NV"
    r"|(?:(?<=\s)|^)CA" + _ABBR_TAIL                                              # "Grass Valley CA" closing a line
    + r"|,[ \t]*Calif\.", re.M)
# "California" (or "Calif.") — not a street ("2800 N California Ave", "California Gulch Rd"), not a town in another
# state ("California, PA 15419", "California, Pa.", "California, Missouri"). _CA_STATE_RE is the name where an
# address puts a state (after a comma, or alone on its line, with or without its ZIP); _CA_NAME_RE is the name
# anywhere else ("Northern California") — weaker than another state's address ("California Nails | Austin, TX").
_OTHER_CODES = "|".join(k for k in sorted(_US_STATES) if k != "CA")
_NOT_ANOTHER_STATE = None   # filled in below, once the old abbreviations and the state names are known
# a California ZIP (90000-96199) standing as one — not a street number ("92000 Highway 1"), never a P.O. Box number
_CA_ZIP_RE = re.compile(r"(?<![\w#-])(?:9[0-5]\d{3}|96[01]\d{2})(?:-\d{4})?(?![\w-])(?![ \t]+[A-Za-z])")
_BOX_END = re.compile(r"\bbox[ \t]*(?:no\.?|#)?[ \t]*$", re.I)
# the old newspaper abbreviations, after a comma ("Bend, Ore.", "Hays, Kan. 67601")
_OLD_ABBR = {"Ala.": "AL", "Ariz.": "AZ", "Ark.": "AR", "Colo.": "CO", "Conn.": "CT", "Del.": "DE", "Fla.": "FL",
             "Ga.": "GA", "Ill.": "IL", "Ind.": "IN", "Kan.": "KS", "Kans.": "KS", "Ky.": "KY", "La.": "LA", "Md.": "MD",
             "Mass.": "MA", "Mich.": "MI", "Minn.": "MN", "Miss.": "MS", "Mo.": "MO", "Mont.": "MT", "Neb.": "NE",
             "Nebr.": "NE", "Nev.": "NV", "N.H.": "NH", "N.J.": "NJ", "N.M.": "NM", "N.Y.": "NY", "N.C.": "NC",
             "N.D.": "ND", "Okla.": "OK", "Ore.": "OR", "Oreg.": "OR", "Pa.": "PA", "Penn.": "PA", "R.I.": "RI",
             "S.C.": "SC", "S.D.": "SD", "Tenn.": "TN", "Tex.": "TX", "Vt.": "VT", "Va.": "VA", "Wash.": "WA",
             "W.Va.": "WV", "W. Va.": "WV", "Wis.": "WI", "Wisc.": "WI", "Wyo.": "WY"}
_OLD_ABBR_RE = re.compile(r",[ \t]*(" + "|".join(re.escape(k) for k in sorted(_OLD_ABBR, key=len, reverse=True))
                          + r")(?![A-Za-z])")
_OTHER_NAMES = "|".join(n.replace(" ", r"\s+") for n in sorted((v for k, v in _US_STATES.items() if k != "CA"),
                                                                 key=len, reverse=True))
_NOT_ANOTHER_STATE = (r"(?![^\S\n]*,?[^\S\n]*(?:(?:" + _OTHER_CODES + r")(?![A-Za-z])|"
                      + "|".join(re.escape(k) for k in sorted(_OLD_ABBR, key=len, reverse=True))
                      + r"|(?i:" + _OTHER_NAMES + r")\b))")
_CA_WORD = r"(?i:\bCalifornia\b|\bCalif\.)"
_CA_STATE_RE = re.compile(r"(?:,[^\S\n]*|^[^\S\n]*)" + _CA_WORD + _NOT_THE_STATE + _NOT_ANOTHER_STATE
                          + r"(?=[^\S\n]*(?:\d{5}(?:-\d{4})?)?[^\S\n]*(?:$|[,.;:)\]/|]))", re.M)
_CA_NAME_RE = re.compile(_CA_WORD + _NOT_THE_STATE + _NOT_ANOTHER_STATE)
# another state as an address puts it: ", NV" (whatever follows: "Reno, NV 89501 USA", "Reno, NV — open daily"),
# "NV 89501", or ", Ore." — NE only with its ZIP or closing the address ("Rear lot, NE corner" is a direction)
_ABBR_COMMA_RE = re.compile(r",[^\S\n]*(" + "|".join(k for k in sorted(_US_STATES) if k not in ("CA", "NE")) + r")(?![A-Za-z])")
_ABBR_ZIP_RE = re.compile(r"(?:(?<=\s)|(?<=,)|^)(" + _OTHER_CODES + r")[^\S\n]+\d{5}(?!\d)", re.M)


def place_text(spec: dict | None) -> str:
    """Everything the spec says about where the business is, with its own name taken out."""
    spec = spec or {}

    def s(v) -> str:
        if isinstance(v, (list, tuple)):
            return "\n".join(s(x) for x in v)
        return str(v).strip() if isinstance(v, (str, int)) and not isinstance(v, bool) else ""

    parts = [s(spec.get("place")), s(spec.get("address"))]
    city, state, zp = s(spec.get("city")), s(spec.get("state")), s(spec.get("zip") or spec.get("postal_code"))
    if city or state or zp:
        parts.append(", ".join(x for x in (city, " ".join(x for x in (state, zp) if x)) if x))
    for sec in spec.get("sections") or []:
        if isinstance(sec, dict) and sec.get("type") == "visit":
            parts.append(s(sec.get("address")))
    text = "\n".join(p for p in parts if p)
    name = s(spec.get("name"))
    if name:
        text = re.sub(re.escape(name), " ", text, flags=re.I)        # "CA Plumbing" in Ohio is in Ohio
    return text


def place_verdict(text: str) -> tuple[str, str]:
    """('ca', 'California') when the place says California; ('outside', <the state>) when it names another US state
    and not California; ('', '') when it names no state at all — unknown, and unknown is never held. In order:
    California as an address puts it (", CA", "CA 95945") — California wins there, so a business on the line
    ("Lake Tahoe, CA/NV") is not held; another state as an address puts it (", NV", "NV 89501", ", Ore."), which
    beats the word California anywhere else ("California Nails | Austin, TX 78701"); "California" where an address
    puts a state (", California"); another state by name; "California" anywhere else ("Northern California"); a
    California ZIP on its own; a bare postal code last."""
    t = text or ""
    if _CA_STRONG_RE.search(t):
        return "ca", "California"
    # a postal code after a comma or before a ZIP names the state the way an address does ("Delaware Water Gap, PA"
    # is in Pennsylvania, "New York Mills, MN" in Minnesota); a bare code never right after a street word — "104
    # 22nd Ave NE" is a direction, not Nebraska
    strong, weak = [], []
    for m in _ABBR_RE.finditer(t):
        before, after = t[:m.start(1)].rstrip(" \t\xa0"), t[m.end(1):]
        if before.endswith(",") or re.match(r"[^\S\n]*\d{5}", after):
            strong.append((m.start(1), m.group(1)))
        elif not _STREET_WORD_END.search(before):
            weak.append(m.group(1))
    strong += [(m.start(1), m.group(1)) for m in _ABBR_COMMA_RE.finditer(t)]
    strong += [(m.start(1), m.group(1)) for m in _ABBR_ZIP_RE.finditer(t)]
    strong += [(m.start(1), _OLD_ABBR[m.group(1)]) for m in _OLD_ABBR_RE.finditer(t)]
    strong = [x for x in strong if x[1] != "CA"]
    if strong:
        return "outside", _US_STATES[min(strong)[1]]
    if _CA_STATE_RE.search(t):
        return "ca", "California"
    m = _STATE_NAME_RE.search(t)
    if m:
        name = " ".join(m.group(1).split())
        return "outside", next((v for v in _US_STATES.values() if v.lower() == name.lower()), name)
    if _CA_NAME_RE.search(t):
        return "ca", "California"
    if any(not _BOX_END.search(t[:z.start()]) for z in _CA_ZIP_RE.finditer(t)):
        return "ca", "California"
    if weak:
        return "outside", _US_STATES[weak[0]]
    return "", ""


def opener_problem(slug: str, text: str) -> str:
    """'' unless the email (subject and body) calls the owner a web designer "in the Sierra foothills" and the
    business's demo.json places it clearly outside California — then why, with the fix."""
    m = SIERRA_RE.search(text or "")
    if not m:
        return ""
    spec = _spec(slug)
    verdict, state = place_verdict(place_text(spec))
    if verdict != "outside":
        return ""
    where = str((spec or {}).get("place") or "").strip() or state
    return (f"the email says \"{m.group(0)}\" and the business is in {where} ({state}, outside California) — the line only "
            f"means something to a California business: {OPENER_FIX}")


def with_subject(subject, body: str) -> str:
    """A first email as the reader gets it: the subject, then the body. The subject is a paragraph of its own, so
    "Your logo in 3D" as a subject is held like the same words in the body."""
    subject = " ".join(str(subject or "").split())
    return f"{subject}\n\n{body or ''}" if subject else (body or "")


def page_mark_kind(slug: str) -> str:
    """'logo', 'seal' or '' (no 3D mark): what the built page in the client's folder carries. Comments and script
    bodies are not the page; a page that somehow carries marks of two kinds is not a logo page."""
    try:
        html = (CLIENTS_DIR / slug / "index.html").read_text(errors="replace")
    except Exception:
        return ""
    html = re.sub(r"<!--.*?-->|<script\b[^>]*>.*?</script\s*>|<style\b[^>]*>.*?</style\s*>", "", html, flags=re.S | re.I)
    kinds = set(MARK_KIND_RE.findall(html))
    return "logo" if kinds == {"logo"} else "seal" if kinds else ""


def mark_claim_problem(slug: str, text: str) -> str:
    """'' unless the message says something of the mark that is not true of the page in the client's folder: their
    logo together with the 3D mark (any page whose mark is not their logo), "that's your logo" (a page with our
    seal), a seal that turns (a page with no mark). The business's own name is not a claim (without_name)."""
    kind = page_mark_kind(slug)
    if kind == "logo":
        return ""
    text = without_name(text, _name_of(slug))
    fine = ('say nothing of the mark, or exactly this: "the seal at the top is a design element with your initials, not your logo"'
            if kind == "seal" else "take it out — nothing on this page turns or is in 3D, so the email says nothing of a mark")
    said = logo_3d_claim(text)
    if said:
        what = "a seal with their initials (our design element, not their logo)" if kind == "seal" else "no 3D mark at all"
        also = (' The seal by itself is fine in a paragraph that does not name their logo and does not follow one with "it": '
                '"a gold seal with your initials turns at the top".' if kind == "seal" else "")
        return (f"the email puts their logo together with the 3D mark (\"{said}\") and the page carries {what} — rewrite it: "
                f"{fine}.{also} (§0b: only a build that printed 'MARK 3D their logo' may say their logo is on the page in 3D)")
    if kind == "seal":
        said = called_their_logo(text)
        if said:
            return (f"the email calls something on the page their logo (\"{said}\") and the 3D mark at the top is a seal with their "
                    f"initials (our design element, not their logo) — rewrite it: {fine}; if a picture on the page IS their logo, "
                    f"say which (\"the first picture is your logo from the sign\")")
    else:
        said = seal_talk(text)
        if said:
            return f"the email describes a seal that moves (\"{said}\") and the page carries no 3D mark at all — rewrite it: {fine}"
    return ""


def hold_reason(e: dict) -> str:
    """Why a queued entry is held back from the day ('' = it sends): a no-photo page whose email does not say so
    (no_photo_problem), directory photos the email calls their own, "your logo in 3D" on a page whose mark is not
    their logo, "a web designer in the Sierra foothills" to a business outside California (opener_problem), or a
    body over the §0b word cap. Each is a one-line edit to the body file — the night fixes these before it builds
    anything."""
    body_file = e.get("body_file", "")
    try:
        text = _body_path(body_file).read_text(errors="replace")
    except Exception:
        return "the body file cannot be read"
    if not has_photo(e["slug"]):
        why = no_photo_problem(body_file)
        if why:
            return why
    else:
        why = directory_photo_problem(e["slug"], text)
        if why:
            return why
    why = mark_claim_problem(e["slug"], with_subject(e.get("subject"), text))
    if why:
        return why
    why = opener_problem(e["slug"], with_subject(e.get("subject"), text))
    if why:
        return why
    n, cap = words_before_signoff(text), max_words()
    if n > cap:
        return f"{n} words before the sign-off — §0b caps the cold email at {cap} (the demo does the talking): trim it"
    # the link test (outreach.experiments.link_in_first): the offer arm's email must not carry the link and must offer it
    arm = arm_of(e)
    url = e.get("url", "")
    if arm == "offer":
        from lib import experiment as EXPT
        if url and url in text:
            return "link test: this address is in the OFFER arm — take the demo link out and offer it instead (§0c: 'want the link?')"
        if EXPT.names_demo_host(text):
            return "link test: OFFER arm — the body names the demo's host (mail clients linkify it, so that IS the link): describe the page, never its address (§0c)"
        if not EXPT.offers_link(text):
            return "link test: OFFER arm — the email must offer the page ('want the link? reply with a word and I'll send it', §0c)"
    elif url and url not in text:
        return "the demo link is not in the body" + (" (link arm of the link test)" if arm else "")
    return ""


def _sendable(e: dict) -> bool:
    return not hold_reason(e)


def _newest_checks() -> dict:
    try:
        import check_demo
        return check_demo.newest_checks()
    except Exception as e:
        print(f"WARN: could not read the demo checks ({e}) — a broken demo would be listed as ready; the send rail still refuses it",
              file=sys.stderr)
        return {}


def _spread(es: list[dict]) -> list[dict]:
    """Oldest first, but a no-photo (type-led) page at most one in three while photo pages remain — the first
    weekday after a no-photo batch must not be thirty-six type-led pages in a row (2026-11-08: 44 of the 104
    live entries had no photo and the queue sends oldest first)."""
    photo = [e for e in es if has_photo(e["slug"])]
    nop = [e for e in es if not has_photo(e["slug"])]
    out: list[dict] = []
    while photo or nop:
        out += photo[:2]
        del photo[:2]
        if nop:
            out.append(nop.pop(0))
    return out


def _broken_reason(e: dict, newest: dict) -> str:
    """'' unless the NEWEST check_demo record for this demo's host FAILED — the page broke after it was
    queued (a --recheck found it); the send rail refuses it until a check passes again, so it is out
    of the queue, not a refusal the day run has to discover."""
    try:
        import check_demo
        r = newest.get(check_demo.host_of(e.get("url", "")))
    except Exception:
        return ""
    if r and not r.get("ok"):
        probs = [str(p) for p in (r.get("problems") or [])]
        return (probs[0] if probs else "the last check failed") + (f" (+{len(probs) - 1} more)" if len(probs) > 1 else "")
    return ""


def ready() -> list[dict]:
    """Queue entries the day can send: not yet written to, body file present, the newest check passed,
    and either a photo of theirs on the page or an email that asks for photos (the owner, 2026-11-08: a
    no-photo page still goes out, built from their facts, and the email asks for pictures)."""
    newest = _newest_checks()
    return _spread([e for e in _live() if _sendable(e) and not _broken_reason(e, newest)])


def held() -> list[dict]:
    """Queued but held back for a one-line edit to the body file (hold_reason says which): a no-photo page whose
    email does not say so, directory photos the email calls their own, or a body over the word cap."""
    newest = _newest_checks()
    return [e for e in _live() if not _sendable(e) and not _broken_reason(e, newest)]


def broken() -> list[dict]:
    """Queued, but the newest check_demo run on the live page failed: fix, redeploy, check again."""
    newest = _newest_checks()
    return [e for e in _live() if _broken_reason(e, newest)]


def recheck(older_than_hours: int) -> list[dict]:
    """Re-run check_demo on every live entry whose newest PASSING check is older than `older_than_hours`
    and record the result (a pass also re-stamps ready.json's demo_checked_at). The last night run does
    this so no queued demo meets the day's sends with a DEMO_OK past demo_check_hours — the queue holds
    prospecting.queue_target entries and a day draws fewer, so entries roll over to the next day. One row per entry:
    {slug, url, result: fresh|ok|broken, problems}."""
    import check_demo
    out = []
    for e in _live():
        url = e.get("url", "")
        if check_demo.latest_pass(url, older_than_hours):
            out.append({"slug": e["slug"], "url": url, "result": "fresh", "problems": []})
            continue
        spec = CLIENTS_DIR / e["slug"] / "demo.json"
        spec_arg = str(spec) if spec.is_file() else None
        v = check_demo.check(url, spec_arg)
        rec = check_demo.record(v, spec_arg)
        if v.get("ok"):
            p = CLIENTS_DIR / e["slug"] / READY
            try:
                d = json.loads(p.read_text())
                d["demo_checked_at"] = rec["ts"]
                p.write_text(json.dumps(d, indent=2) + "\n")
            except Exception:
                pass
        out.append({"slug": e["slug"], "url": url, "result": "ok" if v.get("ok") else "broken",
                    "problems": [str(x) for x in (rec.get("problems") or [])]})
    return out


# the stock subject: "A first page for <Business>" was 57 of 60 queued subjects on 2026-11-08 and 29 of 36 on 2026-11-12,
# and replied at 1.0% over 200 sends against 2.0% for a subject naming the problem on their own domain. the owner
# (2026-11-08): "one of several" shapes, never the default — so the queue holds only a few at a time.
STOCK_SUBJECT_RE = re.compile(r"^\s*a\s+first\s+page\s+for\b", re.I)
STOCK_HOW = ("name this business's hook instead: the problem on their domain, or with no site their demand signal or "
             "the product and town, with their name in it ('Blue Oak Farm's Travel Kansas listing, as a page', 'A page for "
             "Blue Oak's pumpkin patch on Route 9') — the finding sentence of their email-1.txt, right after the greeting, already says it")


def is_stock_subject(subject: str) -> bool:
    return bool(STOCK_SUBJECT_RE.match(subject or ""))


def _share_cap(key: str, default: float) -> int:
    """How many entries of one kind the queue may hold at once: outreach.prospecting.<key> of queue_target, rounded
    down. A share written as a percent (25) is read as one; an unreadable one is the default, said once on stderr."""
    try:
        import ramp
        pr = ramp.OUT.get("prospecting") or {}
    except Exception:
        pr = {}
    try:
        target = int(pr.get("queue_target", 60) or 60)
    except (TypeError, ValueError):
        target = 60
    raw = pr.get(key, default)
    try:
        txt = str(raw).strip()
        share = float(txt.rstrip("%"))
        if txt.endswith("%") or 1 < share <= 100:        # "25%", "1%", or a bare 25
            share /= 100
    except (TypeError, ValueError):
        print(f"WARN: outreach.prospecting.{key} {raw!r} is not a number — using {default}", file=sys.stderr)
        share = default
    return max(0, int(target * max(0.0, min(1.0, share)) + 1e-9))


def stock_cap() -> int:
    """How many stock subjects the queue may hold at once: outreach.prospecting.stock_subject_max_share of queue_target."""
    return _share_cap("stock_subject_max_share", 0.25)


def stock_entries(exclude: str = "") -> list[dict]:
    """Queued entries the day will still send (not sent, not withdrawn) whose subject is the stock one, oldest first."""
    return [e for e in _live() if e["slug"] != exclude and is_stock_subject(e.get("subject", ""))]


def no_site_cap() -> int:
    """How many businesses with no website the queue may hold at once: outreach.prospecting.no_site_max_share of
    queue_target, rounded down (0.3 x 30 = 9)."""
    return _share_cap("no_site_max_share", 0.3)


def no_site_entries(exclude: str = "") -> list[dict]:
    """Queued entries the day will still send (the set stock_entries counts) for businesses with no website, oldest first."""
    return [e for e in _live() if e["slug"] != exclude and not has_site(e["slug"])]


def no_site_problem(slug: str) -> str:
    """'' unless this business has no website (and no dead domain of its own) and the live queue already holds the
    cap of those — then why, plainly."""
    if has_site(slug):
        return ""
    n, cap = len(no_site_entries(exclude=slug)), no_site_cap()
    if n < cap:
        return ""
    return (f"{slug} has no website (its demo.json names no \"website\" and no \"domain\" of its own) and the queue already holds {n} businesses with no website "
            f"(at most {cap}: outreach.prospecting.no_site_max_share of queue_target) — {NO_SITE_HOW}. The ones already "
            f"queued still send; this one waits until the share is under the cap")


def _subject_problems(subject: str, slug: str, live: list[dict] | None = None, url: str = "") -> list[str]:
    """The subject rails --add and --set-subject share: never the demo's address (an offer-arm email must not carry
    it, §0c, and no subject needs it), unique against what went out in unique_content_days and against the rest of
    the queue, and not one stock subject over the cap."""
    import ramp
    out: list[str] = []
    subj_n = " ".join((subject or "").split()).lower()
    host = re.sub(r"^https?://", "", url or "").split("/")[0].lower()
    try:
        from lib import experiment as EXPT
        names_host = EXPT.names_demo_host(subject)
    except Exception:
        names_host = False
    if names_host or (host and host in subj_n) or ".preview." in subj_n:
        out.append("the subject names the demo's address — describe what is on the page, never where it lives")
    udays = int(ramp.OUT.get("unique_content_days", 14) or 14)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=udays)).isoformat()
    for r in ramp.sent_records():
        if not r.get("sent") or (r.get("mode") or "cold") not in ("cold", None) or str(r.get("ts", "")) < cutoff:
            continue
        if " ".join(str(r.get("subject") or "").split()).lower() == subj_n:
            out.append(f"the subject was already used on {str(r.get('ts', ''))[:10]} — every subject names THIS business's problem")
            break
    for e in (_present() if live is None else live):
        if e["slug"] != slug and " ".join(str(e.get("subject") or "").split()).lower() == subj_n:
            out.append(f"the subject is already queued for {e['slug']}")
    if is_stock_subject(subject):
        n, cap = len(stock_entries(exclude=slug)), stock_cap()
        if n >= cap:
            out.append(f"the subject is the stock 'A first page for …' and the queue already holds {n} (at most {cap}: "
                       f"outreach.prospecting.stock_subject_max_share of queue_target) — it replied at 1.0% over 200 sends, "
                       f"half the rate of a subject naming their own problem; {STOCK_HOW}")
    return out


def add(slug: str, to: str, url: str, subject: str, body_file: str, force: bool = False) -> tuple[bool, list[str], dict]:
    """Validate like the morning's send will, then write ready.json. (ok, problems, entry)."""
    import ramp
    import send_email as SE
    problems: list[str] = []
    slug = (slug or "").strip()
    to = (to or "").strip().lower()
    url = (url or "").strip()
    subject = " ".join((subject or "").split())
    folder = CLIENTS_DIR / slug
    try:
        from lib import experiment as EXPT
        arm = EXPT.arm(to)                       # a NEW entry is assigned by its address (queued today ≥ since)
    except Exception:
        arm = ""
    if not slug or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        problems.append(f"slug {slug!r}: lowercase letters, digits and dashes — the client folder's name")
    elif not folder.is_dir():
        problems.append(f"no client folder {folder}")
    elif not (folder / "index.html").is_file():
        problems.append(f"{slug}/index.html is not built — build_demo.py first")
    elif not has_photo(slug) and body_file and _body_path(body_file).is_file() and no_photo_problem(body_file):
        problems.append(f"{slug}/index.html has no photo of theirs, and {no_photo_problem(body_file)} — or find one (their "
                        f"Facebook page, Google Business Profile, Instagram, Yelp), rebuild, re-check")
    if not ADDR_RE.fullmatch(to):
        problems.append(f"--to is not an email address")
    if not SE.DEMO_LINK_RE.search(url) or not url.startswith("https://"):
        problems.append(f"--url {url!r} is not one of our demo links (https://<slug>.preview.<our domain> or *.vercel.app)")
    if not subject:
        problems.append("--subject is empty")
    bp = _body_path(body_file or "")
    body = ""
    if not body_file or not bp.is_file():
        problems.append(f"--body-file {body_file!r} does not exist")
    else:
        body = bp.read_text(errors="replace")
        if len(body.split()) < 20:
            problems.append("the body is under 20 words — that is not the §0b email")
        n_words, cap = words_before_signoff(body), max_words()
        if n_words > cap:
            problems.append(f"{n_words} words before the sign-off — §0b caps the cold email at {cap} (outreach.tiers.max_cold_words): "
                            f"the demo does the talking, trim it")
        if arm == "offer":
            from lib import experiment as EXPT
            if url and url in body:
                problems.append(f"link test: {to} is in the OFFER arm (outreach.experiments.link_in_first) — the first email "
                                f"describes the page and asks 'want the link?' (CLOSING_PLAYBOOK §0c); the link goes in the "
                                f"reply or the nudge, never in email 1. Take it out")
            elif EXPT.names_demo_host(body):
                problems.append("link test: OFFER arm — the body names the demo's host without https:// (mail clients linkify it, "
                                "so that IS the link): describe the page, never its address (§0c)")
            if not EXPT.offers_link(body):
                problems.append("link test: OFFER arm — the body must offer the page ('want the link? reply with a word and I'll "
                                "send it', §0c) — without the offer the arm says nothing")
        elif url and url not in body:
            problems.append("the demo link is not in the body" + (f" ({to} is in the link test's LINK arm — §0b as always)" if arm else ""))
        if slug and folder.is_dir() and has_photo(slug):
            dp = directory_photo_problem(slug, body)
            if dp:
                problems.append(dp)
        if slug and folder.is_dir() and mark_claim_problem(slug, with_subject(subject, body)):
            problems.append(mark_claim_problem(slug, with_subject(subject, body)))
        if slug and folder.is_dir() and opener_problem(slug, with_subject(subject, body)):
            problems.append(opener_problem(slug, with_subject(subject, body)))
    if problems:
        return False, problems, {}
    # the live demo passed, recently
    hours = int((ramp.OUT.get("tiers") or {}).get("demo_check_hours", 24) or 0)
    checked = ""
    if hours > 0:
        import check_demo
        rec = check_demo.latest_pass(url, hours)
        if not rec:
            problems.append(f"the demo has no passing check_demo.py run in the last {hours}h — python3 agents/check_demo.py {url} "
                            f"\"{CLIENTS_DIR.name}/{slug}/demo.json\" must print DEMO_OK first")
        else:
            checked = rec.get("ts", "")
    # confirmed Google-run — looked up now so the morning's send finds it cached
    st, op, why = ramp.targeting_verdict(to, resolve=True, strict=True)
    if st != "ok":
        problems.append(f"targeting: {why}")
    # never written to; not out
    if to in _sent_addresses():
        problems.append("this address already received a cold email or a nudge — never twice")
    if to in ramp.opted_out_addresses():
        problems.append("this address opted out — permanent")
    if to in ramp.bounced_addresses():
        problems.append("this address hard-bounced before")
    try:
        import check_replies as cr
        if to in cr.held_addresses():
            problems.append("this address is HELD (an ambiguous opt-out waits on the owner)")
    except Exception:
        pass
    # unique subject and opener — against what was sent lately and against the rest of the queue; the subject
    # rails (and the stock-subject cap) are the ones --set-subject applies too
    udays = int(ramp.OUT.get("unique_content_days", 14) or 14)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=udays)).isoformat()
    h = SE._body_hash(body)
    live = _present()   # the queue as it stands — a sent entry's subject is the ledger's business (windowed)
    problems += _subject_problems(subject, slug, live, url)
    # the no-site share: like the stock-subject cap, --force does not lift it (--force is about the queue being full)
    no_site = no_site_problem(slug)
    if no_site:
        problems.append(no_site)
    for r in ramp.sent_records():
        if not r.get("sent") or (r.get("mode") or "cold") not in ("cold", None) or str(r.get("ts", "")) < cutoff:
            continue
        if r.get("body_hash") == h:
            problems.append(f"the opener (first 200 chars) is the one sent on {str(r.get('ts', ''))[:10]} — personalize it")
            break
    for e in live:
        if e["slug"] == slug:
            continue
        if e["to"].lower() == to:
            problems.append(f"this address is already queued under {e['slug']}")
        if e.get("body_hash") == h:
            problems.append(f"the opener is already queued for {e['slug']}")
    if not force:
        try:
            target = int((ramp.OUT.get("prospecting") or {}).get("queue_target", 60) or 60)
        except Exception:
            target = 60
        n_ready = len(ready())
        if n_ready >= target:
            problems.append(f"the queue is full — {n_ready} ready of {target} wanted: stop building, the next night continues "
                            f"(--force queues it anyway)")
    if problems:
        return False, problems, {}
    entry = {"slug": slug, "to": to, "url": url, "subject": subject, "body_file": str(body_file), "body_hash": h,
             "operator": op, "demo_checked_at": checked, "queued_at": now_iso(), **({"arm": arm} if arm else {})}
    (folder / READY).write_text(json.dumps(entry, indent=2) + "\n")
    return True, [], entry


def drop(slug: str) -> bool:
    f = CLIENTS_DIR / slug / READY
    if f.is_file():
        f.unlink()
        return True
    return False


def set_subject(slug: str, subject: str) -> tuple[bool, list[str], dict]:
    """Rewrite a queued entry's subject — the night clearing stock subjects, or a day run that must change one — under
    the same subject rails as --add. Only the subject changes (the old one is kept as subject_was), so the entry keeps
    its place, its check and its arm. Never edit ready.json by hand: nothing would check the new subject."""
    subject = " ".join((subject or "").split())
    e = next((x for x in _present() if x["slug"] == (slug or "")), None)
    p = CLIENTS_DIR / (slug or "") / READY
    if e is None or not p.is_file():
        return False, [f"nothing queued under {slug!r} — sent already, withdrawn by its body file, or never queued"], {}
    if not subject:
        return False, ["--subject is empty"], {}
    if subject == " ".join(str(e.get("subject") or "").split()):
        return False, ["that is the subject it already has"], {}
    problems = _subject_problems(subject, e["slug"], url=e.get("url", ""))
    if not problems:
        try:
            body = _body_path(e.get("body_file", "")).read_text(errors="replace")
        except Exception:
            body = ""
        claim = mark_claim_problem(e["slug"], with_subject(subject, body)) or opener_problem(e["slug"], with_subject(subject, body))
        if claim:
            problems = [claim]
    if problems:
        return False, problems, {}
    try:
        d = json.loads(p.read_text())
    except Exception as ex:
        return False, [f"{p} is unreadable ({type(ex).__name__})"], {}
    d["subject_was"] = d.get("subject_was") or d.get("subject", "")
    d["subject"] = subject
    d["subject_set_at"] = now_iso()
    tmp = p.with_name(READY + ".tmp")
    tmp.write_text(json.dumps(d, indent=2) + "\n")
    tmp.replace(p)
    return True, [], d


def _name(slug: str) -> str:
    try:
        import deals
        return deals.display_name(slug)
    except Exception:
        return slug


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--add", action="store_true", help="queue a built, checked, drafted demo (with --slug --to --url --subject --body-file)")
    ap.add_argument("--slug"); ap.add_argument("--to"); ap.add_argument("--url"); ap.add_argument("--subject"); ap.add_argument("--body-file")
    ap.add_argument("--force", action="store_true", help="with --add: queue it even when the queue already holds queue_target")
    ap.add_argument("--drop", metavar="SLUG", help="remove an entry from the queue")
    ap.add_argument("--count", action="store_true", help="print only how many are ready")
    ap.add_argument("--json", action="store_true", help="the ready entries, oldest first")
    ap.add_argument("--addresses", action="store_true", help="with the list: print the address beside each (run logs only)")
    ap.add_argument("--recheck", action="store_true", help="re-run check_demo on every queued demo whose DEMO_OK is older than --older-than hours (the last night run, so the day never meets a stale check)")
    ap.add_argument("--older-than", type=int, default=None, metavar="H", help="with --recheck: hours (default outreach.tiers.demo_check_hours / 2)")
    ap.add_argument("--stock-subjects", action="store_true",
                    help="queued entries whose subject is the stock 'A first page for …' (oldest first) and the cap "
                         "(outreach.prospecting.stock_subject_max_share of queue_target)")
    ap.add_argument("--no-site", action="store_true",
                    help="queued entries for businesses with no website (oldest first) and the cap "
                         "(outreach.prospecting.no_site_max_share of queue_target)")
    ap.add_argument("--set-subject", metavar="SLUG", help="rewrite a queued entry's subject (with --subject); the --add subject rails apply")
    ap.add_argument("--arm", metavar="ADDR", help="the link test's arm for this address — LINK (§0b, the demo link in the email) or OFFER "
                                                  "(§0c, 'want the link?', the link in the reply) — before drafting")
    a = ap.parse_args()
    if a.arm:
        try:
            from lib import experiment as EXPT
        except Exception as e:
            print(f"ARM=unknown ({e})"); return 1
        if not EXPT.enabled():
            print("ARM=link (the link test is off: outreach.experiments.link_in_first.enabled — every cold email carries the demo link, §0b)")
            return 0
        # the record first (what was SENT, then what was drafted), the hash only for a new address — the same
        # answer the sender and the reply mission's pending line give (lib/experiment.arm_with_source)
        arm, src = EXPT.arm_with_source(a.arm)
        where = {"sent": " (on record: the arm its cold email went out in — the ledger's `variant`; a reply or a nudge "
                         "follows THAT, not a fresh draw)",
                 "queued": " (the arm its queue entry was drafted under)",
                 "queued-before-test": " (queued before the test began — the arm it was written for)",
                 "new": " (a new address: assigned by its hash; --add records it)"}.get(src, "")
        if arm == "offer":
            print(f"ARM=offer — CLOSING_PLAYBOOK §0c: describe the page (built, checked: DEMO_OK still required at --add), ask 'want "
                  f"the link? reply with a word and I'll send it', NO demo link in the email; the link goes in the reply "
                  f"(REPLY_MISSION 4c0) or the nudge (§4). Still queue it with --url so the demo is on record{where}")
        else:
            print(f"ARM=link — CLOSING_PLAYBOOK §0b as always: the demo link in the email{where}")
        return 0
    if a.stock_subjects:
        rows, cap = stock_entries(), stock_cap()
        n_live = len(_live())
        print(f"STOCK {len(rows)} of {n_live} queued subjects are 'A first page for …' (at most {cap})"
              + (f" — OVER by {len(rows) - cap}: rewrite them, oldest first (they send first), with "
                 f"python3 agents/send_queue.py --set-subject <slug> --subject \"<their hook>\" — {STOCK_HOW}" if len(rows) > cap else ""))
        for e in rows:
            print(f"  {e['slug']:<36} queued {str(e.get('queued_at', ''))[:10]}  {e.get('subject', '')}")
        return 0
    if a.no_site:
        rows, cap = no_site_entries(), no_site_cap()
        n_live = len(_live())
        print(f"NO-SITE {len(rows)} of {n_live} queued are businesses with no website (at most {cap})"
              + (f" — AT THE CAP: a new one is refused; {NO_SITE_HOW}. The ones queued still send" if len(rows) >= cap else ""))
        for e in rows:
            print(f"  {e['slug']:<36} queued {str(e.get('queued_at', ''))[:10]}")
        return 0
    if a.set_subject:
        ok, problems, entry = set_subject(a.set_subject, a.subject or "")
        if ok:
            print(f"SUBJECT_SET={entry['slug']} — {entry['subject']!r} (was {entry.get('subject_was', '')!r})")
            return 0
        for p in problems:
            print(f"REFUSED: {p}")
        print(f"SUBJECT_REFUSED={len(problems)} problem(s) — the subject is unchanged")
        return 2
    if a.recheck:
        hours = a.older_than
        if hours is None:
            try:
                import ramp
                hours = max(1, int((ramp.OUT.get("tiers") or {}).get("demo_check_hours", 24) or 24) // 2)
            except Exception:
                hours = 12
        rows = recheck(hours)
        for r in rows:
            if r["result"] != "fresh":
                print(f"  {_name(r['slug']):<36} {r['result'].upper():<7} {r['url']}" + (f" — {r['problems'][0]}" if r["problems"] else ""))
        n = {k: sum(1 for r in rows if r["result"] == k) for k in ("ok", "broken", "fresh")}
        print(f"RECHECK ok={n['ok']} broken={n['broken']} fresh={n['fresh']} — checks older than {hours}h were re-run; a BROKEN demo is out "
              f"of the queue until it passes again (fix the spec or the deploy, redeploy, python3 agents/check_demo.py <url> <spec>)")
        return 2 if n["broken"] else 0
    if a.add:
        ok, problems, entry = add(a.slug or "", a.to or "", a.url or "", a.subject or "", a.body_file or "", force=a.force)
        if ok:
            print(f"QUEUED={entry['slug']} to a {entry['operator']} inbox · demo checked {entry['demo_checked_at'][:16] or 'n/a'}"
                  + (f" · link-test arm {entry['arm']}" if entry.get("arm") else "") + f" · queue now {len(ready())}")
            return 0
        for p in problems:
            print(f"REFUSED: {p}")
        print(f"QUEUE_REFUSED={len(problems)} problem(s) — nothing queued")
        return 2
    if a.drop:
        if drop(a.drop):
            print(f"dropped {a.drop}")
            return 0
        print(f"nothing queued under {a.drop}")
        return 1
    q = ready()
    if a.count:
        print(len(q))
        return 0
    if a.json:
        # the arm as arm_of reads it today — an entry's recorded arm is dropped while the test is off
        print(json.dumps([{**{k: v for k, v in e.items() if k != "arm"}, **({"arm": arm_of(e)} if arm_of(e) else {})} for e in q], indent=2))
        return 0
    try:
        import ramp
        target = int((ramp.OUT.get("prospecting") or {}).get("queue_target", 60) or 60)
    except Exception:
        target = 60
    print(f"QUEUE {len(q)} ready of {target} wanted" + (" — full" if len(q) >= target else f" — {target - len(q)} more to find"))
    for e in q:
        age = datetime.now(timezone.utc) - _ts(e.get("queued_at", ""))
        arm = arm_of(e)
        print(f"  {_name(e['slug']):<36} {e['url']:<52} {e.get('operator', '?'):<8} queued {int(age.total_seconds() // 3600)}h ago"
              + (f"  [{arm}]" if arm else "") + (f"   {e['to']}" if a.addresses else ""))
    arms = {}
    for e in q:
        k = arm_of(e)
        if k:
            arms[k] = arms.get(k, 0) + 1
    if arms:
        print(f"  (link test: {' · '.join(f'{k} arm {v}' for k, v in sorted(arms.items()))} — python3 agents/send_queue.py --arm <addr> before drafting)")
    nop = [e for e in q if not has_photo(e["slug"])]
    if nop:
        print(f"  ({len(nop)} of these have no photo of theirs; each email asks for pictures — sent at most one in three)")
    h = held()
    if h:
        print(f"HELD {len(h)} — each a one-line edit to the body file, then it sends: a no-photo page whose email does not say so "
              f"(§0b: 'built from your words for now — if you send me three or four photos … I'll drop them in' — or find a photo "
              f"on their Facebook / Google Business Profile / Instagram / Yelp, rebuild, check_demo), directory photos the email "
              f"calls their own ('from the photos on your <directory> listing'), 'a web designer in the Sierra foothills' to a "
              f"business outside California ('a web designer in California'), or a body over the §0b word cap")
        for e in h:
            print(f"  {_name(e['slug']):<36} {hold_reason(e)}" + (f"   {e['to']}" if a.addresses else ""))
    b = broken()
    if b:
        newest = _newest_checks()
        print(f"BROKEN {len(b)} — the newest check_demo run on the live page failed; fix the spec or the deploy, redeploy, "
              f"python3 agents/check_demo.py <url> <spec>, and it is back in the queue")
        for e in b:
            print(f"  {_name(e['slug']):<36} {_broken_reason(e, newest)}" + (f"   {e['to']}" if a.addresses else ""))
    w = withdrawn()
    if w:
        print(f"WITHDRAWN {len(w)} — opted out, hard-bounced, replied or HELD since queueing; out of the queue by itself, nothing to do")
        for e in w:
            print(f"  {_name(e['slug'])}" + (f"   {e['to']}" if a.addresses else ""))
    st, cap = stock_entries(), stock_cap()
    if len(st) > cap:
        print(f"STOCK {len(st)} queued subjects are 'A first page for …' (at most {cap}) — python3 agents/send_queue.py "
              f"--stock-subjects lists them; rewrite the oldest with --set-subject <slug> --subject \"<their hook>\"")
    ns, ns_cap = no_site_entries(), no_site_cap()
    if ns and len(ns) >= ns_cap:
        print(f"NO-SITE {len(ns)} queued are businesses with no website (at most {ns_cap}) — a new one is refused at --add; "
              f"{NO_SITE_HOW} (python3 agents/send_queue.py --no-site lists them; they still send)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
