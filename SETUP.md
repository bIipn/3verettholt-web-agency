# Setup

From an empty server to a machine that builds previews, sends within safe limits,
answers replies and launches client sites. Each step ends with a check; don't go
on until it passes. Plan on an afternoon, plus two to eight weeks of slow sending
while a new domain earns its reputation (the machine handles the pace itself).

> **For an AI doing this setup for someone:** follow the steps in order, run every
> check, and stop to ask the owner only for the things marked **(owner)**: they
> involve paying, signing in or choosing. Never put a secret in a file that is
> committed. Secrets go only in `agents/deploy/clawbot.env`.

---

## 0. What you need

| Thing | Why | Cost (approx.) |
|---|---|---|
| A domain for the agency **(owner)** | Your website, your sending addresses, preview links | $10–20 / year |
| 1–3 mailboxes on that domain **(owner)** | Sending and receiving; Namecheap Private Email or Google Workspace | $1–8 / mailbox / month |
| A Linux server (Ubuntu 22.04+) **(owner)** | Runs the schedule; 1 CPU / 1 GB is enough | $5–6 / month |
| Claude Code on a Claude subscription **(owner)** | Writes emails, answers replies, builds demos | your plan |
| Vercel Pro **(owner)** | Hosts previews and client sites; client sites are commercial, so Hobby isn't allowed | $20 / month |
| Stripe account **(owner)** | Payment links | per transaction |
| A real postal address **(owner)** | Required in every commercial email (CAN-SPAM); a P.O. Box works | — |
| Telegram bot (optional) | The run report and alerts on your phone | free |

---

## 1. Get the code on the server

```bash
git clone <your copy of this repo> ~/agency && cd ~/agency
sudo apt-get install -y python3 python3-pip git util-linux   # util-linux gives flock
pip3 install -r agents/requirements.txt
npm install -g vercel @anthropic-ai/claude-code
```

**Check:** `python3 -c "import yaml, requests; print('ok')"` prints `ok`, and
`claude --version` and `vercel --version` both answer.

---

## 2. Point the domain

At your registrar's DNS settings:

| Record | Value | For |
|---|---|---|
| SPF (TXT on `@`) | your mail host's include, e.g. `v=spf1 include:spf.privateemail.com ~all` | Proves your mail host may send for you |
| DKIM (TXT) | the key your mail host gives you | Signs every email |
| DMARC (TXT on `_dmarc`) | `v=DMARC1; p=none; rua=mailto:you@yourdomain.com` | Reports on who sends as you |
| `A @` / `CNAME www` | Vercel's values (`76.76.21.21`, `cname.vercel-dns.com`) | Your website |
| `CNAME *.preview` | `cname.vercel-dns.com` | Preview links like `joes-bbq.preview.yourdomain.com` |

**Check:** `python3 agents/mail_auth.py` shows SPF, DKIM and DMARC as passing for
every sending host.

---

## 3. Tell the machine who you are

Edit `agents/config.yaml`. The parts to change:

```yaml
outreach:
  sender: "hey@yourdomain.com"
  from_name: "Your Name"
  physical_address: "123 Main St, Your Town, ST 12345"   # required: no address, no email
  phone: "555-123-4567"                                    # shown in the signature; "" leaves it out
  send_window_utc: {weekdays: [0, 1, 2, 3], start_hour: 14, end_hour: 19}   # when sends may go
  cold_outreach: false        # leave false until step 7 passes
  mailboxes:
    - id: hey
      address: hey@yourdomain.com
      from_name: "Your Name"
      password_env: SMTP_PASSWORD           # the variable in clawbot.env holding its password
      anchor_date: "2026-01-15"             # the day this mailbox starts sending
      smtp_host: mail.privateemail.com
      smtp_port: 465
      imap_host: mail.privateemail.com
      imap_port: 993

closing:
  quote: {one_page: 800, care: 99}          # what new quotes say
  price_tiers: { ... }                      # the only prices the machine may ever use

agency_site:
  domain: "yourdomain.com"
  url: "https://yourdomain.com"

demo_deploy:
  custom_domain: "preview.yourdomain.com"

client_sites:
  vercel_team_id: "team_..."                # from vercel.com → your team → Settings

pickup_file: "03 - CLIENTS/NEEDS-OWNER.md"   # the list of things only you can do, rewritten every run
```

