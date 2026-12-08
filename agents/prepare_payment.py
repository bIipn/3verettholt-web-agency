#!/usr/bin/env python3
"""Prepare a Stripe Payment Link for a web-design client — tier-gated, not human-gated.

When a prospect says yes, the reply mission runs this ITSELF
(`closing.autosend_payment_link: true`), emails the link, and tells the owner
afterwards with client + amount + link. It does not ask him first: the gate is
the price tier, not a person. `tier_ok()` refuses any amount outside
`closing.price_tiers` — or anything that is not half of one for --stage
first/balance — so the only prices that can leave this tool are prices the owner
set. Generating a link moves NO money either way: the client pays only if they
click and enter a card, and nothing here ever charges anyone.

Auth: STRIPE_SECRET_KEY in clawbot.env. Use a sk_test_ key to trial it (creates
fake links you can click through with card 4242 4242 4242 4242), sk_live_ to take
real payments. Dependency-light — just `requests`, no Stripe SDK.

  python3 agents/prepare_payment.py --amount 1500 --client "Copper Hub Winery" \
      --slug iron-hub-winery --description "Cinematic one-page website — design, build, deploy"
  python3 agents/prepare_payment.py --amount 400 --client "Hollis Organic Farm" \
      --slug hollis-organic-farm --stage first --description "Website — first half"
  python3 agents/prepare_payment.py --amount 75 --client "Hollis Organic Farm" \
      --slug hollis-organic-farm --stage care --description "Monthly care — updates and upkeep"
  python3 agents/prepare_payment.py --portal --slug hollis-organic-farm   # self-serve cancel/card link
  python3 agents/prepare_payment.py --amount 800 --client "Copper Hub Winery" --slug iron-hub-winery \
      --stage full --after-live --description "One-page website — live on your domain"   # pay when live

--after-live marks the PAY-WHEN-LIVE link (closing.pay_when_live): the site is
already working on their own domain and this is the one link for the price
(--stage full), or the second half of the old order (--stage balance). It is
refused until launch_site.py has seen the site LIVE= on their domain, and the
log row carries after_live: true — check_payments.py reads that to give the
link its one nudge, the one unpaid notice and, if nothing is ever paid, the
release date. A link without it is an up-front link, chased exactly as before.

--stage care is the ONLY recurring link: a monthly subscription priced inside
closing.price_tiers.monthly_care, which the client can cancel any time. Stripe
bills it every month on its own; nothing here ever charges a card.

Rails: the amount must sit inside a one-time tier of closing.price_tiers (or
be exactly half of one for --stage first / balance, or inside monthly_care for
--stage care); --slug must be a real client folder; a second link for the same
client must say --stage first, balance or care, and there is only ever one of
each. check_payments.py watches every link and, the moment one is paid, the
reply mission picks it up in that client folder without anyone telling it to.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import sys
from pathlib import Path

import requests

from lib.config import CFG
from lib.state import STATE_DIR, append_jsonl, now_iso

STRIPE_API = "https://api.stripe.com/v1"
PAY_LOG = STATE_DIR / "payments_prepared.jsonl"
CLIENTS = Path(__file__).resolve().parent.parent / "03 - CLIENTS"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
STAGES = ("full", "first", "balance", "care")   # one link, the 50/50 split's two halves, or monthly care
MONTHLY = "monthly_care"
# a pay-when-live link is the price of a site that already works on their domain: the whole price, or the
# second half of the old order. A first half or a care plan is never "after live" — the first half is the
# up-front money, and care is a subscription Stripe bills on its own.
AFTER_LIVE_STAGES = ("full", "balance")
LIVE_STAGES = ("live", "announced")              # launch_site.py stages where the site serves their domain


def one_time_tiers() -> dict[str, tuple[float, float]]:
    """The ONLY legal one-time prices: closing.price_tiers minus the monthly one."""
    tiers = (CFG.get("closing") or {}).get("price_tiers") or {}
    out = {}
    for name, rng in tiers.items():
        if name == "monthly_care" or not isinstance(rng, (list, tuple)) or len(rng) != 2:
            continue
        out[name] = (float(rng[0]), float(rng[1]))
    return out


def monthly_tier() -> tuple[float, float] | None:
    rng = ((CFG.get("closing") or {}).get("price_tiers") or {}).get(MONTHLY)
    return (float(rng[0]), float(rng[1])) if isinstance(rng, (list, tuple)) and len(rng) == 2 else None


def tier_ok(amount: float, stage: str) -> tuple[bool, str]:
    """A full link must sit inside a one-time tier; a half (first/balance) must
    be half of a price that does; care must sit inside the monthly tier."""
    if stage == "care":
        rng = monthly_tier()
        if not rng:
            return False, f"closing.price_tiers has no {MONTHLY} tier in agents/config.yaml"
        lo, hi = rng
        if lo <= amount <= hi:
            return True, MONTHLY
        return False, (f"${amount:g}/mo is outside {MONTHLY} ${int(lo)}–{int(hi)}; "
                       f"prices come only from closing.price_tiers")
    tiers = one_time_tiers()
    if not tiers:
        return False, "closing.price_tiers has no one-time tier in agents/config.yaml"
    whole = amount if stage == "full" else amount * 2
    for name, (lo, hi) in tiers.items():
        if lo <= whole <= hi:
            return True, name
    ranges = ", ".join(f"{n} ${int(lo)}–{int(hi)}" for n, (lo, hi) in tiers.items())
    return False, (f"${amount:g}{' x2' if stage != 'full' else ''} is outside every one-time tier ({ranges}); "
                   f"prices come only from closing.price_tiers")


def check_slug(slug: str) -> str:
    s = (slug or "").strip().lower()
    if not SLUG_RE.match(s):
        raise ValueError(f"bad --slug {slug!r} (lowercase letters, digits, dashes — the 03 - CLIENTS folder name)")
    if not (CLIENTS / s / "index.html").exists():
        raise ValueError(f"03 - CLIENTS/{s}/index.html does not exist — a yes always follows a built demo")
    return s


def _dead_links() -> set:
    """Links retired by check_payments (--void) or unwatchable under this key:
    they no longer block a fresh link for the same client and stage."""
    ev = STATE_DIR / "payments_events.jsonl"
    out = set()
    if ev.exists():
        for line in ev.read_text().splitlines():
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get("event") in ("void", "unwatchable") and e.get("link_id"):
                out.add(e["link_id"])
    return out


def existing_links(slug: str) -> list[dict]:
    if not PAY_LOG.exists():
        return []
    dead = _dead_links()
    out = []
    for line in PAY_LOG.read_text().splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("slug") == slug and r.get("link_id") not in dead:
            out.append(r)
    return out


def launch_stage(slug: str) -> str | None:
    """The launch stage launch_site.py has on file for this client ('' when none, None when unreadable)."""
    try:
        import launch_site
        return str((launch_site.launches().get(slug) or {}).get("stage") or "")
    except Exception:
        return None


def after_live_refusal(slug: str, stage: str) -> str:
    """'' when an --after-live link may be minted, else why not.

    The after-live link starts the clock that ends in the unpaid notice and the
    release date, so minting one before the site works on their domain would
    start that clock on a client who has nothing to pay for yet."""
    if stage not in AFTER_LIVE_STAGES:
        return (f"--after-live goes only with --stage {' or --stage '.join(AFTER_LIVE_STAGES)} "
                f"(the whole price once it is live, or the old order's second half) — not --stage {stage}")
    ls = launch_stage(slug)
    if ls is None:
        return "cannot read the launch state (agents/state/launches.jsonl) to confirm the site is live — not minting blind"
    if ls not in LIVE_STAGES:
        return (f"--after-live is minted with the you're-live note, once launch_site.py has seen LIVE= on their domain "
                f"(the launch for {slug} is {ls or 'not on file'}). Until then nothing is due.")
    return ""


def _stripe_post(path: str, key: str, data: dict) -> dict:
    r = requests.post(f"{STRIPE_API}/{path}", auth=(key, ""), data=data, timeout=30)
    r.raise_for_status()
    return r.json()


def create_payment_link(amount_dollars, client: str, description: str, key: str, slug: str = "", stage: str = "full"):
    cents = int(round(float(amount_dollars) * 100))
    if cents < 100:
        raise ValueError("amount must be at least $1.00")
    # 1. a price with an inline product (named for the client's invoice line).
    # --stage care makes it RECURRING, which is what turns the link below into
    # a subscription: Stripe then bills the same card every month until the
    # client cancels. Every other stage stays a single charge.
    fields = {
        "unit_amount": cents,
        "currency": "usd",
        "product_data[name]": description or f"Web design — {client}",
    }
    if stage == "care":
        fields["recurring[interval]"] = "month"
    price = _stripe_post("prices", key, fields)
    # 2. a payment link for that price. The completed-session limit of 1 means a
    # leaked or re-sent URL can't be paid twice (code-review finding 8) — and on
    # a subscription it means one sign-up, not one month.
    link = _stripe_post("payment_links", key, {
        "line_items[0][price]": price["id"],
        "line_items[0][quantity]": 1,
        "restrictions[completed_sessions][limit]": 1,
        # cards settle instantly; a bank debit would complete the session days
        # before the money is confirmed and leave the watcher in limbo
        "payment_method_types[0]": "card",
        "metadata[client]": client,
        "metadata[slug]": slug,
        "metadata[stage]": stage,
    })
    return link["url"], price["id"], link["id"]


def paid_customer(slug: str) -> tuple[str, str]:
    """(customer_id, client) from this client's newest paid care subscription."""
    path = STATE_DIR / "payments_events.jsonl"
    if not path.exists():
        return "", ""
    best = None
    for line in path.read_text().splitlines():
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("event") == "paid" and e.get("slug") == slug and e.get("stage") == "care" and e.get("customer"):
            best = e
    return (best.get("customer", ""), best.get("client", "")) if best else ("", "")


