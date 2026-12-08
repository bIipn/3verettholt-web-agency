# 🔧 LIVE OPS — the engineer's runbook for keeping the agency alive

This is the doctrine for the **live-ops engineer** role (`.claude/agents/
live-ops-engineer.md`). Its one job: get the agency live, prove it with raw
command output, and keep it live. It never sells, never edits missions or
rails, and never prints a secret.

**Prime rule — raw output or it didn't happen.** Every claim of "installed /
running / fixed" must be accompanied by the pasted command output that shows
it. `health_check.sh` output is the only accepted answer to "is it live?".

## The system graph

```mermaid
flowchart TD
    CRON["cron (VPS)"] -->|"Mon–Thu 14:00 / 16:00 / 18:00 UTC<br/>(config run_hours_utc + send_window_utc.weekdays)"| RM["deploy/run_mission.sh MISSION.md"]
    CRON -->|"every 30 min"| RG["deploy/run_reply_check.sh"]
    CRON -->|"weekdays 17:30 UTC"| HC["deploy/health_check.sh --notify"]

    RG -->|"python IMAP scan"| CR["check_replies.py<br/>logs replies + opt-outs"]
    CR -->|"pending == 0"| SLEEP["exit — zero Claude usage"]
    CR -->|"pending > 0"| RM2["run_mission.sh REPLY_MISSION.md"]

    RM & RM2 -->|"flock: ONE agency.lock<br/>unset ANTHROPIC_API_KEY<br/>+ mission-scoped --settings<br/>RUN CLOCK in the prompt + timeout backstop"| CL["raw `claude -p` (Max login)<br/>NOT the OpenClaw gateway"]
    RM -.->|"day run start: GET HEARTBEAT_URL (optional)"| HB["healthchecks.io — alerts from OFF the box<br/>when no day run started by 16:00 UTC on a sending day"]

    CL --> T1["WebSearch / WebFetch<br/>prospecting + research"]
    CL --> T2["grade_site.py · fetch_images.py<br/>build demo → vercel --prod"]
    CL --> T3["send_email.py<br/>cold rails / --reply threads"]
    CL --> T4["prepare_payment.py<br/>closing: gate in config.yaml"]

    T3 --> ST["agents/state/*.jsonl<br/>(gitignored PII)"]
    CL --> PICK["03 - CLIENTS/NEEDS-OWNER.md<br/>+ pipeline.md + notify.py → Telegram"]

    HC -.->|"⚠️ only when unhealthy"| PICK
```

Why this shape: the OpenClaw **gateway gates tools** for headless sessions
(WebSearch/WebFetch/writes) — so the agency deliberately runs as raw detached
`claude -p` processes on cron. Terminal commands run from ANY session (even a
gated chat session) spawn independent processes, which is why the go-live
below works from the clawbot chat.

## GO-LIVE procedure (run each block, paste raw output)

```bash
# 1 — pull the agency code
cd ~/agency
git status --porcelain | head -20
git add -A && git commit -m "vps local state before agency go-live" || true
git fetch origin claude/clawbot-final-setup-kqsm3c
git checkout claude/clawbot-final-setup-kqsm3c
git pull --ff-only origin claude/clawbot-final-setup-kqsm3c
git log --oneline -3
# auth error on fetch? -> set -a; source agents/deploy/clawbot.env; set +a  (retry; never echo tokens)

# 2 — install, detached (installer refuses unless auth + headless tools PROVE out)
mkdir -p agents/state/mission_runs
nohup agents/deploy/install_live.sh --now > agents/state/mission_runs/install.log 2>&1 &

# 3 — poll every ~3 min until "LIVE." or a ❌
tail -40 agents/state/mission_runs/install.log

# 4 — proof
crontab -l | tail -10
agents/deploy/health_check.sh
```

**Success is exactly:** `✅ subscription auth` + `✅ headless run can search
the web AND write files` + the `CLAWBOT-AGENCY` cron block + `LIVE.` + a
health check ending `HEALTHY` (a `mission RUNNING` row right after `--now` is
healthy). Anything less: not live — paste the log, apply the matrix below.

## Ongoing cadence

- **Daily / on request:** run `agents/deploy/health_check.sh`, paste it.
  (Cron also runs it weekdays 17:30 UTC with `--notify` — Your Name only gets
  pinged when something fails.)
- **When the owner asks "is it live / how's the agency":** health check output
  + last 15 lines of the newest `agents/state/mission_runs/daily-*.log`.
  Never summarize from memory.
- **What the machine did today** lives in `03 - CLIENTS/NEEDS-OWNER.md` and
  `pipeline.md` — read them out, don't paraphrase state that isn't there.
- **The `ramp` row** is today's self-set cold budget (`agents/ramp.py`): domain
  day, cap, used, and whether a deliverability gate lowered it. `WARN … GATE`
  is the machine protecting the domain on its own — no action. Only if
  `cooldown` trips more than twice in a week: read the `sent:false` error
  strings in `agents/state/outreach_sent.jsonl` and tell the owner.
  `cooldown=ACTIVE` with "PROVIDER HOLD" means the mailbox host sent an
  abuse/limit notice: cold sending is at cap 0 until the owner reads the notice
  (`agents/state/provider_notices.jsonl`, counts only in chat) and runs
  `python3 agents/ramp.py --clear-cooldown` himself.
- **The `night` and `queue` rows** are the night shift (`PROSPECT_MISSION.md`,
  cron 23:30 / 02:30 / 05:30 / 08:30 / 11:30 UTC daily — config
  outreach.prospecting.run_hours_utc; the owner 2026-10-30:
  prospect while the send window is closed) and what it has ready: `queue OK
  <N> demos built, checked and ready` at `outreach.prospecting.queue_target`
  (30 as of 2026-11-08) is the goal; `WARN … behind` means the morning runs
  will build their own and the day may end under its cap — read the newest
  `prospect-*.log` for what ran dry. `night FAIL … not in cron` →
  `deploy/sync_cron.sh`. The night never sends: cold sends are refused
  outside the window and the mission answers no one.
