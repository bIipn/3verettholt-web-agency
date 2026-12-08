# Rail tests — run before touching send_email.py / ramp.py / check_replies.py

    bash agents/tests/test_rails.sh       # cold / reply rails, opt-outs, threading, caps, window, hourly rail
                                          # (per mailbox), content uniqueness, List-Unsubscribe, held addresses,
                                          # test-hook refusals, --seed refused while the probe is off, the targeting
                                          # rail (google only: cold + follow-up refused elsewhere, replies never; an operator DNS
                                          # cannot name warns on a dry run and is REFUSED on a real send; --operator says SKIP;
                                          # --providers --since counts every send since a time and says whether the rail held),
                                          # the demo rail (audit_first off: a cold body OR a follow-up without our demo link
                                          # is refused — a demo for every single pitch, 2026-10-29; a demo link with no
                                          # DEMO_OK from check_demo.py inside demo_check_hours is refused in every mode)
    bash agents/tests/test_ramp.sh        # self-ramp tiers, smoothing, every gate, cool-down life cycle,
                                          # provider hold, fail-closed, follow-up eligibility, budget sharing,
                                          # last-20-sends bounce window, two mailboxes (own caps, domain clamp,
                                          # auto-pick, thread ownership), reply floor WARN at 100 / HOLD at 300,
                                          # small-receiver rejections (two distinct in 48h, gatekeepers at once —
                                          # by MX or by the remote's own words, deferrals counted), seed probes OFF
                                          # (nothing blocked, placement advisory), per-mailbox hourly rail + the
                                          # domain's hourly sum + per-mailbox pacing (section HR), rate-judged
                                          # bounce / deferral / opt-out gates at volume with the absolute backstops
                                          # kept for small numbers (VOL), the mail host's 4xx resting one mailbox
                                          # instead of cooling the domain + a legacy 4xx cool-down read as nothing (RL),
                                          # every cold send a demo when audit_first is off — no audits planned (DM);
                                          # follow-up candidates offered only on targeted mail, the rest held (TG)
    python3 agents/tests/test_build_demo.py   # demo builder: spec → page, escaping, the three hero forms from the photo's
                                          # real size, every refusal (stock, hotlink, missing file / alt, uncited review,
                                          # placeholder, unsafe link, a #link to no section, a visit with no phone and no
                                          # email, no visit), palette contrast, one call button; THEIR
                                          # photos only: no source record, swapped file, stock page / file, another
                                          # business's site or photo, listings, resize; fetch_images records + bytes check;
                                          # the 3D mark's manners (out of the flow on a photo hero, sized by width, hidden
                                          # canvas really hidden, no tab stop before it is live, the loader returning the
                                          # mount's promise and waiting out a #section jump), the kill switch failing closed,
                                          # MARK 3D off / none, whose logo it is (their own site, its header, never a twin
                                          # of another client's), nothing the mark's code throws stopping a build
    python3 agents/tests/test_check_demo.py   # the live-demo check (fake fetcher): anchors, tel/mailto, outside links,
                                          # photos, map, fonts, the spec's name/phone/address on the page, warnings,
                                          # the record and latest_pass (host match, age, failed runs ignored), CLI lines
    python3 agents/tests/test_queue.py    # the night → day queue: every refusal the morning's send would raise (no
                                          # DEMO_OK, non-Google / unconfirmed, written to before, link not in body, a
                                          # repeated subject or opener, queued twice, over the §0b word cap, a no-photo
                                          # page whose email claims their photos or asks for none, directory photos the
                                          # email calls their own, "your logo in 3D" on a page whose mark is the seal or
                                          # that has none), HELD with the reason, --recheck fresh/ok/broken, the
                                          # one-in-three spread of no-photo pages, the queue target + --force, list /
                                          # count / json / drop, a sent or withdrawn entry leaving the queue by itself;
                                          # the stock subject "A first page for X" capped at stock_subject_max_share of
                                          # the target (--force does not lift it), --set-subject (only the subject
                                          # changes, the --add subject rails apply), --stock-subjects and the STOCK line,
                                          # a subject naming the demo's address refused, stock_cap on odd config values
    bash agents/tests/test_run_mission.sh # the headless wrapper: this run's exit classified by ITS log lines (not an
                                          # earlier run's), a bare 429 is no usage limit, the RUN CLOCK in the prompt, the
                                          # hard stop (rc 124 → footer + Telegram) ten minutes before the next cron fire
                                          # read from config, a 2h lock wait notified, the heartbeat GET only for a day
                                          # run with HEARTBEAT_URL set — no git, no network
    bash agents/tests/test_sync_cron.sh   # the crontab block follows config.yaml (a file stands in for the crontab): an
                                          # old-shape block rewritten, outside lines and the cron PATH kept, a no-op second
                                          # run, --check, a config change picked up, an empty crontab installed
    bash agents/tests/test_site_autodeploy.sh # the agency site deploys itself: no marker → deploy, same tree → silent, a
                                          # non-site commit ignored, a failed deploy retried on 3 runs then one Telegram
                                          # line, a new edit (or the same one after a revert) starts over, --now as the
                                          # hand retry, --status and guessed flags never deploy, one deploy at a time,
                                          # through run_mission.sh a pull that brings nothing new for site/ still
                                          # deploys; and with the real deploy_site.sh behind stub vercel/curl: a blocked
                                          # deployment is a failed try (the domain must serve every staged byte), the
                                          # commit goes live, not a dirty checkout — local git only
    # 2026-11-08 (the owner's five): test_ramp.sh §F2 (two nudges, first before second), §LW (Mon–Thu 14–19 UTC window),
    # §PZ (rested mailboxes); test_rails.sh §LT (the link test's LINK / OFFER arms at the sender); test_queue.py (arms
    # at --add, HELD, --arm); test_summary.py (reply intent, positives per 100 prospects emailed, the link-test read-out, no
    # 'sends remaining' on a non-sending day); test_run_mission.sh §9 (the config-driven hard stop)
    bash agents/tests/test_vercel_reach.sh # the deploy scripts' way round an unreachable api.vercel.com: no change while it
                                          # answers, else the first answering edge pinned for that run (VERCEL_PIN=), the
                                          # NODE_OPTIONS preload proved on node, served checks re-routed only for a host whose
                                          # own DNS is Vercel's (a parked domain is never) and never a direct try to a dead
                                          # address, deploy_demo.sh end to end, launch_site.py's CLI + Python API calls
    python3 agents/tests/test_mark3d.py   # the 3D mark at the top of every build: initials and the seal in all six display
                                          # faces (every pair of letters: its own counters, clear of the next, inside the
                                          # ring), the letters a name gives (joined ones kept, no real word dropped, an
                                          # unfortunate set stepped back from, with a note), their vector logo exactly as a
                                          # browser paints it (fill rules, cut-outs and their islands, relief where one
                                          # colour lies on another, clips and frames, <use> / <symbol> / nested <svg>,
                                          # units, compact arc flags, UTF-16) and every refusal, each naming the file (live
                                          # text, a picture or a pattern fill, strokes, see-through parts, white across an
                                          # edge, hairlines, an illustration, a self-crossing outline, entities, a file
                                          # built to keep the reader busy), --logo saving only the file that is the
                                          # ONE picture that links home from their header (on their own host or their
                                          # own store on their builder; never a badge, a second picture in that link, a
                                          # footer, a sponsor strip, a page that forwards away; never over a good one;
                                          # MARK_KEPT while their own logo is switched off),
                                          # the flat stand-in, JSON with no '[[', build_demo in each hero form + materials,
                                          # mark off (spec / config), the logo's source record like a photo's, the MARK plan
                                          # line, fetch_images --logo (notes/, never published), check_demo refusing a page
                                          # whose 3D scripts are missing, launch_site staging 3d/ (deploy_demo.sh's staging
                                          # is in test_vercel_reach.sh §12b–d). The browser side (WebGL, the fallbacks,
                                          # reduced motion) is checked with Playwright when agents/logo3d changes
    python3 agents/tests/test_summary.py  # the Telegram run report in the owner's template: six sections in order, counts
                                          # from the ledger (Pacific day, this run from the marker), money from Stripe
                                          # state, gates in plain words, no prospect address, preview sends nothing;
                                          # pending clients from deals.py (close / reopen / stale / paid), every send's
                                          # mail host (Google line, outside-list and unconfirmed warnings), the
                                          # day-closed shortfall and the under-target Overall; a --pending about a
                                          # client already listed folded into its row (by deals.py's name, a spelling
                                          # variant, or the contact on outreach.md's Prospect: line), a status-, date-
                                          # or address-led note never folded or lost, the count = the clients named,
                                          # the run's mailboxes, an --update that is only a send count left out, offer-arm
                                          # sends read as offered in the link test (not 'without a demo'); the call list
                                          # (quoted + quiet + not on hold, with the business's phone and why email is
                                          # done), on the Overall line and from --calls
    python3 agents/tests/test_seed.py     # seed placement probe life cycle (fake IMAP) + the ramp's placement gate,
                                          # Authentication-Results capture (Gmail/Yahoo/Outlook shapes, DKIM d= alignment), --auth
    python3 agents/tests/test_dmarc.py    # DMARC aggregate reports (fake IMAP): zip/gz/xml, aligned-vs-raw verdicts,
                                          # wrong-key DKIM, unaligned sources, dedupe, filing under DMARC without expunge
    python3 agents/tests/test_verify.py   # mailbox verifier DNS semantics (fake DoH): implicit MX, NXDOMAIN, resolver down
    python3 agents/tests/test_mail_auth.py  # SPF/DKIM must vouch for EVERY host our mailboxes send through (fake DoH):
                                          # missing half named, leftovers, which MX side needs aliases, the table + fix
    python3 agents/tests/test_deliverable.py  # our own addresses at the domain's MX (fake RCPT): cached verdicts, cold
                                          # refused from one the MX host does not know, live thread answered from one
                                          # that can receive, ramp skips it, UNKNOWN blocks nothing, App Password spaces
    python3 agents/tests/test_add_mailboxes.py   # CSV importer: column detection, id collisions, env quoting, no secrets printed
    python3 agents/tests/test_outreach_tools.py  # audit_email.py uniqueness/shape; sweep.py contact extraction
    python3 agents/tests/test_launch.py   # client-domain launches (fake DNS/RDAP/Vercel/HTTP): registrar detection,
                                          # the records email, deploy refusals (no token / Hobby / test config),
                                          # live-check reasons, pending/mark life cycle; Stripe payment watcher
                                          # (fake API, never prints the key); image attachments off replies
    python3 agents/tests/test_warmup.py   # warm-up life cycle (fake IMAP/SMTP/send): who warms, one note per tick,
                                          # per-day cap, seed-only recipients, spam rescue + reply, streak → ramp 0 → open,
                                          # dead-seed expiry, blocked-operator-first seed choice, unreadable operators
    python3 agents/tests/test_bounces.py  # inbox sorting with a fake IMAP: hard/soft/HTML DSNs, reputation
                                          # cool-down (a gatekeeper's rejection trips it; a small host's needs a
                                          # second distinct receiver inside 48h), STOP from another mailbox, quoted
                                          # footer, HELD, OOO, 8-bit subjects, provider notice → cap 0, human clears

The seed / warm-up / placement suites force `outreach.seed.enabled` and
`outreach.warmup.enabled` on in their scratch config — the live config has had
both OFF since 2026-10-04 — because the rail under test is the one that runs
when they are on; the ramp suite's section "OFF" covers the live state.

All dry-run, isolated temp state dirs, no SMTP/IMAP. `RAMP_NOW=<iso>` fakes the
clock and `CLAWBOT_CONFIG=<path>` points at a scratch config, in DRY-RUN only — a
real `--send` refuses while either (or a temp `CLAWBOT_STATE_DIR`) is set, by design.
