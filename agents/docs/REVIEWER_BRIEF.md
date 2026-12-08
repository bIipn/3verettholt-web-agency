# Brief for the code reviewer — read this before reviewing `agents/`

You're reviewing an autonomous web-design agency built for Your Name, a solo
founder. It runs on a self-hosted **OpenClaw gateway** on a VPS, with agents
executing via the **Claude Code CLI on his Claude Max subscription** (flat cost,
not metered API). This brief explains what it is and — more importantly — the
**deliberate design choices** so you don't flag them as bugs. Please review for
real defects (correctness, security, money/legal safety), not for "why not use a
framework" — those were conscious calls, explained below.

## What it does (the daily loop)

Finds local businesses (their home county wineries/restaurants) → grades their
website → builds a cinematic one-page demo from their REAL data + photos →
deploys it live to Vercel → reaches out (email, or contact-form/DM/call-sheet if
no email) → catches replies → on a clear yes mints and sends a Stripe payment
link itself (`closing.autosend_payment_link: true`) at a price from
`closing.price_tiers` → delivers the paid site onto the client's own domain →
tells the owner what happened at each step. The gates are in CODE, not in a
person: price_tiers bounds every amount, the ramp bounds every send, opt-outs
and CAN-SPAM are refused in code, and no AI ever places a phone call.

## The files (all in `agents/`, ~dependency-light: requests + PyYAML + stdlib)

- `config.yaml` — single source of truth: outreach rails, the schedule, prices,
  payment and launch settings, the cold-outreach switch.
- `send_email.py` — SMTP sender (Namecheap Private Email + Google Workspace mailboxes) with CAN-SPAM rails
  enforced in code: refuses without a physical address, dedup, daily cap, pacing,
  unsubscribe footer, stop_on_reply, dry-run default.
- `check_replies.py` — IMAP reply-catcher; feeds stop_on_reply + surfaces leads.
- `prepare_payment.py` — creates Stripe Payment Links (server-side, secret key).
- `fetch_images.py` — downloads a prospect's real photos into the demo folder
  (so they deploy from our own domain, not blocked hotlinks), recording the page
  of theirs each came from; `build_demo.py` refuses any photo it cannot trace to
  the business (lib/photo_sources.py).
- `grade_site.py` — 0-100 / A-F website grader; the outreach hook + qualifier.
- `docs/DESIGN_BRIEF.md` — art direction so demos aren't generic.

## Deliberate choices — NOT defects, please don't flag as such

1. **Single-file HTML demos, no React/framework.** Intentional. It's what makes
   `vercel --prod` deploy in one step with no build. Adding a framework would
   trade the biggest architectural advantage for complexity. Correct for the use.
2. **Dependency-light (requests + stdlib), raw Stripe/SMTP over HTTP, no SDKs.**
   Intentional — runs headless on a VPS with minimal install surface. Fine.
3. **Secrets in `clawbot.env` (gitignored), passed as env vars.** Standard for
   this deployment; the file is confirmed gitignored. Real keys are NEVER in git.
4. **Gates in code, not in a person (AI-calling banned).** By design. The agent
   sells, closes and delivers on its own; what bounds it is `closing.price_tiers`
   (an amount outside the tier is refused), the ramp and daily caps, opt-out
   suppression and the CAN-SPAM footer — all enforced in code, none of them a
   judgement call. the owner is notified, not asked. `never_ai_call: true` is a
   legal choice (AI cold-calls are TCPA-illegal).
5. **`p=none` DMARC, 3-5/day send cap, warmup posture.** Deliberate — young
   domain being warmed. Not a misconfiguration.

## WHERE TO ACTUALLY FOCUS your review (the parts that matter)

Please dig hard here:
- **`prepare_payment.py` + `send_email.py`** — money and outbound-comms paths.
  Any way these send/charge without the intended gate? Any rail that can be
  silently bypassed (dedup, cap, stop_on_reply, dry-run)? Amount/rounding bugs?
- **`send_email.py` CAN-SPAM enforcement** — is the footer/address/unsubscribe
  actually always applied? Can a send escape the rails?
- **`fetch_images.py` / `grade_site.py`** — they fetch attacker-influenced URLs
  and parse untrusted HTML. SSRF, path traversal on `--dest`, resource exhaustion,
  crashes on malformed input?
- **`check_replies.py`** — correct matching of replies to prospects? Any way a
  non-prospect is treated as one, or a reply missed?
- **`config.yaml`** — any rail with an unsafe default? (e.g. does `mode` default
  correctly? is a missing key handled?)
- **General correctness** — error handling, edge cases (empty inputs, network
  failure, malformed API responses), and any place a failure fails *open* (does
  something unsafe) instead of *closed* (refuses safely).

## The bar

This handles real money (Stripe live key), real outbound email under the owner's
name, and legal-compliance rails (CAN-SPAM, TCPA). A bug here isn't cosmetic —
it can spend money, spam people, or break the law. Review it like that. Flag
anything that fails open, bypasses a gate, or mishandles a secret. Skip the
"consider a framework" notes — those tradeoffs were made on purpose.