- **The run clock and the hard stop** (`run_mission.sh`, 2026-11-08). Every
  mission prompt opens with `RUN CLOCK: this run started at HH:MM UTC and is
  killed at HH:MM UTC`, counted from the cron fire and ending ten minutes
  before the NEXT fire of either schedule, both read from config.yaml (the
  14:00 and 16:00 runs → ~110 minutes; the 18:00 run → the window's close,
  19:50, so the day mission never works past `send_window_utc.end_hour` and
  the reply gate gets the lock back; the 11:30 night run → 140; a weekend
  night run → the 165-minute cap). `deploy/sync_cron.sh` writes the
  crontab's CLAWBOT-AGENCY block from the same lists; install_live.sh calls
  it at go-live and run_mission.sh calls it after every pull, so a schedule
  change is: edit config, push — the next mission run re-syncs the crontab,
  and the clock, the budget split and the health check's drift row follow.
  `sync_cron.sh --check` says whether the box is in step. The
  model checks `date -u` between prospects and stops starting work 15 minutes
  before. `timeout --foreground` is the backstop: SIGTERM to claude alone
  (a send mid-SMTP finishes and writes its ledger row), KILL five minutes
  later, rc 124 → the log says `hard stop`, Telegram gets `⏱ hard stop`,
  and the auto-commit keeps what was built. A run that waits two hours on
  the lock and gives up now says so too (`⏭ skipped`) instead of one log line.
- **The off-box watchdog (optional, the owner sets it up once).** The health
  check runs on the same cron as the missions, so a dead cron daemon, a
  stopped VPS or a wiped crontab silence both. `HEARTBEAT_URL` in
  `clawbot.env` makes every day run GET that URL the moment it starts:
  create a free check at healthchecks.io with the cron schedule `0 14 * * 1-4`
  and its time zone set to UTC (the FIRST day run on the sending days — keep it equal to
  `outreach.ramp.run_hours_utc[0]` on `send_window_utc.weekdays`; a check on
  the old `0 15 * * 1-5` would alarm every Friday, when nothing runs), a
  2-hour grace and the Telegram integration, paste its ping URL, and a sending
  weekday with no run by 16:00 UTC alerts from outside the box. A check made
  under an earlier schedule is edited at healthchecks.io, not on the box.
  Nothing but a GET leaves; a failed ping is a log line, never a failed run.
- **The 2026-11-08 changes the owner asked for (the Reddit research):**
  the week is Monday to Thursday, runs at 14/16/18 UTC (mornings in every US
  zone; Friday replied at 1.0%, the old 21:00 run at 0.7%); owner@ and
  mailbox3@ rest from cold sends AND nudges (`mailboxes[].cold: false` — 1 reply
  in 219 sends against hey@'s 6 in 209; a nudge goes from the thread's own
  mailbox, so the ~200 threads they opened get none and age out at
  `max_age_days` — `ramp.py` counts them as `owned by a RESTED mailbox`),
  so the day's cap is what the active mailboxes carry: hey@'s 20 from
  config.yaml, plus webdesign@/sales@ if the VPS-only `agents/mailboxes.yaml`
  still lists them without `cold: false` (read the MAILBOX rows on the box);
  `follow_up.max_followups: 2` with `share_of_cap: 0.7` (the second nudge
  needs ≥ 2/3 of the slots, or it never leaves — the config comment has the
  arithmetic) — `python3 agents/experiment.py --nudges`
  reads replies, positives and opt-outs by step; the link test
  (`outreach.experiments.link_in_first`) splits addresses into a LINK arm
  (§0b) and an OFFER arm (§0c, "want the link?") — `send_queue.py --arm
  <addr>` says which, the sender enforces it, `experiment.py --link-test`
  reads it out, judged at ~500 sends an arm on positives and paid; every
  reply carries an `intent` (positive / neutral / negative — the reply
  mission sets it with `check_replies.py --intent`) and the report shows
  positives per 100 prospects emailed. Clearing the rested mailboxes needs a seed inbox
  that is not the owner's (the probe is off by his 2026-10-04 call).