Your agency's own website lives in `site/youragency.com/` (a single `index.html`): rename the folder to your
domain and make the page yours. It deploys itself whenever it changes.

**Adding more mailboxes.** One mailbox tops out around 20 cold emails a day. To
send more, add mailboxes rather than raising the cap:

```bash
python3 agents/add_mailboxes.py --add sales@yourdomain.com --password '…' --provider namecheap --name "Your Name"
```

Each mailbox ramps on its own history and answers the threads it started. Put
`cold: false` on one to keep it for replies only.

**Check:** `python3 agents/ramp.py` lists every mailbox with a cap of a few emails
a day (a new mailbox starts low and earns more).

---

## 4. Add the secrets

```bash
cp agents/deploy/clawbot.env.example agents/deploy/clawbot.env
nano agents/deploy/clawbot.env
```

Fill in, at minimum:

| Variable | Where it comes from |
|---|---|
| `SMTP_PASSWORD` (and one per extra mailbox) | Your mail host; for Google, turn on 2-Step Verification and make an App Password |
| `VERCEL_TOKEN` | vercel.com → Account Settings → Tokens |
| `STRIPE_SECRET_KEY` | Stripe → Developers → API keys (`sk_test_…` to try, `sk_live_…` for real money) |
| `GITHUB_TOKEN` | A fine-grained token with Contents read/write on your copy of this repo |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Optional: @BotFather, then your chat id |

Then sign Claude Code in for the scheduled runs (a long-lived token, so they don't
stop when a login expires):

```bash
claude setup-token
bash agents/deploy/save_claude_token.sh
```

Never set `ANTHROPIC_API_KEY` here: it silently switches every run to
pay-per-use billing.

**Check:** `bash agents/deploy/health_check.sh` shows every secret as set and no
`FAIL` rows.

---

## 5. Prove the tools work

```bash
for t in agents/tests/test_*.py; do python3 "$t"; done
for t in agents/tests/test_*.sh; do bash "$t"; done

# the demo builder: a complete spec to copy (every [[…]] must be filled in before it builds)
python3 agents/build_demo.py --example > my-first-demo.json
# validate a spec without writing anything
python3 agents/build_demo.py --check "03 - CLIENTS/<slug>/demo.json"

# a dry run: shows the email, footer and mailbox, sends nothing
python3 agents/send_email.py --to contact1@example.com --subject "Hello" --body "Test"
```

**Check:** every suite ends with no `FAIL` lines; `--check` prints the palette and
the plan; the dry run prints the footer with your name, phone, address and an
unsubscribe line.

---

## 6. Install the schedule

```bash
bash agents/deploy/install_live.sh
```

It checks everything again, runs a live Claude Code smoke test, and writes the
crontab from `config.yaml`:

| When | What | Claude usage |
|---|---|---|
| Nightly (`outreach.prospecting.run_hours_utc`) | Find businesses, build and check previews, queue emails | Yes |
| Weekday mornings (`outreach.ramp.run_hours_utc`) | Send the queue and follow-ups within today's budget | Yes |
| Every 30 minutes | Check inboxes; start the reply mission only if someone wrote | Only when needed |
| Weekdays, 17:30 UTC | Health check; pings you only if something is wrong | No |

While `cold_outreach` is `false`, the nightly and morning runs are left out.

**Check:** `crontab -l` shows the `CLAWBOT-AGENCY` block.

---

## 7. Turn it on

When steps 1–6 pass, set `outreach.cold_outreach: true` in `agents/config.yaml`,
commit and push. The server picks it up on its next run. From then on:

- New previews and emails go out every weekday morning, a few at first, more
  each week while bounces, opt-outs and complaints stay low.
- Replies are answered the same day; a yes becomes a payment link and a launch.
- You get a Telegram report after every run, and `03 - CLIENTS/NEEDS-OWNER.md`
  lists anything only you can do (a call to make, an account to accept).

To stop at any time, set it back to `false` and push. Replies, delivery and
payments keep working.

---

## Troubleshooting

`agents/LIVE_OPS.md` covers the real failures this machine has hit: expired
logins, DNS outages, a blocked mailbox, a crashed run, a Vercel API outage. Each
one has the symptom, the cause and the fix.
