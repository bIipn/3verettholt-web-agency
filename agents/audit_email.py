#!/usr/bin/env python3
"""Write an audit-first cold email in seconds — the volume tier.

The demo-first email needs 20-30 minutes of building. The audit-first email
needs one VERIFIED finding and a human sentence around it, so this script
writes it: six subject shapes and four body shapes, chosen by a hash of the
address, every one built around the business name and the finding, so no
two prospects ever get the same subject or opener (send_email.py refuses
repeats). Plain text, 4-5 sentences, no hype, no "AI".

  python3 agents/audit_email.py --business "Northgate Lockers" --to contact4@example.com \\
      --finding "the address on your CAMP listing, exeter-meats.com, doesn't exist any more" \\
      --source "your CAMP listing" [--first-name Richard] [--kind "butcher shop"] [--town Tulare] \\
      --out /tmp/draft.txt
  → prints SUBJECT=... then the body; --out writes the body for send_email.py --body-file

The finding MUST be something a tool verified (grade_site.py verified_down,
a certificate error, a frameset to a 404, a listing address that is
NXDOMAIN on public DNS). Never "looks dated".
"""
from __future__ import annotations
import argparse
import hashlib
import re
import sys

SUBJECTS = [   # every shape carries the business name — send_email refuses a reused subject
    "{poss} website",
    "{poss} website on {source_short}",
    "quick note about {business}",
    "{business}: your site on a phone",
    "noticed something on {poss} site",
    "{fn_or_business}, quick one about {poss} website",
]
BODIES = [
    """Hi {greet} — I'm a web designer up in the Sierra foothills and I looked up {business}{where} this week. {Finding_cap}, so anyone who taps it gets nothing, and I'd guess that's costing you {loss} you never hear about.

I build phone-first one-page sites for {kind_plural} like yours, from your real photos. If you'd like, I'll build you a free preview this week, no strings, yours to keep either way. Just reply "sure" and I'll get going.

— Your Name""",
    """Hi {greet},

Quick heads-up about {business}{where} from a designer in the foothills: {finding}. I found it through {source}, which is exactly where a new customer would find it too, and it means they land on nothing.

I'd happily build {business} a free preview of a proper phone-first page this week, using your own photos, with no obligation at all. Want me to? A one-word reply is plenty.

— Your Name""",
    """{greet} — I checked {poss} web presence{where} this week before reaching out, and {finding}. That's a lot of {loss} slipping past, because the first thing people do is tap the link.

I'm a web designer in the Sierra foothills and I build simple, fast, phone-first sites for {kind_plural}. If it would help, I'll put together a free preview for {business} this week and you decide after you've seen it. Reply "sure" if you'd like that.

— Your Name""",
    """Hi {greet} — one specific thing about {business}{where}, then I'll get out of your way: {finding}. I noticed it via {source}, and it means the people looking for you right now are hitting a wall.

I design phone-first sites for {kind_plural} from up in the foothills, and I'd like to build you a free preview this week so you can see the difference before deciding anything. Just reply "sure" and I'll start.

— Your Name""",
]
LOSS = {"restaurant": "table bookings", "cafe": "orders", "winery": "tasting visits", "brewery": "taproom visits",
        "inn": "bookings", "hotel": "bookings", "b&b": "bookings", "shop": "orders", "store": "orders",
        "butcher": "orders", "farm": "orders", "ranch": "orders", "salon": "appointments", "spa": "appointments",
        "dentist": "appointments", "clinic": "appointments", "contractor": "jobs", "landscap": "jobs",
        "plumb": "calls", "electric": "calls", "roof": "jobs", "auto": "jobs", "mechanic": "jobs",
        "yoga": "class sign-ups", "gym": "sign-ups", "market": "customers", "bakery": "orders"}


def _plural(kind: str) -> str:
    k = (kind or "local businesses").strip().lower()
    if k.endswith("ss"):
        return k + "es"
    if k.endswith("s"):
        return k
    if k.endswith("y") and not k.endswith(("ay", "ey", "oy", "uy")):
        return k[:-1] + "ies"
    if k.endswith(("sh", "ch", "x", "z")):
        return k + "es"
    return k + "s"


def _loss(kind: str) -> str:
    words = re.findall(r"[a-z&]+", (kind or "").lower())
    for key, v in LOSS.items():
        if any(w.startswith(key) for w in words):
            return v
    return "customers"


def _possessive(name: str) -> str:
    n = name.strip()
    if re.search(r"['’]s$", n, re.I):
        return n
    if n.endswith(("s", "S")):
        return n + "'"
    return n + "'s"


def _site_line() -> str:
    """The agency's own domain under the sign-off, once config names one
    (plain text, no scheme — it is a signature, not a second link)."""
    try:
        from lib.config import CFG
        dom = str((CFG.get("agency_site") or {}).get("domain") or "").strip()
        return f"\n{dom}" if dom else ""
    except Exception:
        return ""


def compose(business: str, to: str, finding: str, source: str, first_name: str = "", kind: str = "",
            town: str = "", proof: str = "") -> tuple[str, str]:
    """(subject, body). `proof` is the one line that answers "is this person
    real": the most recent LIVE client site, e.g. "Hollis Organic Farm in
    Nevada City — hollisfarm.com" (CLOSING_PLAYBOOK §0b). It lands after the
    offer and before the sign-off; empty = no proof line (no live client yet)."""
    h = int(hashlib.sha1(to.strip().lower().encode()).hexdigest(), 16)
    finding = finding.strip().rstrip(".")
    finding_cap = finding[0].upper() + finding[1:] if finding else ""
    source = source.strip() or "your listing"
    source_short = re.sub(r"^(your|the)\s+", "", source, flags=re.I)
    fn = first_name.strip()
    poss = _possessive(business)
    subj = SUBJECTS[h % len(SUBJECTS)].format(business=business, poss=poss, source_short=source_short,
                                               fn_or_business=fn or business)
    body = BODIES[(h // 7) % len(BODIES)].format(
        greet=fn or "there", business=business, poss=poss, finding=finding, Finding_cap=finding_cap,
        source=source, loss=_loss(kind or business), kind_plural=_plural(kind) if kind else "local businesses",
        where=f" in {town.strip()}" if town.strip() else "")
    body = body.rstrip()
    proof = " ".join(proof.split()).strip().rstrip(".")
    if proof:
        head, sep, tail = body.rpartition("\n\n— Your Name")
        if sep:
            body = f"{head}\n\nI did this for {proof}, if you want to see one on a real business.{sep}{tail}"
    body = body + _site_line()
    return subj, body


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--business", required=True); ap.add_argument("--to", required=True)
    ap.add_argument("--finding", required=True, help="one VERIFIED sentence, lower-case start, no trailing period")
    ap.add_argument("--source", default="your listing", help='where you found the link, e.g. "your Yelp listing"')
    ap.add_argument("--first-name", default=""); ap.add_argument("--kind", default=""); ap.add_argument("--town", default="")
    ap.add_argument("--proof", default="", help='one live client site as proof: "Hollis Organic Farm in Fairview — hollisfarm.com"')
    ap.add_argument("--out", help="write the body here for send_email.py --body-file")
    a = ap.parse_args()
    subj, body = compose(a.business, a.to, a.finding, a.source, a.first_name, a.kind, a.town, a.proof)
    print(f"SUBJECT={subj}")
    print(body)
    if a.out:
        with open(a.out, "w") as f:
            f.write(body + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