- **The `vault` row** reads the newest run logs for `git pull failed` /
  `git push failed` (run_mission.sh also tells Telegram once a day, `⚠️ vault
  out of sync`): a conflicting pull is backed out and the run uses the
  checked-out code, a rejected push leaves the commit on the box — both
  repeat every run until a human resolves them (matrix: "Mission git push
  rejected").
- **The `auth` row** says which credential the cron missions sign in with.
  `OK … one-year Max token` is the goal. `INFO … claude /login session` works
  but lapses every few weeks (Aug 24-28, Sep 28 and Oct 29 each lost a day of
  sends); `FAIL` means the newest run died on it. The fix, both times, is
  the owner's (it needs his browser sign-in): `claude setup-token` — approve it
  with the Max account, copy the token it prints — then
  `bash agents/deploy/save_claude_token.sh` and paste it at the hidden prompt.
  The script writes `CLAUDE_CODE_OAUTH_TOKEN` into `clawbot.env` (never
  printed) and proves a headless run signs in with it. It is the same Max
  subscription, never the metered API (`run_mission.sh` still unsets
  `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN`). A `WARN … d left` near the
  year mark means: the same two commands again.
- **The `held` row** counts replies the scanner would not judge (a bare
  "stop"/"remove" inside a longer message). Only the owner decides:
  `python3 agents/check_replies.py --held`, then `--clear-hold <addr>` or
  `--confirm-optout <addr>`. Never answer a held thread.
- **The `run-hours` row** must be OK: the ramp splits the day's budget across
  the hours in config `run_hours_utc`; if cron fires at other hours, re-run
  `install_live.sh` (or fix config) — never edit the crontab by hand.
- **The `mailboxes` row** lists every sending identity in config and FAILs if
  one has no password in `clawbot.env` (that mailbox silently refuses).
- **The `mail-auth` row** is SPF / DKIM / DMARC on public DNS for every sending
  domain. FAIL = mail is junk-foldered on sight until the owner fixes the DNS
  records at Namecheap (`python3 agents/mail_auth.py` prints exactly what).
- **The `placement` row** is where the last seed probe landed per mailbox —
  **INFO since 2026-10-04**: the seed probe is OFF by config
  (`outreach.seed.enabled: false`, the owner's call: no more test mail in his
  own inboxes), old verdicts show for the record and gate nothing. While it
  is on: FAIL = a seed went to SPAM, that mailbox is held at the floor by the
  ramp until the next clean probe; tell the owner, run `mail_auth.py`, don't touch caps.
- **The `ramp` row's `GATE reply_floor=WARN`** means 0 human responses to the
  last 100 aged cold sends: the copy or the targeting, not the plumbing
  (placement at Google is proven by the `dmarc` and `auth-seen` rows). The
  volume keeps climbing; it HOLDs at proven volume only at 0 of 300.
  `GATE rejections=WARN` = one small receiver rejected a note as spam inside
  48h: logged as a hard bounce, nothing cooled; two distinct receivers (or
  one gatekeeper — Google/Microsoft/Yahoo/Apple/Proofpoint/Mimecast/Barracuda)
  trip the cool-down. No action on either; they are the machine reading itself.

## The agency's own site (youragency.com)

`site/youragency.com/` is the page prospects see when they ask "who am I
working with?". `agents/deploy/deploy_site.sh` deploys it to the Vercel project
`your-agency-site`, attaches the apex + www, and prints the Namecheap DNS
records still needed. It says `LIVE=https://youragency.com` when the domain
serves our page. Email DNS (MX, SPF, DKIM, DMARC) is never touched by this.

An edit of the site needs no hand-run deploy: every mission run, after its pull,
calls `agents/deploy/site_autodeploy.sh`, which deploys when the committed
`site/` is not the tree this box last deployed (marker:
`agents/state/site_deployed.tree`) and logs it in that run's mission log. It
deploys what is COMMITTED (never a hand edit left in the checkout), and it calls
the deploy done only when the domain serves every staged file byte for byte: a
deployment Vercel blocks, or a domain that points elsewhere, is a failed try, not
a deploy. A failed try is repeated on the next two runs; after the third,
Telegram says "agency site ⚠️ not deployed" and the box waits for the next site
edit.

    bash agents/deploy/site_autodeploy.sh --status   # one line: in step / the next run deploys it / failed three times
    bash agents/deploy/site_autodeploy.sh --now      # deploy the committed site now (the retry after a give-up; clears it)
    bash agents/deploy/deploy_site.sh                # deploy the CHECKOUT as it is (to try an edit before committing it)

## Client sites on their own domains (agents/launch_site.py)

A paying client's finished site (`03 - CLIENTS/<slug>/index.html`) is deployed
to Vercel project `<slug>-site` and their domain is attached to it. The domain
stays registered in the client's name; they set two records at their
registrar (`A @ 76.76.21.21`, `CNAME www cname.vercel-dns.com`) and Vercel
issues + renews the certificate itself. Nameservers and MX/TXT are never
touched. The reply mission runs the whole thing (REPLY_MISSION.md
"Delivery"): `check_payments.py` notices the paid link → `launch_site.py
--deploy` builds/attaches and writes the client's records email → the reply
gate polls `launch_site.py --check-all` every 30 min → `LIVE=` pings the owner
and the mission sends the you're-live note (+ balance link if 50/50).

    python3 agents/launch_site.py --status              # every launch and its stage
    python3 agents/launch_site.py --check --slug <slug> # LIVE= / NOT_LIVE_YET= reason=…
    python3 agents/check_payments.py --status           # links prepared / paid / awaiting delivery

Prereqs: `VERCEL_TOKEN` + `STRIPE_SECRET_KEY` in clawbot.env, and the Vercel
team on **Pro** (Hobby forbids commercial sites; `--deploy` refuses on Hobby —
`client_sites.require_pro`; `launch_site.py --vercel-plan` prints it). Health
rows: `payments`, `launches`.

Demos and client sites both deploy from a STAGED copy of the public files
(`agents/deploy/deploy_demo.sh <slug>` / `launch_site.py --deploy`). Never run
`vercel deploy` inside a client folder: a deploy serves every file it is
pointed at, and the folder holds the research notes and the thread with the
prospect's address.

The 3D mark at the top of every build (`demo_build.mark3d` in config.yaml) ships its runtime the same way:
`agents/logo3d/logo3d.js` and `three.module.min.js` live once in the repo, and `deploy_demo.sh` /
`launch_site.py --deploy` copy them into the staged site's `3d/` when the page carries a mark. `check_demo.py`
refuses a live page whose `3d/` scripts do not load. A client's vector logo sits in `<folder>/notes/logo.svg`
(never staged); the page holds only the shapes read from it.

When api.vercel.com does not answer from the box (its address 76.76.21.21 timed
out from 2026-11-12 14:15 UTC while Vercel's other edges answered),
`deploy_demo.sh`, `alias_demo.sh`, `deploy_site.sh` and `launch_site.py` (client
launches: its vercel CLI calls and its own Python calls to the API) pin the first
edge in `VERCEL_EDGE_IPS` that answers for it — that process only, through
`agents/deploy/vercel_pin.cjs` — and print `VERCEL_PIN=<ip>`. Their page checks
go straight to that edge for a host whose every address is the one that did not
answer (the apex), try any other host directly with a short connect timeout, and
re-route only a host whose own DNS already points at Vercel, so a parked domain
still reads as not live. Nothing on the box is
changed; once 76.76.21.21 answers again the line stops appearing.
`bash agents/tests/test_vercel_reach.sh` covers it.

## Which model the missions run on

`CLAWBOT_MODEL` in clawbot.env sets the model for every headless mission;
`CLAWBOT_MODEL_REPLY` / `CLAWBOT_MODEL_DAILY` override one. Each run logs
`[reply] model: …` at its start. Opus spends the Max plan's usage window much
faster than Sonnet: if `daily-*.log` shows `usage-limited` lines after a
change, move the daily runs back to Sonnet and keep Opus on `reply`, where a
paying client is on the other end.

## Warming a new mailbox (agents/warmup.py)

**OFF since 2026-10-04** with the seed probe (`outreach.warmup.enabled: false`,
and off whatever that flag says while `outreach.seed.enabled` is false): it
mailed the same inboxes the owner reads — six mailboxes × four notes a day was
the flood he asked to stop — and its notes counted against the hourly rail,
refusing real sends. A young mailbox now starts at the schedule's bottom tier
like any other. `warmup.py --status` says "warm-up off"; the health row
`warmup` reads OK. Everything below is how it works when both flags are true.

A brand-new address lands in Gmail's spam with perfect SPF/DKIM/DMARC — it has
no history. The reply gate runs `warmup.py --tick` every 30 min: a mailbox
that is younger than `outreach.warmup.days`, or whose latest probe landed in
spam, sends one short note to a seed inbox the owner owns (a couple a day,
weekdays, `hours_utc`), the note is recorded as a placement probe, and once
resolved the seed inbox is tended — a spam landing is moved to the inbox
(Gmail's "not spam"), the note is marked read, every second one is answered
from the seed inbox. The ramp keeps that mailbox's cold sends at **0** until
`inbox_streak` probes in a row land in the inbox, then starts it at the bottom
tier. hey@ is untouched by any of this while its probes land in the inbox.

    python3 agents/warmup.py --status            # per mailbox: WARMING/ready, notes, last verdict, streak
    python3 agents/seed_probe.py --status        # every probe verdict

**Leave the probes and warm-up notes alone in the seed inbox.** The machine
reads where a note landed about a minute after sending it — Gmail files at
delivery, so that read is Gmail's verdict — and then pulls a spam landing into
the inbox itself. Tapping "Not spam" by hand before that read makes the log
say inbox for a note Gmail filed as spam, and the ramp opens cold sends on a
mailbox that has not earned them (it happened 2026-09-14). If it happens
anyway, record what was actually seen:

    python3 agents/seed_probe.py --observed sales spam --note "found in Spam, tapped Not spam before the check"

Append-only; the ramp re-holds that mailbox until two probes land clean on
their own.

More seed inboxes = more signal: `SEED_INBOXES` takes several entries joined
by `;` (a second Gmail, an Outlook, a Yahoo). Typical time to the inbox for a
fresh mailbox is one to three weeks; nothing needs a human unless the health
row `warmup` still says WARMING after that — then a paid warm-up network is
the nilk scuw.

## Two mail hosts on one domain (since 2026-09-18)

Six mailboxes are known to the agency: three on **Namecheap Private Email**
(`hey@` — id `hey`, the primary, `mail.privateemail.com` 465/993 — plus
`sales@` and `webdesign@` from `agents/mailboxes.yaml`, a file that exists
only on the VPS: a mailbox there sends cold unless its entry says `cold:
false`, so the day's cold roster is hey@ plus whatever that file still
lists — `python3 agents/ramp.py` on the box is the truth) and three **Google
Workspace** users (`mailbox2@` id `owner`, `mailbox3@` id `mailbox3`,
`mailbox4@` id `designs`, all three rested from cold sends and nudges
since 2026-11-05/08; `smtp.gmail.com` 587 / `imap.gmail.com` 993;
an App Password each with 2-Step Verification on, stored in `clawbot.env` as
`SMTP_PASSWORD_2`, `SMTP_PASSWORD_3`, `SMTP_PASSWORD_4`).
Each ramps on its own history; the Namecheap three keep theirs, the
Workspace three started at day 0. The reply gate scans all six inboxes.

The one rule of two hosts: **a domain has ONE MX, so inbound lands at one
host.** Every sending address must have a home there — a mailbox or an
alias — or replies to it bounce. `python3 agents/mail_auth.py` prints the
inbound host and the sending hosts and says which side needs aliases:

- MX at **Google**: in the Admin console (Users → mailbox2 → User
  information → Alternate email addresses) add `hey`, `sales`, `webdesign`.
  Replies to the Namecheap addresses then land in mailbox2@'s inbox; the
  gate matches them there and the thread's own mailbox answers (thread
  ownership is by who sent, not by which inbox the reply sat in).
- MX at **Namecheap**: in the Namecheap dashboard (Private Email → Manage →
  the hey@ mailbox → Aliases) add `mailbox2`, `mailbox3`, `mailbox4`.
  Replies to the Workspace addresses then land in hey@'s inbox, same
  mechanism the other way round.

The machine checks this itself: `python3 agents/verify_mailbox.py --own` asks
the MX host, address by address (RCPT TO, nothing sent), and caches the
answer for an hour; `run_seed_probe.sh` refreshes it daily and a real send —
cold or a reply — asks again when the cached answer is older than that.
**Run `--own` yourself right after adding an alias**: it is the only way the
verdict changes before the next real send. A resolver failure or a refused
envelope never counts as REJECTED, and one inconclusive probe never overturns
a definite answer either way. An address that comes back REJECTED sends no cold
mail (`send_email.py` refuses it, `ramp.py` never picks it) and its live
threads are answered from a mailbox that can receive, same thread, with the
reason printed. The `inbound` health row shows every address's verdict.

DNS must vouch for BOTH sending hosts, whichever holds the MX: ONE spf record
`v=spf1 include:spf.privateemail.com include:_spf.google.com ~all`; the
Namecheap key at `privateemail._domainkey` AND Google's at `google._domainkey`
(Admin console → Apps → Google Workspace → Gmail → Authenticate email →
Generate new record → add the TXT at Namecheap → Start authentication);
DMARC unchanged (`p=none`, `rua=mailto:hey@…` — the reports land wherever
hey@'s mail does, and `dmarc_reports.py --scan` reads every inbox, so it
does not matter which). `mail_auth.py` derives the sending hosts from the
mailboxes' SMTP hosts and fails until each has its include and its selector;
a key for a host nobody sends through is reported as a leftover. Until the
Google key is live, `seed_probe.py --auth` shows a Workspace note as
`dkim pass d=…gappssmtp.com`: DKIM passes, alignment does not.

To retire a host one day: keep its addresses as aliases of their successors
and list them under `aliases:` (+ old ids under `was:`) in config — threads,
sends and verdicts follow (lib/mailboxes.py).

## Adding mailboxes (the owner buys them; one command wires them)

1. the owner creates mailboxes: more Google Workspace users or Private Email
   mailboxes on the agency domain (or a second domain), or a cold-email
   infrastructure provider — never a personal @gmail.com. He downloads the provider's CSV (email,
   password, hosts) to the box, e.g. `~/mailboxes.csv`, or has one App
   Password to hand.
2. `python3 agents/add_mailboxes.py --csv ~/mailboxes.csv --provider <google|namecheap|zoho|outlook>`
   (the provider preset only fills hosts the CSV lacks). It logs in to every
   mailbox over SMTP and IMAP first (nothing sent), writes each password to
   `clawbot.env` as `SMTP_PASSWORD_<ID>`, appends the address to
   `agents/mailboxes.yaml`, and deletes the CSV. Passwords are never printed.
   One mailbox by hand: `--add addr --password '…' --provider google`.
3. `git add agents/mailboxes.yaml && git commit -m "mailboxes: add" && git push`
   (addresses only — no secrets in that file).
4. `agents/deploy/health_check.sh` → the `mailboxes` row must read OK with the
   new ids. `python3 agents/ramp.py` shows each at day 0, cap 2, climbing on
   its own history. Reply scanning covers them automatically (the seed probe
   is off since 2026-10-04 — the reply_floor row and the dmarc / auth-seen
   health rows are the placement read for a new mailbox); they
   automatically; `python3 agents/mail_auth.py` must show every domain's
   SPF/DKIM/DMARC OK — for the host its MX names — before its first send.
   To retire one: `python3 agents/add_mailboxes.py --remove addr` (its threads
   are refused, never moved; delete its line from clawbot.env yourself). To
   MOVE one to a new host or address instead, keep the old address as an
   alias of the new mailbox and list it under `aliases` (+ the old id under
   `was`) in config — threads follow. A mailbox on a second host needs that
   host's SPF include and DKIM selector on the domain, and its address must
   exist at the MX host as an alias — "Two mail hosts on one domain" above.

## Seed inboxes (placement probe)

**OFF since 2026-10-04** (`outreach.seed.enabled: false`, the owner: "no need
for those tests anymore"). `seed_probe.py --send` prints one line and sends
nothing, the 13:00 cron fire still runs `verify_mailbox --own` and the DMARC
scan (neither mails anyone), no operator is blocked by an old verdict, and the
reply-rate floor is the one placement read. The `SEED_INBOXES` line may stay
in clawbot.env. Flip the flag to true and everything below comes back.

`SEED_INBOXES='addr@gmail.com|imap.gmail.com|<app password>;addr@att.net|imap.mail.att.net|<secure mail key>'`
in `clawbot.env` — **single quotes**: the file is `source`d by bash, and a `$`
inside double quotes would be expanded. Never edit that line by hand from a
phone: `python3 agents/seed_probe.py --set-seed addr@att.net --key '<key>'`
adds or re-keys one entry (host by provider, or `--host`), quotes it, leaves
every other line alone and never prints the key. Gmail needs 2-Step Verification on,
then an App Password. Yahoo: Account Security → Generate app password.
AT&T (att.net / sbcglobal.net — Yahoo-run, a fifth of the prospects use them):
att.com → Profile → Sign-in info → **Secure mail key** — the account password
is refused over IMAP; host `imap.mail.att.net`, spam folder `Bulk Mail`. A seed
per big provider is the point: Gmail landing in the inbox proves nothing about
Yahoo. Where a provider will not issue a key at all — AT&T hides the secure
mail key on email-only accounts, Yahoo greys out "Create app password" on an
account made minutes ago (both hit 2026-09-16) — do not fight it: `python3
agents/ramp.py --providers` reads placement indirectly off real prospects,
bucketed by the operator their MX record names (a small business on Google
Workspace is Google, whatever the address says), with sent / replied /
hard-bounced each — also a health-check row. `--resolve` fills the MX cache
for domains not looked up yet (the daily mission does this). It claims
nothing until a bucket passes 30 sends, and then says only that a silent
bucket is the one that needs a seed inbox. Cron fires the probe weekdays at 13:00 UTC (each mailbox once a week,
spread over the week); the reply gate resolves it within the hour. A seed you
just added: check the login FIRST —
`python3 agents/seed_probe.py --check-seeds` logs in to each one and names
its spam folder without sending anything — then
`python3 agents/seed_probe.py --send --only-seed addr@att.net` probes it from
every mailbox right now, and the warm-up rotates onto it by itself. Checking
the login first matters: a probe sent to an inbox we cannot open just sits
pending until it is given up on, which looks exactly like a slow send. `python3 agents/seed_probe.py --status` shows the history.

## In spam at one provider but not another

(Enforced only while `outreach.seed.enabled` is true — off since 2026-10-04,
when every mailbox read ✗ at Yahoo and ✓ at Google; those Yahoo-run prospects
are written to again, on the reply-rate floor's say-so alone.)

Placement is per operator, not one number: Gmail filed us in the inbox for
weeks while Yahoo filed the same mail in spam (2026-09-16). So the ramp reads
each seed inbox's verdicts separately:

- **Spam at one operator, inbox at another** → `placement PARTIAL`. The daily
  budget is unchanged and `send_email.py` refuses cold sends to recipients at
  the blocked operator (their MX says who runs their mail —
  `agents/ramp.py --providers` lists it). Replies to people who wrote to us are
  never blocked. warmup.py works that operator until `inbox_streak` notes in a
  row land there.
- **Spam at every seeded operator** → that is the domain, not a provider: cold
  sends 0 and follow-ups off, exactly as before.
- The **reply-rate floor** ignores sends to a blocked operator: a cold email
  nobody could read says nothing about the copy, and counting it would argue
  for rewriting an offer that was never seen. Check SPF/DKIM/DMARC
  (`agents/mail_auth.py`) if it persists.

**No seed inbox at that provider yet?** Look yourself and tell the machine —
`--at` takes who RUNS the inbox (google, yahoo, microsoft, apple) or the seed
address itself, never a nickname: a verdict at "seedinbox" made a block no
seed could ever lift (2026-09-17); such rows are refused now and old ones ignored:

    python3 agents/seed_probe.py --observed hey spam --at yahoo --note "Bulk Mail"
    python3 agents/seed_probe.py --observed hey inbox --at yahoo   # once it lands

That records a verdict for one operator with no probe and no login, which is
the only way to log an inbox the machine cannot read. **Record first, then
move it to the inbox** — that is the order the machine uses too (the verdict
is read ~75s after sending, the rescue comes after). Rescuing before you
record turns a spam landing into a false inbox verdict; rescuing after is
pure gain, and it is per DOMAIN: pulling sales@ and webdesign@ notes out of
Yahoo's Bulk Mail is what got hey@ delivered to the inbox there the same day
(2026-09-16). One mailbox's rescue helps all three. Say WHICH operator:
`--observed <mailbox> spam` with no `--at` is refused once a mailbox has
verdicts at more than one, because pinning a Yahoo observation onto a Gmail
probe blocks the wrong prospects (it happened, 2026-09-16).

To get a mailbox warmed at an operator you cannot log in to, put the address
in `SEED_INBOXES` anyway — sending needs no password, only the verdict read
does — and warmup.py will send it notes daily. Read them yourself and record
each with `--observed … --at`; two clean in a row lifts the block. **Record
something there at least weekly**: an operator with notes pending past
`give_up_after_hours` (or repeated MISSING) and no verdict from anyone —
machine or human — in 7 days is *unreadable*: it stops counting toward
warming (so an established mailbox can settle instead of warming forever),
no note is routed there, and `warmup.py --status` / the health `warmup` row
say so with the remedy. A seed the server refused twice (rc 4) is skipped
for a day, then tried again. When a mailbox is BLOCKED somewhere (latest
verdict spam) its next note goes there first, before any never-probed
operator. The verdict read itself is cheap: headers of the newest messages,
then the first few KB of text of the ones from our own domain — never a
stranger's body — and a connection that dies mid-read leaves the note pending
for the next fire rather than guessing.

`python3 agents/ramp.py --json` carries `blocked_providers` per mailbox. A
provider with no seed inbox cannot be judged at all, so those prospects are
allowed through — never guessed at.

## What the receivers actually said (Authentication-Results + DMARC reports)

DNS says what we PUBLISH (`agents/mail_auth.py`: SPF, DKIM key, DMARC). Two
other reads say what Gmail, Yahoo and Microsoft actually DECIDED on our mail,
and they are the ones an outside "deliverability audit" asks you to do by hand:

- **Per probe** — every `--check` verdict now keeps the receiver's own
  `Authentication-Results` header on the placement row (`auth`): SPF, DKIM and
  **which domain the DKIM signature was for**, DMARC. `python3
  agents/seed_probe.py --auth` reads it right now off the newest notes from
  each mailbox at each seed, inbox and spam folder both. The health row
  `auth-seen` shows the latest per mailbox per operator. The one thing to look
  for: `dkim pass d=youragency.com`. A signature for `privateemail.com`
  (the host's own key) passes DKIM and still fails DMARC alignment — DMARC
  then rides on SPF alone and breaks on any forward. Fix at the mail host:
  Private Email → Domain settings → the domain's own DKIM record.
- **Per real send** — the DMARC record's `rua=` address (hey@) receives a
  daily XML report from each big receiver: every message they saw from the
  domain, by source IP, with aligned SPF / DKIM verdicts. `agents/deploy/
  run_seed_probe.sh` runs `python3 agents/dmarc_reports.py --scan` each
  weekday: it parses them into `agents/state/dmarc_reports.jsonl` and files
  the messages under a `DMARC` folder (UID MOVE, never expunge; a message
  whose subject merely looks like a report is left alone). `python3
  agents/dmarc_reports.py` is the 30-day view; the health row `dmarc` is the
  14-day verdict: WARN when aligned passes drop under 95%, when no DKIM
  aligns to the domain, or when a source IP that is not ours sends as the
  domain. The reply gate ignores these messages, so nothing else changes.
- **The policy** stays `p=none`. Move to `p=quarantine` only after the
  `dmarc` row has read OK for a few weeks — a wrong move there junk-folders
  every prospect email at once, and nothing here changes DNS.

An outside audit that only reads DNS cannot see any of this; when one says
"mailbox X fails at Gmail", the placement log (per operator, per probe) and
these two reads are the evidence, not the audit. Free receiver dashboards
(Google Postmaster Tools, Yahoo Sender Hub) are human steps: each asks you to
verify the domain with one DNS TXT record at the registrar; Microsoft SNDS needs an IP you own, which a shared host is
not.

## Troubleshooting matrix

| Symptom (from logs/health) | Action |
|---|---|
| `claude auth failed` / no `AUTH-OK` | Run `claude /login` interactively (Termius). Confirm `echo ${ANTHROPIC_API_KEY:+SET}` prints nothing inside the run env — the key silently hijacks the subscription. |
| Smoke test fails (no `SMOKE-OK` / no file) | Paste the install.log tail. Check `agents/deploy/claude-settings.agency.json` exists on the branch. Do NOT install cron by hand around a failed smoke — a blind agency is worse than none. |
| `cron FAIL` in health check | Re-run `agents/deploy/install_live.sh` (idempotent, marker-fenced). Paste `crontab -l`. |
| `run-hours FAIL` (cron fires at hours config does not say) | `agents/deploy/sync_cron.sh` rewrites the block from config (the next mission run does it by itself after its pull); `--check` only compares. Never edit the fenced block by hand — the next sync overwrites it. |
| `daily … rc!=0` + `usage-limited` in log | Normal on Max-plan window exhaustion. No action — next cron fire resumes. |
| `daily … rc!=0` otherwise | Paste the last 40 log lines. If it's a tool/permission denial, the settings file or CLI version changed — escalate to the owner, don't improvise. |
| `daily FAIL … no 'done rc=' footer and no mission holds agency.lock` (or `day-watch FAIL … died mid-flight`) | The wrapper itself died before writing its footer: a reboot, an OOM kill, `kill -9`. `tail -30` that log, `uptime`, `dmesg -T | tail` for the OOM line; the next cron fire runs normally. Until 2026-11-08 this read `OK rc=running` forever. |
| Telegram `⏱ hard stop` | The run was still working at its limit (ten minutes before the next cron fire, 165 at most) and was stopped so the next fire starts on time; its edits are auto-committed. Once is fine. Twice in a week: the mission is taking on more than a slot holds — read what the tail of the log was doing (a slow directory? a deploy loop?) and tell the owner. Never raise `CLAWBOT_MAX_MIN` past the cron spacing. |
| Telegram `⏭ skipped` | The run waited two hours on `agency.lock` and gave up: another mission ran past its slot (a hung claude). `ps -ef \| grep -c 'permission-mode acceptEdits'` — if a process is still there past its stop time, read its log before anything; the hard stop should have killed it, so a survivor is a bug to report. |
| `env FAIL unset: TELEGRAM_*` | notify.py needs both `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in clawbot.env; without them every alert in the report, this one included, reaches no phone. the owner adds them (BotFather token, chat id from the bot's `getUpdates`). |
| `vault WARN … git pull failed / git push failed` (or Telegram `⚠️ vault out of sync`) | See "Mission git push rejected" below — it repeats every run until resolved, and the runs meanwhile use the checked-out code. |
| `reply-gate FAIL … stale` | `crontab -l` to confirm the line exists; check `reply-gate-*.log` tail for IMAP errors (bad SMTP creds refuse loudly). |
| Mission `git push` rejected | `git pull --no-rebase origin claude/clawbot-final-setup-kqsm3c` in the vault, resolve, push. Never force-push. |
| Lock stuck: `mission RUNNING` for hours but `pgrep -f "permission-mode acceptEdits"` is empty | Stale lock from a killed process: `rm agents/state/agency.lock`. Only with an empty pgrep — never kill a live mission. |
| Disk FAIL | Clear old `agents/state/mission_runs/*.log` beyond 14 days. Nothing else. |
| `ramp WARN … GATE cooldown=ACTIVE` repeatedly | The domain is being told no (5.7.x / "spam" / "blocked" in a 5xx SMTP error, or a receiver's bounce — two small receivers in 48h, or one gatekeeper). Paste the `reason`/`trips` from `agents/state/ramp_cooldown.json` and the `sent:false` error strings from `agents/state/outreach_sent.jsonl` to the owner; do not raise any cap by hand. |
| `REFUSED … targeting: <addr> is on microsoft` in a run log | Working as asked (the owner, 2026-10-28): cold sends and follow-ups go only to the operators in `outreach.targeting.operators` (google). The mission finds another address or moves on; `python3 agents/ramp.py --operator <addr>` shows the verdict. To widen it, add an operator name from `ramp.MX_OPERATORS` to that list ("their own server" replied 3 of 115). Replies to people who wrote to us are never refused by it. `targeting: could not confirm who runs <domain>'s mail` is the same rail when public DNS gave no answer at send time (2026-10-29: confirmed Google only) — that prospect is retried another run. Proof it held: `python3 agents/ramp.py --providers --since 2026-10-28T19:30` (counts by operator since the switch, no addresses) ends `✅ all N on google`. |
| `ramp WARN … GATE relay=HOLD` on one mailbox | The mail host answered that mailbox a temporary 4xx ("454 4.7.0 Account is temporarily unavailable", hey@ 2026-10-26): it rests `relay_hold_hours` at cap 0 while the others carry the budget, then sends again. No action the first time. If the same mailbox rests two days running, the owner checks that account at its host (Namecheap Private Email for hey@/sales@/webdesign@, Google Admin for the Workspace three) — a sending limit or a lock notice. |
| `ramp … PROVIDER HOLD` (cap 0) | Namecheap Private Email sent an abuse, lock or limit notice (Google account mail is deliberately NOT read as one — a Google limit shows up as an SMTP error or a bounce and trips the reputation cool-down instead). Read the notice in the hey@ Namecheap mailbox and `agents/state/provider_notices.jsonl`; then `python3 agents/ramp.py --clear-cooldown` (add `--false-alarm` when it was a misread, so the earned volume comes back). the owner reads it (mailbox + `provider_notices.jsonl`), fixes what it asks, then runs `python3 agents/ramp.py --clear-cooldown`. Nobody else clears it. |
| `held WARN` | the owner runs `python3 agents/check_replies.py --held` and decides per address. The engineer never decides. |
| `run-hours FAIL` | `crontab -l` vs config `outreach.ramp.run_hours_utc` disagree. Re-run `agents/deploy/install_live.sh --no-smoke` (idempotent) and paste `crontab -l`. |
| `mailboxes FAIL … set SMTP_PASSWORD_X` | A configured mailbox has no password in `clawbot.env`. the owner supplies it; until then that mailbox refuses and the others carry the budget. |
| a `link out` in the Telegram summary older than a few weeks | A prepared Stripe link nobody paid: a key test or a withdrawn quote. `python3 agents/check_payments.py --void "<client name>"` takes it out of links-out and nudges; the link stays live on Stripe and is still watched, so a payment on it is recorded as paid on a voided link. |
| `imap FAIL` (a mailbox ✗) | The last reply-gate fire could not log in to that mailbox, so replies there are unseen — since 2026-09-18 every reply to hey@/sales@/webdesign@ lands in mailbox2@'s Gmail. Password line in clawbot.env (Google: an App Password with 2-Step on), hosts in config; `tail agents/state/mission_runs/reply-gate-*.log` for the error. `imap WARN … 2h ago` = the gate is not firing: `crontab -l`. |
| `inbound FAIL` (an address ✗) | The domain's MX host (Google) does not know that address: it sends, and every reply to it bounces. Add it as an alias (Admin console → Users → mailbox2 → Alternate email addresses), then `python3 agents/verify_mailbox.py --own`. Cold sends from it are refused and its threads answered from another mailbox until then. |
| `auth-seen WARN` (`d=…gappssmtp.com`, or a fail) | The receiver saw a signature for the host's domain, not ours, or SPF failed: Google → Admin console → Gmail → Authenticate email → Start authentication; Namecheap → the domain's DKIM key in Private Email. SPF fail = the sending host's include is missing from the ONE spf record (`mail_auth.py` names it). |
| `dmarc WARN` | Aggregate reports show unaligned mail: `python3 agents/dmarc_reports.py` lists the source IPs. Ours misconfigured (a missing include or key) or someone sending as the domain. Leave `p=none` until it reads OK for weeks. |
| `mail-auth FAIL` | SPF/DKIM/DMARC missing on public DNS. Paste `python3 agents/mail_auth.py` to the owner — it's a Namecheap DNS fix, nothing on the box. Sending continues but placement is doomed until fixed. |
| `placement FAIL (spam)` (only while `outreach.seed.enabled` is true) | The domain is landing in spam. The ramp already held that mailbox at the floor. Run `mail_auth.py`; if clean, the copy/links are the problem — tell the owner; never raise a cap. |
| `ramp WARN … reply_floor=WARN` | 0 human responses to the last 100 aged cold sends. Not plumbing (check `dmarc` / `auth-seen` read OK): the copy or the targeting. Volume keeps climbing; it HOLDs only at 0 of 300. Paste the `--providers` table to the owner; never touch the floor numbers. |
| `ramp WARN … rejections=WARN` | One small receiver bounced a note as spam inside 48h (one cPanel box restarted every mailbox from the floor on 2026-09-29 — never again by itself). Logged, no cool-down. Two distinct receivers in 48h, or one gatekeeper, trip it. No action. |
| `hourly rail … from <mailbox>` / `domain hourly rail` in a run log | The cadence is per mailbox since 2026-10-04 (`max_per_hour` each, `domain_max_per_hour` across the domain); the sender rotates to a mailbox with budget, and with hey@ the only cold sender the refusal says `a WAIT, not a skip: the oldest ages out in N min` and the mission retries then (MISSION step 1b). `ramp.py` prints a `NOTE … sends planned this run … the hourly rail lets about N leave` when a run plans more than one mailbox can send. Normal at full volume, not a fault. |
| A warm-up note or seed probe in the owner's inbox after 2026-10-04 | Both are OFF by config. `grep -n enabled agents/config.yaml` under `seed:` / `warmup:` must read false; `python3 agents/warmup.py --status` must say "warm-up off". If a note still went out, paste the newest `reply-gate-*.log` lines naming warmup to the owner. |
| `launches WARN … awaiting the reply mission` for > 1h | The gate fires the mission every 30 min while a delivery step is unmarked; read the newest `reply-*.log`. If the mission keeps failing on it, `python3 agents/launch_site.py --mark <slug> emailed|announced` by hand after doing the step yourself. |
| `payments WARN … awaiting the delivery mission` for > 1h | Same: the mission must `check_payments.py --mark <link> handled` after delivering. Read the log; do the step; mark it. |
| `REFUSED — … Hobby plan` in a reply log | Vercel Pro is required before a client site can be deployed: vercel.com → team → Settings → Billing → Upgrade ($20/mo), then re-run the `launch_site.py --deploy` line from the pickup file. |
| `DEPLOY_UNVERIFIED=` in a reply log | The deployment did not serve the page title, so nothing was attached. Usually a renamed `<title>` or a broken build; fix and `--deploy` again. |
| `NOT_LIVE_YET … not_verified` | The domain is held in another Vercel account; the client's email carries the `TXT _vercel` row. The gate asks Vercel to verify every 30 min once it resolves. Nothing to fix on the box. |
| `NOT_LIVE_YET … dns_not_pointed` for days | The client has not set the two records. The mission already sent the exact clicks; nudge via the thread (screenshot / delegate access). Nothing to fix on the box. |
| `ATTACH_FAILED` in a launch.md | The domain is attached to another Vercel account (their old designer's?). The TXT `_vercel` verification record from launch.md proves ownership once added at the registrar; or the other account removes the domain. |
| A send REFUSED with `550 … blocklist` naming the VPS's own IP | The provider stamps the box's connecting address into the Received: header and the recipient's filter checks it. The SMTP hop now binds IPv4 (`outreach.smtp_ipv4_only`), so the listed IPv6 never appears; the refused prospect is re-sent on the next run. If a 550 ever names the IPv4 too, look it up at check.spamhaus.org and request delisting, or ask Hostinger for a clean address. |
| `ALIAS_FAILED` in a pickup file | Demo links fell back to vercel.app. the owner adds at Namecheap → Advanced DNS: `CNAME  *.preview  →  cname.vercel-dns.com`. Nothing to fix on the box. |
| `tailscale FAIL … EXPIRED` (the owner can't SSH from his phone) | The agency keeps running — it doesn't use Tailscale; only the owner's door is locked. Fix from a phone browser: login.tailscale.com → Machines → this box → ⋯ → **Disable key expiry** (do this regardless so it never recurs), then reauth from the Hostinger browser terminal (hPanel → VPS → terminal): `sudo tailscale up --force-reauth`, open the URL it prints, sign in. Termius reconnects after. |
| No agency commit pushed for 2+ weekdays (seen from outside) | The box or cron is dead, not Tailscale. Check the VPS is actually running in Hostinger hPanel first (suspension/stopped state), then from the box: `agents/deploy/health_check.sh` + `tail -30` the newest `daily-*.log`. |

## Hard boundaries

- Never edit `MISSION.md`, `REPLY_MISSION.md`, `send_email.py`, `config.yaml`
  rails, or price tiers — code changes go through the owner's coding sessions.
  (Adding a mailbox block under `outreach.mailboxes` is the one allowed edit.)
- Never run `send_email.py`, `prepare_payment.py`, or a mission by hand — cron
  and the gate scripts own execution; the engineer only installs, observes,
  and repairs the *plumbing*.
- Never print env values, tokens, prospect emails, or reply bodies into chat.
  Counts and ages only — `health_check.sh` already formats this safely.