def portal_link(slug: str, key: str) -> int:
    """A Stripe customer-portal URL for a subscribed client: change the card,
    see invoices, cancel. Mint it WHEN YOU SEND IT — the URL is short-lived and
    single-use, so one pasted into a draft for later will be dead on arrival."""
    cus, client = paid_customer(slug)
    if not cus:
        print(f"REFUSED — no paid monthly-care subscription on file for {slug} "
              f"(agents/state/payments_events.jsonl). Nothing to manage yet.")
        return 2
    try:
        sess = _stripe_post("billing_portal/sessions", key, {"customer": cus})
    except Exception as e:
        print(f"Stripe error: {e}")
        if "configuration" in str(e).lower():
            print("The customer portal has no default configuration yet — turn it on once at "
                  "https://dashboard.stripe.com/settings/billing/portal (allow cancellation), then re-run.")
        return 3
    print(f"Customer portal for {client or slug} — send it now, it expires quickly:")
    print(sess.get("url", "(no url in response)"))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--amount", help="price in US dollars, e.g. 1500 (per month for --stage care)")
    ap.add_argument("--client", default="")
    ap.add_argument("--description", default="")
    ap.add_argument("--slug", required=True,
                    help="03 - CLIENTS/<slug> — the folder check_payments.py hands delivery to when this is paid")
    ap.add_argument("--stage", choices=STAGES, default="full",
                    help="full (one link) | first / balance (the 50/50 split's two halves) | care (monthly subscription)")
    ap.add_argument("--portal", action="store_true",
                    help="no new link: a customer-portal URL for --slug's subscription (cancel / change card)")
    ap.add_argument("--after-live", action="store_true",
                    help="the pay-when-live link (--stage full or balance), minted once the site is LIVE on their "
                         "domain; recorded as after_live so check_payments.py can nudge, notice and release on it")
    args = ap.parse_args()

    try:
        slug = check_slug(args.slug)
    except ValueError as e:
        print(f"REFUSED — {e}")
        return 2
    if args.portal:
        key = os.getenv("STRIPE_SECRET_KEY", "").strip()
        if not key:
            print("REFUSED — STRIPE_SECRET_KEY not set in clawbot.env.")
            return 2
        return portal_link(slug, key)
    if not args.amount or not args.client:
        print("REFUSED — --amount and --client are required to prepare a link")
        return 2
    try:
        amount = float(args.amount)
    except ValueError as e:
        print(f"REFUSED — {e}")
        return 2
    ok, why = tier_ok(amount, args.stage)
    if not ok:
        print(f"REFUSED — {why}")
        return 2
    if args.after_live:
        no = after_live_refusal(slug, args.stage)
        if no:
            print(f"REFUSED — {no}")
            return 2
    prior = existing_links(slug)
    if args.stage == "care":
        dupes = [r for r in prior if r.get("stage") == "care"]
        if dupes:
            print(f"REFUSED — {slug} already has a monthly-care link ({dupes[-1].get('link_id')}). A second one "
                  f"would mean two subscriptions billing the same client every month. Send the existing link: "
                  f"{dupes[-1].get('url', '(see agents/state/payments_prepared.jsonl)')}")
            return 2
    prior_one_time = [r for r in prior if (r.get("stage") or "full") != "care"]
    if prior_one_time and args.stage == "full":
        print(f"REFUSED — {slug} already has {len(prior_one_time)} prepared link(s); a second link must say what it is: "
              f"--stage first or --stage balance (or check agents/state/payments_prepared.jsonl; a link that was never "
              f"real money: python3 agents/check_payments.py --void <client>)")
        return 2
    if args.stage == "balance":
        dupes = [r for r in prior if r.get("stage") == "balance"]
        if dupes:
            print(f"REFUSED — {slug} already has a balance link ({dupes[-1].get('link_id')}). A second one would "
                  f"mean two live links for the same half and two separate chases. Send them the existing link: "
                  f"{dupes[-1].get('url', '(see agents/state/payments_prepared.jsonl)')}")
            return 2
        firsts = [r for r in prior if r.get("stage") == "first"]
        if firsts and abs(float(firsts[-1].get("amount") or 0) - amount) > 0.01:
            print(f"REFUSED — the balance must equal the first half (${float(firsts[-1]['amount']):g}); "
                  f"the agreed price never moves")
            return 2

    key = os.getenv("STRIPE_SECRET_KEY", "").strip()
    if not key:
        print("REFUSED — STRIPE_SECRET_KEY not set in clawbot.env.")
        return 2

    mode = ("TEST" if key.startswith("sk_test_")
            else "LIVE" if key.startswith("sk_live_") else "UNKNOWN")
    try:
        url, price_id, link_id = create_payment_link(amount, args.client, args.description, key, slug, args.stage)
    except Exception as e:
        print(f"Stripe error: {e}")
        return 3

    row = {"ts": now_iso(), "client": args.client, "slug": slug, "stage": args.stage,
           "amount": f"{amount:g}", "tier": why, "description": args.description, "url": url,
           "price_id": price_id, "link_id": link_id, "mode": mode}
    if args.stage == "care":
        row["interval"] = "month"
    if args.after_live:
        row["after_live"] = True     # check_payments.py: the one nudge, the one notice, the release date
    append_jsonl(PAY_LOG, row)
    per = "/mo" if args.stage == "care" else ""
    print("=" * 60)
    print(f"[{mode} MODE] {'Monthly subscription' if args.stage == 'care' else 'Payment link'} for "
          f"{args.client} — ${amount:g}{per} ({args.stage}{', after live' if args.after_live else ''}, tier {why})")
    print(f"Description: {args.description or ('Web design — ' + args.client)}")
    print(url)
    print("=" * 60)
    if args.stage == "care":
        print(f"RECURRING: the card is billed ${amount:g} every month from the day they sign up, by Stripe, "
              f"until they cancel. Say that in the email, in those words.")
        print(f"Cancel/change card: python3 agents/prepare_payment.py --portal --slug {slug} "
              f"(mint it when you send it — the URL expires quickly)")
    if mode == "LIVE":
        print("This is a LIVE link — real card charges. Send only to an approved client.")
    elif mode == "TEST":
        print("TEST link — pay with card 4242 4242 4242 4242, any future date/CVC.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
