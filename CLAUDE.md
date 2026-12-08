# CLAUDE.md — operating guide for AI agents in this repo

This repo is a working web-design agency: a public website, one folder per client,
and a machine that finds small businesses, builds each one a free preview site
from their own photos, emails it, answers replies, takes payment and launches the
finished site on the client's own domain. You are working inside it.

## First, know the state

- `agents/config.yaml` → `outreach.cold_outreach`. **`false` means no cold email
  and no follow-up goes out, from anyone.** Answer replies and deliver to clients
  only. Never flip it yourself; the owner decides.
- `03 - CLIENTS/NEEDS-OWNER.md` — what is waiting on the owner right now.
- `03 - CLIENTS/pipeline.md` — every deal and its stage.
- `python3 agents/ramp.py` — today's send budget, gates and follow-ups.
- `bash agents/deploy/health_check.sh` — the live machine's health in counts and ages.

## Where to look

| You need to… | Read |
|---|---|
| Understand the system | `README.md`, then `agents/README.md` |
| Set it up for someone new | `SETUP.md` (step by step, with checks) |
| Find and build prospects | `agents/PROSPECT_MISSION.md` |
| Send and follow up | `agents/MISSION.md` |
| Answer a reply, quote, take payment, launch | `agents/REPLY_MISSION.md` |
| Price, handle objections, write the proposal | `agents/CLOSING_PLAYBOOK.md` |
| Build a demo that looks right | `agents/docs/DESIGN_BRIEF.md` |
| Run or repair the server | `agents/LIVE_OPS.md` |

## How to act

- **Use the tools, not your own versions of them.** Sending is `send_email.py`,
  money is `prepare_payment.py` / `check_payments.py`, launching is
  `launch_site.py`. They enforce the rules in code; a refusal is an answer, never
  something to route around.
- **Dry-run first.** `send_email.py` without `--send` shows exactly what would go
  out and from which mailbox. Read it, then send.
- **Decide what the playbook already decides.** Prices come from
  `closing.quote` / `closing.price_tiers`; payment timing from
  `closing.pay_when_live`; delivery is end to end. Don't ask the owner for any of
  these. Report what you did.
- **Ask only for what a person must physically do:** buy something, log in to a
  registrar, create an account or key, take a phone call.
- **End every run with the report:** `python3 agents/run_summary.py` (Telegram)
  and a fresh `03 - CLIENTS/NEEDS-OWNER.md`.
- **Run the tests before you push code:**
  `for t in agents/tests/test_*.py; do python3 "$t"; done; for t in agents/tests/test_*.sh; do bash "$t"; done`

## How to write to people

The voice is the owner's: short, plain, specific, warm. One finding about their
own site, the link to the preview, one question. No hype, no "I hope this finds
you well", no exclamation marks, no pressure. `CLOSING_PLAYBOOK.md` has the
templates for every situation: first reply, price, objections, a no, delivery,
the review ask.

- Answer every real reply the same day.
- A "no" gets one gracious line, an offer to stay in touch, and nothing more.
- An opt-out ("stop", "unsubscribe", "remove me") is permanent. Never email them again.
- Never promise rankings, traffic or results. Never invent a review, an award,
  a client or a fact about the business.

## Never

- Commit secrets. They live in `agents/deploy/clawbot.env` (gitignored).
- Print or paste email addresses, reply text, tokens or payment links into chat or logs.
- Send cold email or follow-ups while `outreach.cold_outreach` is `false`.
- Phone or text anyone. The machine never dials.
- Use stock photos or anyone else's images in a client's site.
- Buy a domain or an account for a client in the agency's name. Client assets are
  always in the client's own name.
- Force-push, rebase shared history, or skip a failing test to get to green.
