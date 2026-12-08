<div align="center">

# AI Web Design Agency

**A web design agency that runs itself.** It finds small businesses with a broken or
missing website, builds each one a free preview from their own photos, emails it,
answers the replies, takes payment and puts the finished site live on the client's
own domain, inside hard limits that keep your sending domain out of spam.

![Python](https://img.shields.io/badge/python-3.11+-3776AB?logo=python&logoColor=white)
![Claude Code](https://img.shields.io/badge/runs_on-Claude_Code-D97757)
![Tests](https://img.shields.io/badge/tests-1%2C800%2B_checks-2ea44f)
![Hosting](https://img.shields.io/badge/sites-Vercel-000000?logo=vercel)
![Payments](https://img.shields.io/badge/payments-Stripe-635BFF?logo=stripe&logoColor=white)

[How it works](#how-it-works) · [What you need](#what-you-need) · [Set it up](#set-it-up) · [Safety](#safety-built-in) · [Layout](#where-everything-is) · [FAQ](#faq)

</div>

---

## Why it works

Cold email to small businesses usually fails because it's generic: "I can make you a
better website." This machine leads with proof instead.

1. It finds a business whose website has a problem a customer would notice: a
   certificate warning, a dead domain, a menu that won't open on a phone, no site at all.
2. It **builds that business a finished preview site first**, from their own photos
   and words, live at a link like `joes-bbq.preview.youragency.com`.
3. The email is short: one specific thing it noticed, the link, one question.

The owner opens a working site with their own name and photos on it. That converts
far better than a pitch.

---

## How it works

```mermaid
flowchart LR
    A[Find<br/>grade local sites] --> B[Build<br/>a preview from their photos]
    B --> C[Check<br/>every link, on a phone]
    C --> D[Email<br/>within safe daily limits]
    D --> E[Reply<br/>answered the same day]
    E --> F[Get paid<br/>Stripe link]
    F --> G[Launch<br/>on their domain]
    G --> H[Care<br/>monthly plan, review ask]
```

| Step | What happens | Done by |
|---|---|---|
| **Find** | Works business directories, grades each website, keeps the ones with a visible problem | `sweep.py`, `grade_site.py` |
| **Build** | Collects the business's own photos, writes a site spec, builds a phone-first one-page site with a 3D logo hero | `fetch_images.py`, `build_demo.py` |
| **Check** | Loads the live preview like a customer would and refuses to send it if anything is broken | `check_demo.py` |
| **Email** | Sends a short, specific email from your own mailboxes, a few a day at first, more as your reputation earns it | `send_queue.py`, `send_email.py`, `ramp.py` |
| **Reply** | Reads every inbox every 30 minutes; a real reply gets a real answer that day, from the playbook | `check_replies.py`, `REPLY_MISSION.md` |
| **Get paid** | Quotes only your configured prices, makes a Stripe payment link, notices when it's paid | `prepare_payment.py`, `check_payments.py` |
| **Launch** | Deploys the site, attaches the client's domain, emails them the exact DNS steps for *their* registrar, confirms it's live | `launch_site.py` |
| **Report** | Sends you a short Telegram report after every run, plus a list of anything only you can do | `run_summary.py` |

The judgement steps (what to write, how to answer) are [Claude Code](https://claude.com/claude-code)
agents following written playbooks. Everything that touches money, sending or a
client's domain is plain, tested Python, so the rules are enforced in code, not
left to a prompt.

---

## What you need

| | | Approx. cost |
|---|---|---|
| A domain for your agency | your website, sending addresses, preview links | $10–20 / year |
| 1–3 mailboxes on it | Namecheap Private Email or Google Workspace | $1–8 / mailbox / month |
| A small Linux server | runs the schedule (1 CPU / 1 GB is enough) | $5–6 / month |
| A Claude subscription with Claude Code | writes, answers, builds | your plan |
| Vercel Pro | hosts previews and client sites | $20 / month |
| Stripe | payment links | per payment |
| A postal address (a P.O. Box works) | required in every commercial email | — |

---

## Set it up

**[SETUP.md](SETUP.md)** takes you from an empty server to a running agency in seven
steps, each with a check before you move on: what to buy, DNS, the config file,
secrets, tests, the schedule, and switching it on.

It's written for AI. Open this repo in Claude Code and say:

> Read SETUP.md and set this up for me. Stop and ask me only for things I have to do myself.

[`CLAUDE.md`](CLAUDE.md) tells the agent how to behave in this repo: what it decides on
its own, what it always asks you, and how to write to your prospects and clients.

Try it without a server:

```bash
pip install -r agents/requirements.txt

python3 agents/build_demo.py --example > my-first-demo.json          # a site spec to fill in
python3 agents/send_email.py --to someone@example.com \
        --subject "Hi" --body "Test"                                  # dry run: prints the email, sends nothing

for t in agents/tests/test_*.py; do python3 "$t"; done               # 1,800+ checks, no network,
for t in agents/tests/test_*.sh; do bash "$t"; done                  # no email, no payments
```

---

## Safety built in

These are enforced in code. The agent can't talk its way past them.

- **Slow, earned sending.** Each mailbox starts at a few emails a day and earns more
  only while bounces, opt-outs and complaints stay low. Warning signs cut it back
  automatically. More volume comes from more mailboxes, never a bigger cap.
- **Legal by default.** Every email carries your postal address and a working
  unsubscribe. An opt-out is permanent. Sending stops outside your send window.
- **One switch.** `outreach.cold_outreach: false` stops all cold email and
  prospecting instantly; replies, delivery and payments keep working.
- **Dry run first.** Nothing sends without `--send`, and every send is logged.
- **Real work only.** Previews use the business's own photos, never stock; no
  invented reviews, awards or facts.
- **Your prices only.** Quotes come from your config; a quoted price never changes.
- **Client-owned assets.** Domains, email and listings are always set up in the
  client's own name.
- **No phone calls.** The machine never dials or texts anyone.

---

## Where everything is

```
README.md                 this page
SETUP.md                  step-by-step setup, with a check after every step
CLAUDE.md                 how an AI agent should act and write in this repo
site/youragency.com/      your agency's own website (deploys itself on change)
03 - CLIENTS/             one folder per prospect / client, created as it works
agents/                   the machine; agents/README.md is the technical guide
  config.yaml             every setting: mailboxes, limits, schedule, prices
  PROSPECT_MISSION.md     night run: find businesses, build previews, queue emails
  MISSION.md              morning run: send the queue and the follow-ups
  REPLY_MISSION.md        answer replies, quote, take payment, launch
  CLOSING_PLAYBOOK.md     pricing, objections, the proposal, delivery, care
  LIVE_OPS.md             running the server, and fixing it
  *.py                    the tools
  lib/                    shared code: config, state, DNS, safe fetching, mailboxes, 3D logo
  deploy/                 server scripts: schedule, mission runner, health check, deploys
  tests/                  21 test suites
.claude/agents/           Claude Code subagents: web-design-agency, live-ops-engineer
```

---

## FAQ

**Is cold email legal?**
In the US, commercial email is allowed under CAN-SPAM when it's honest, carries a
real postal address and honors opt-outs, all of which this enforces. Other countries
have stricter rules (for example, the EU and Canada). Check the law where you and
your prospects are.

**How many emails a day?**
A new mailbox starts at about 5 a day and can reach about 20 after several clean
weeks. Three mailboxes means up to about 60 a day across your domain.

**Do I need to know how to code?**
No, if you let Claude Code do the setup from `SETUP.md`. You'll need to buy the
accounts, add a few DNS records, and paste in passwords and keys.

**What does it cost to run?**
Roughly $30–60 a month plus your Claude plan, mostly Vercel Pro and mailboxes.

**Can I stop it?**
Set `outreach.cold_outreach: false` and push. Nothing cold goes out; everything
else keeps working.

**Should my working copy be public?**
No. Once it runs, `03 - CLIENTS/` fills with your prospects' details and replies.
Keep the copy you run from in a **private** repository.

---

## License

Source-available. See [LICENSE](LICENSE) for what you may and may not do.
