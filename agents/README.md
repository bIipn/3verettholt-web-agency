# agents/ — the agency machine

Everything that finds, builds, sells, launches and reports for the agency.
The judgement steps (writing an email, answering a reply) are Claude Code runs
that follow a mission file. Everything that touches money, sending or a client's
domain is plain Python with tests, so the rules live in code, not in a prompt.

> Cold outreach is **off** (`outreach.cold_outreach: false`, December 2026).
> The day and night missions don't run; replies, delivery and payments do.

---

## Architecture

```mermaid
flowchart TB
    subgraph VPS["VPS (cron)"]
        cron[sync_cron.sh<br/>schedule from config.yaml]
        runner[run_mission.sh<br/>pull · re-sync · run Claude Code]
        gate[run_reply_check.sh<br/>IMAP every 30 min, no Claude unless someone wrote]
    end
    subgraph Missions["Missions (Claude Code)"]
        night[PROSPECT_MISSION.md<br/>find + build demos]
        day[MISSION.md<br/>send + follow up]
        reply[REPLY_MISSION.md<br/>answer · quote · deliver]
    end
    subgraph Tools["Python tools (tested)"]
        build[build_demo · fetch_images · check_demo]
        send[send_queue · send_email · ramp]
        money[prepare_payment · check_payments · deals]
        launch[launch_site]
        report[run_summary · notify]
    end
    cron --> runner
    runner --> night & day
    gate --> reply
    night --> build --> send
    day --> send
    reply --> money --> launch
    day & reply --> report
```

**State** lives in `agents/state/` (gitignored: send ledger, replies, payments,
launches, locks). **Client work** lives in `03 - CLIENTS/<slug>/`. **Settings** live
in one file, `config.yaml`, read through `lib/config.py`.

---

## Missions and playbooks

| File | Runs | Job |
|---|---|---|
| `PROSPECT_MISSION.md` | nightly (paused) | Find businesses, build and check their demo, draft the email, queue it |
| `MISSION.md` | weekday mornings (paused) | Send the queue, send follow-ups, report |
| `REPLY_MISSION.md` | when a reply, payment or launch event is waiting | Answer, quote, take payment, launch, ask for a review |
| `CLOSING_PLAYBOOK.md` | read by the missions | Pricing, objections, the proposal, delivery steps, care |
| `LIVE_OPS.md` | read by people | Running the VPS, and what to do when something breaks |

---

## Tools

### Find
| File | What it does |
|---|---|
| `sweep.py` | Grades hundreds of sites from a directory listing and pulls contact emails |
| `grade_site.py` | Scores one website and names what a customer would see broken |
| `verify_mailbox.py` | Checks an address exists (SMTP `RCPT TO`, nothing sent) |
| `tools/` | One-off harvesters for specific business directories |

### Build
| File | What it does |
|---|---|
| `build_demo.py` | JSON spec → finished one-page site (`--example` prints a starter spec) |
| `fetch_images.py` | Downloads the business's own photos and logo, recording where each came from |
| `check_demo.py` | Loads the live demo like a phone user and refuses a broken one |
| `logo3d/`, `lib/mark3d.py` | The 3D logo hero: shapes built at build time, extruded in the browser with three.js |

### Send
| File | What it does |
|---|---|
| `send_queue.py` | The night-to-day queue; caps no-website prospects and checks the opening line |
| `send_email.py` | The SMTP sender and every rail: caps, opt-outs, bounces, footer, the cold switch |
| `ramp.py` | Raises each mailbox's daily budget only while deliverability holds |
| `audit_email.py` | Writes an audit-style cold email |
| `mail_auth.py`, `dmarc_reports.py` | SPF / DKIM / DMARC checks and report reading |
| `seed_probe.py`, `warmup.py`, `add_mailboxes.py` | Inbox-placement probe, mailbox warm-up, adding mailboxes |
| `experiment.py` | Read-outs for running split tests |

### Sell and deliver
| File | What it does |
|---|---|
| `check_replies.py` | Reads replies, opt-outs and bounces from every inbox |
| `deals.py` | Who is a client or an open deal right now, and who to call |
| `prepare_payment.py` | Stripe payment links, priced only from `closing.price_tiers` |
| `check_payments.py` | Payments in, the one reminder, the unpaid notice and release |
| `launch_site.py` | Deploy to Vercel, attach the client's domain, email their DNS records, confirm it's live |

### Report
| File | What it does |
|---|---|
| `run_summary.py` | The Telegram run report, same six sections every time |
| `notify.py` | Telegram / Slack alerts; silent if nothing is configured |

### Shared library (`lib/`)
| File | What it does |
|---|---|
| `config.py` | Loads `config.yaml` (tests point it at a copy with `CLAWBOT_CONFIG`) |
| `state.py` | The durable state directory and JSONL helpers |
| `mailboxes.py` | Every sending identity and which one owns a thread |
| `safefetch.py` | Safe HTTP for untrusted URLs (no private IPs, size and redirect limits) |
| `dns.py` | Public DNS-over-HTTPS lookups |
| `photo_sources.py` | Rules for where a demo photo may come from |
| `mark3d.py` | The 3D logo's geometry |
| `experiment.py` | Split-test arms |

---

## Deploy (`deploy/`)

| Script | What it does |
|---|---|
| `install_live.sh` | One-command setup on the VPS |
| `sync_cron.sh` | Writes the crontab from `config.yaml` (re-run after every pull) |
| `run_mission.sh` | Pulls, re-syncs cron, deploys the site if it changed, runs one mission |
| `run_reply_check.sh` | The cheap 30-minute gate that starts the reply mission only when needed |
| `health_check.sh` | Status in counts and ages, never addresses or secrets |
| `deploy_demo.sh`, `alias_demo.sh` | Put a demo on `<slug>.preview.youragency.com` |
| `deploy_site.sh`, `site_autodeploy.sh` | Deploy `site/youragency.com` |
| `vercel_reach.sh`, `vercel_pin.cjs` | Work around a Vercel API outage from the VPS |
| `save_claude_token.sh` | Store a long-lived Claude token for the cron runs |
| `clawbot.env.example` | Template for the secrets file (the real one is never committed) |

---

## Configuration

All in `config.yaml`. The ones that matter most:

| Key | Meaning |
|---|---|
| `outreach.cold_outreach` | `false` = no cold email, no follow-ups, no prospecting runs |
| `outreach.mailboxes`, `outreach.ramp` | Who sends and how many per day |
| `outreach.physical_address`, `outreach.phone` | The legal email footer |
| `closing.quote`, `closing.price_tiers` | Every price the machine may quote |
| `closing.pay_when_live`, `closing.max_unpaid_live` | Pay-on-launch, and how many unpaid sites may be up |
| `agency_site.google_review_url` | The review link in the 14-day follow-up |

---

## Tests

21 suites, about 1,800 checks. Run them all before pushing:

```bash
pip install -r agents/requirements.txt
for t in agents/tests/test_*.py; do python3 "$t"; done
for t in agents/tests/test_*.sh; do bash "$t"; done
```

Every suite prints one `PASS` / `FAIL` line per check and runs against temporary
state; none of them sends email, charges a card or touches the network.
See [`tests/README.md`](tests/README.md) for what each covers.

---

## Reference docs (`docs/`)

`DESIGN_BRIEF.md` — the design standard every demo is built to.
`REVIEWER_BRIEF.md` — context for anyone reviewing this code.
