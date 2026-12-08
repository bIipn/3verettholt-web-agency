# 🤝 Closing Playbook — what to say after a prospect replies

For small owner-run businesses (wineries / restaurants / inns / shops / trades).
Warm, human, low-pressure — you're a one-person design shop that already did
the work, not a pushy salesperson. Prospects are anywhere in the US; "a web
designer in the Sierra foothills" goes only to a business in California (to a
farm in Kansas it means nothing) — anywhere else you are "a web designer in
California", or no place at all, and never a claim to be their neighbour (the
place line, §0b). **The agent replies and sells autonomously** using
`send_email.py --reply` (threaded; opt-outs hard-refused in code), per
`agents/REPLY_MISSION.md`. The ONE gated moment is money, and under
`closing.pay_when_live: true` it comes AFTER the work for a business that
already owns its domain: a clear YES puts the site on their domain first, and
the payment link goes out with the you're-live note (§3 "The money gate", §6).
A business that needs a domain or a new business email pays half to start
("Pay when it's live", below). Whether a link is auto-sent or drafted for
the owner follows `closing.autosend_payment_link` (it is `true`: auto-send + an
instant notify).

**The offer — "Your site, handled: site, domain, email and Google, all in your
name"** (the owner, 2026-11-18; §3 is the whole proposal). Prices come ONLY from
`closing.quote` and `closing.price_tiers` in config, and every NEW quote is:
- **one page — $800, once** (`closing.quote.one_page`): the site, live on their
  own domain, their business email and their Google listing set up — all in
  their name, in their own accounts;
- **multi-page — $2,000–3,500** (`closing.price_tiers.multi_page`), with the
  scope said plainly so "one page" never reads as a stopgap: the one page is one
  long, phone-first page with everything a customer comes for (what they sell
  and the prices, hours, the map, the call button, reviews, their photos), each
  a tap away; multi-page is for a business that needs separate pages of its own
  (a shop of many products; rooms, a menu and events, each with a page);
- **monthly care — $99/month** (`closing.quote.care`): optional, offered ONCE,
  in the proposal (§3), cancel any time — never pushed, never in a launch email.

Anyone already quoted keeps the number they were given — a price in writing in
their thread is the price (Hollis Organic Farm keeps the $75 care she agreed).
Never adopt a number the client proposes. In the templates below **$[price]**
is the number already in their thread, else $800 for one page; **$[care]** is
the care number already in their thread, else $99.

**Pay when it's live** (`closing.pay_when_live`): nothing is due until they
see the site working on their own domain; then ONE link for the full price (or
two halves if they ask). It is ONLY for a business that already owns a working
domain of its own — registered and resolving; a broken or dead SITE on a domain
they still own is fine — and is not asking us to set up a new business email.
Everyone else gets **the old order** — half to start, half when it's live:
- **they need a domain** (none yet, lapsed or expired, never registered — a
  domain `grade_site.py` calls dead, NXDOMAIN, is no domain), or **they ask us
  to set up a new business email** (the owner, 2026-11-18: "they can't just pay
  when it's live if they asked for the plan where we get them a domain and
  business email — that would cost us a lot of money"). The first half is paid
  BEFORE any work, the balance comes with the you're-live note, and it is said
  in one plain line, naming what is true: "since I'm setting up a new domain
  and email for you, it's half to start and half when it's live". The price
  never changes; the half covers OUR setup work, and the domain's yearly fee
  and the email plan are still theirs, paid straight to the registrar and the
  provider in their own name — never on the owner's card, never bought in his
  Vercel team;
- **the cap is full**: `python3 agents/check_payments.py --unpaid-live
  --count` already at `closing.max_unpaid_live` (3);
- **they would rather pay first.**

Check their domain and run that count before any email that says how they pay
(a quote, a check-in, the proposal) and use the wording they allow: every
"nothing (is) due until it's live" promise below is made ONLY where pay when
it's live applies; anywhere else that clause is "half to start, half when it's
live".
`launch_site.py --deploy` refuses an unpaid client with no `--domain`, or whose
domain does not resolve at all — that refusal means half to start, never a
way around it. Whether they asked for a new email no code can see: that half
of the rule is yours.

**Calls — the machine never phones or texts anyone.** Emails invite "text or
call 555-010-0199", text first: the owner does not answer numbers that are not in
his contacts (they go to voicemail). Every quote becomes a 📞 call card for
the owner — the price written in their `thread.md` puts the deal on
`python3 agents/run_summary.py --calls`, and those lines open 🔥 in
NEEDS-OWNER. The machine writes the card; the owner makes the call.

---

## 0. The audit-first cold email — RETIRED for cold sends (2026-10-28)

Every cold email carries a demo now (§0b; `outreach.tiers.audit_first: false`
and `send_email.py` refuses a cold body without a demo link). This shape is
kept for the record only — a follow-up carries a demo too (§4), and a
business whose facts could not fill a page gets no nudge.

When the budget says `audits_this_run`, the email carries the ONE verified,
specific finding and an offer, not a demo. It must read like a person who
looked, because one did (grade_site.py / verify_mailbox.py / curl). Four or
five sentences, one link at most (theirs, if any), no adjectives about us.

> Hi [name] — I'm a web designer [the place line, §0b] and I looked up
> [business] this week. The address on your [Yelp / Facebook / CAMP listing],
> [domain], [goes to a blank page / shows a full-page security warning /
> doesn't exist any more] — anyone who taps it gets nothing, and I'd guess that's
> costing you [table bookings / orders / calls] you never hear about.
>
> I build cinematic one-page sites for places like yours, phone-first, from your
> real photos. If you'd like, I'll build you a free preview this week — no
> strings, it's yours to keep either way. Just reply "sure" and I'll get going.
>
> — Your Name

Rules: the finding must be something the tool VERIFIED (never "your site
looks dated"); the ask is a one-word reply; the moment they reply, the reply
mission builds the demo before answering (REPLY_MISSION.md 3c).
`agents/audit_email.py` writes this email from the finding in one command,
with six subject shapes and four body shapes so no two prospects get the
same subject or opener; `--proof "<live client>"` adds the one line of proof
below.

**The one line of proof** (both tiers, from the day the first client site
went live). A stranger's only question is "is this person real": answer it
with the most recent LIVE client — business name and domain, plain text,
never a demo link:

> I did this for Hollis Organic Farm in Fairview last week — hollisfarm.com.

`python3 agents/launch_site.py --status` lists the live client sites; pick the
one the prospect would recognise as "a place like mine". One line, never two,
nothing if none is live. It goes after the demo link / offer and before the ask.

## 0b. The demo-first cold email (a built, verified demo in the email)

**Which first email?** `python3 agents/send_queue.py --arm <addr>` first. The
link test (the owner, 2026-11-08; `outreach.experiments.link_in_first`) puts each
address in one of two arms by a hash of the address: **LINK** → this section,
the demo link in the email; **OFFER** → §0c, the page described and offered
("want the link?"), the link going in the reply or the first nudge. The demo is
built and checked in both arms. The queue and the sender enforce the arm.

Aim for **80–100 words before the sign-off; 120 is the hard cap** (the queue
counts and refuses more) — the demo does the talking, and every extra sentence
is a reason to stop reading. One finding, one link (the demo), one line of
proof, one ask. The subject names the problem on THEIR domain, plainly: *"The
security warning on hollisfarm.com"*, *"Your home page still says 'Slide
title'"* — the one that sold named a problem, not a feature. Ten of our
thirteen replies came to a subject that quoted an exact element of their own
site (a button label, a menu item, a misspelling) plus their domain.

Four checks before it is queued (Reddit research, 2026-11-08 —
`agents/research/2026-11-08-reddit-cold-email.md`):
- **The finding is a fact plus its consequence in their money terms**, never
  the defect alone: not "your certificate expired" but "anyone whose phone
  tries https first gets a full-page warning instead of the farm, right when
  you're asking for CSA deposits." A finding the owner can tap and see (a
  Shop button that opens a page not found) out-replied findings he cannot
  see himself (a red warning, a dead domain) three to one in our own ledger.
- **You / your outnumber I / me at least two to one.** Reviewers of
  local-business emails literally count the "I"s.
- **None of the stock phrases** owners say they delete on sight: "I noticed",
  "quick call", "audit", "analysis", "AI", "hope this finds you well",
  "worth a quick chat". Their nouns instead: menu, hours, cabins, farm stand,
  pick-your-own.
- **A way out.** The close offers a one-word no — the one line owners
  volunteered they actually answer, and worth half a point of reply rate in a
  2,100-contact rewrite.

> Hi [first name] — I'm a web designer [the place line]. [ONE sentence:
> the verified finding and what it costs them in their own terms — "anyone
> whose phone tries https first gets a full-page warning instead of the farm,
> right when you're asking for CSA deposits."]
>
> So I built you a version from your own photos and your own words:
> [demo link]. Open it on your phone — every button on it works. It's yours
> either way, and anything you'd want different, say so and I'll change it.
>
> [the one line of proof]
>
> If you'd want it living on [their domain], reply and I'll tell you exactly
> what that takes — two lines at your registrar, the domain stays in your
> name, and I handle the rest. If not, a one-word no and I won't write again.
>
> — Your Name

**The place line** (the owner, 2026-11-18): "in the Sierra foothills" only to a
business in California; anywhere else "in California", or no place line at
all. `send_queue.py` reads the business's place from its `demo.json`, refuses
an email that breaks this at `--add` and holds it at the day's check (the fix:
"a web designer in California"); a place that names no state is never held.
The signature under every email is added by the sender — Your Name, "Text or
call 555-010-0199", the P.O. Box, "Reply STOP and I won't email you again." —
so a cold body carries no phone, address or opt-out line of its own.

**The 3D mark at the top of the page** (every build since 2026-11-17) is not the pitch and does not need a
sentence. When the builder printed `MARK 3D their logo`, the demo line may carry it in passing — "…from your own
photos and your own words, with your logo in 3D at the top" — because it is theirs, exactly. When it printed
`MARK 3D seal`, say nothing about it: the seal is our ornament, and calling it "your logo" would be a claim
about their brand that is not true — the queue holds, and the sender refuses, any message that puts a word for
their mark and a word for the 3D mark in one paragraph (`send_queue.py` quotes the sentence; MISSION.md step 4). When
it printed `MARK 3D off` or `none`, the page has no mark and the email says nothing of one.

## 0c. The offer-first cold email (the link test's OFFER arm)

Same finding, same demo, same proof, same way out — but the page is described
and offered, not linked. Every operator who tested it says a link to an unknown
domain in a first email costs replies (Overloop: 9.4% → 5.1%); the web-design
posts that converted offered the page and sent it on reply. We find out on our
own list: the arm is judged after ~500 sends on positive replies AND paid
(`python3 agents/experiment.py --link-test`). The queue refuses an offer-arm
email that carries the link, one that names the page's address without the
`https://` (a mail client linkifies `blue-oak.preview.…` all the same —
describe the page, never where it lives), and one that does not offer it.
About 70 words:

> Hi [first name] — [ONE sentence: the verified finding and what it costs
> them, in their terms.]
>
> I went ahead and built [Business] a first page from your own photos and
> words — the hours, the [stand / menu / cabins] and the call button all
> working on a phone. It's yours either way. Want the link? Reply with a
> word and I'll send it.
>
> [the one line of proof]
>
> If not, a one-word no and I won't write again.
>
> — Your Name

When they answer (anything short of a stop), the reply opens with the link
(REPLY_MISSION 4c0; `check_demo.py` DEMO_OK inside 24 hours first). If they
never answer, the first nudge carries the link as its one new thing (§4).

**A business with no website** is not told it has no website — that is not a
pain the owner feels ("absence of a site is not a felt pain; something that
recently changed is", a decade-long web seller; our no-site emails reply at
1.0% against 3.3% for a dead link). The finding sentence names the demand they
already have and the moment it leaks: their reviews ("three reviews this year
say people couldn't find your hours"), the market they sell at, a season
opening, an active Facebook page with no link to tap — and the moment: "when
someone hears about you at the market and looks you up, that's where they
decide." The subject is not always "A first page for [Business]" (57 of 60 queued
emails on 2026-11-08 were; 1.0%): the demand signal or the product and town
work as well, with their name in it — "Blue Oak Farm's Travel Kansas listing, as a
page", "A page for Blue Oak's pumpkin patch on Route 9". Vary it; the queue refuses a repeated subject, and
holds at most a quarter of its target in the stock shape (29 of 36 were, 2026-11-12).

**The pictures came from a directory, not from them** — a tourism board's
listing, a state "Grown" directory, a chamber roster (92% of the 2026-11-08
queue; `build_demo.py` prints `[third-party]` beside `PHOTOS FROM`). They are
theirs to show, but "your own photos" is not true of them, and a reader who
knows where that picture came from stops trusting the rest. The demo line
says what happened:
> So I built you a page from the photos on your [Travel Kansas] listing and
> your own words: [demo link].
(the queue holds an email that calls listing photos "your own").

**No photos of theirs anywhere** (the page is type-led, built from their
facts) — the demo line says "from your own words", never "from your own
photos" (the queue refuses that on a no-photo page; it would be a lie), and
the email carries ONE extra sentence right after it; the queue refuses the
email without it (the owner, 2026-11-08: "still build it based on the info we
have and ask for pictures"):
> It's built from your words for now — if you send me three or four photos
> of [the stand / the shop / the animals / your work], I'll drop them in and
> it'll look twice as good.

Rules: the finding is something a tool VERIFIED, and it is the one they would
feel (a warning screen, a dead link, placeholder text) — "no viewport tag" only
when nothing stronger exists, and then said in their terms ("the wine list
comes up tiny on a phone"); nothing about us but the proof line; no "cinematic",
no "AI", no adjectives; never a price. "Every button on it works" is a
promise `check_demo.py` has just proven (DEMO_OK) — never send the line
without it. Changes and additions they ask for are welcome and never a
reason to hesitate (the owner, 2026-10-30): make them, redeploy, re-check.

---

## 1. First response (they replied — move toward a quick call or a yes)

**If they're warm ("this looks great / how much"):**
> Hey [name] — really glad you like it! I built that one because [their place]
> genuinely deserves a site as good as the [food/wine/view] is. It's $[price],
> once, and that's everything handled in your name: the site on [their domain /
> a domain of your own], your business email, and your Google listing set up
> and verified. [Their own working domain:] Nothing is due until you've seen
> it working on your own domain — then it's one payment. [No domain yet, or
> they asked for a new email:] Since I'm setting up a new [domain and email]
> for you, it's half to start and half when it's live. Want me to get it
> started? Any questions, text or call 555-010-0199 — a text is quickest.

This is the first price in writing, so the §3 proposal goes under it (what's
included, who pays what, the guarantee, care offered once). Over the cap
("Pay when it's live", top of this file), or when they say they'd rather pay
first, the payment sentence is the old order instead: "Half to start and half
when it's live — or all at once, if that's simpler." Never promise
pay-when-live without the count under the cap and a working domain of their
own.

**Timeline — say what is actually true, which is faster than they expect.** The
demo is already built, so the answer is "today", not "about a week": the page
can be finished the day they say go, and going live on their own domain is two
small records at their registrar — I send the exact clicks and it's usually up
within the hour, certificate and all. Dana Hollis paid at lunchtime and
hollisfarm.com was live the same afternoon. With no domain yet, the first
half comes first, then the step that is theirs: buying one in their own
account (a short call with the owner or an email walks them through it). Their
business email and their Google listing each wait on a step only the owner
can take — signing up with their email provider, and Google's own
verification of the listing, which can take a few days — so name those steps
and never put a date on them. Never
quote a week for a one-pager that already exists; never promise a time that
depends on a step only they can take, without naming that step.

**If they're curious but hesitant ("interesting, tell me more"):**
> Totally — no pressure at all. That demo is real and already live; you can send it
> to anyone. What I'd do for [their place] is [one specific thing: "make the menu
> the star on phones" / "put your patio front and center"]. Happy to send a short
> scope + price, or answer anything here. What's on your mind?

**Always:** one clear next step (scope doc, a call, or "reply yes and I'll start").
Never more than one ask.

**If their business has CHANGED since the demo was built** (they replied saying
they do something different now — a different service, a different focus, a
different name): this is a good reply, not a problem, and it is never a reason
to go quiet on them. Answer the question they actually asked — price and
timeline — in the same email. Then, in one sentence: the demo shows what their
current site shows, the real one gets built around what they do NOW, and one
round of changes is included either way. Ask them to say in their own words
what the site should lead with — never invent their new services, never
rebuild the demo before they have answered, and never change the price because
the content changed. A rebuild before they have said yes is unpaid work on a
guess.

**If they ask who they're dealing with:** point them at the agency site
(`agency_site.url` in config) once `agents/deploy/deploy_site.sh --check`
prints `LIVE=`, plus one or two live demos. Before it is live, honesty beats a link: "no site of my own yet,
here are two pages I built" is what got Dana to say "sounds really good".

---

## 2. Objection responses

Every answer here ends with one step toward a yes. Own a mistake in one
sentence and move on; never close a thread yourself (REPLY_MISSION ground
rules). Only an explicit STOP / remove / unsubscribe ends a conversation — and
those never reach you.

**"You got that wrong" / "that's not on my site"** — they are right, or they
fixed it since. One sentence that owns it, no apology paragraph, then the
thing that is true and worth their money: the demo (build it first if the
thread has none — REPLY_MISSION step c).
> You're right — that was my mistake; it isn't on your site, and thanks for
> telling me. The part that still stands is the page itself: I built you a
> version from your own photos and words, and it's here: [demo link]. Open it
> on your phone. If you'd want it on [their domain], it's $[price] and I
> handle everything — your email and Google listing included. Want me to send
> the details?

(How they pay rides in the §3 proposal that goes under it — never a "nothing
due until it's live" here, which is only true on a working domain of their own
with no new email to set up.)

**"We already have someone" / "my designer is rebuilding it"** — never "I'll
stay out of the way". They are spending money on a website right now, which
makes them a buyer; give them a concrete reason to keep you in the picture
and a date.
> Good to hear you're investing in it. Two things I can do from here: the
> preview I built stays live, so if the rebuild stalls or runs over budget,
> mine can be on [their domain] the day you say go, for $[price], done. And once
> the new site launches, I'll go through it on a phone and send you a short
> fix list, free. When are you expecting it to go live? I'll put a note in
> for that week.

Then put the date on the deal, so the note is real: `python3 agents/deals.py
--revisit <addr> --on <YYYY-MM-DD> --why "designer launch — their date"` —
the date they gave, or three weeks out if they gave none. §2c is what
happens when it comes. the owner, 2026-11-05: "we have to always be ready to
make a sale and always keep them on the hook" — a designer who is "doing
theirs" is a deal in waiting, never a closed one.

**"No thank you" / "not interested"** (no STOP word — those are suppressed
and never answered) — one short, gracious reply, the door left open, and then
the thread is theirs. Never argue, never a second pitch, never a second email.
> Understood, thanks for letting me know. The preview stays up for 30 days at
> [demo link] in case it's useful later, and it's $[price] whenever you want
> it live. I won't follow up — just reply here if anything changes. And if you
> know another business that could use a page like this, I'd be glad of the
> introduction.

Only if their decline said something kind about the demo ("it looks great,
we're just not ready"), add the one permission line, quoting their words:
> You said "[their exact words]" — may I quote you on my site? First name and
> business, or no name at all. A one-word no is fine.

Kind words go on the agency site only after an explicit yes from the writer
(REPLY_MISSION "Kind words"; the record is `03 - CLIENTS/kind-words.md`).

**"???" / "Who is this?"** — they didn't recognise the email. Who you are in
one line, the finding in one line, the demo, one question.
> Fair question — I'm the owner, a one-person web designer. I noticed
> [the finding, half a line] on [their domain], so I built a version of your
> site from your own photos: [demo link]. Would you want it live on your
> domain?

**"It's too expensive."**
> I hear you. Two things that might help: nothing is due until you've seen it
> working on your own domain — you pay once it's live, not before. And the
> $[price] is everything, once: the site, putting it on your domain, your
> business email and your Google listing set up, all in your name. The only
> other costs are the domain itself (about $11–20 a year, to your registrar) and
> Google's email only if you want it (about $7 a user a month; Zoho's free plan
> works too) — no monthly lock-in, no markup. Want me to get it started?

Over the cap, the first sentence becomes the old order ("half to start, half
when it's live"); with no domain of their own yet, or when they asked for a
new business email, it is "since I'm setting up a new [domain and email] for
you, it's half to start and the rest only once you've seen it live". On their
own working domain with no business email today (no MX in `launch.md`, or
nothing in the thread), the email is not part of the nothing-due promise: say
"your business email too, if you want it (that one's half to start)", or
leave it out. If they ask to split it, two halves is fine either way (§3).

**"My nephew / cousin / a friend does our website."**
> That's great — and honestly if it's working, keep it! What I built is a different
> tier: cinematic, phone-first, your real photos doing the selling. If you ever want
> that level without the back-and-forth, the demo's live and I'm right here. No rush.

**"We're too busy right now."**
> Completely get it — [harvest season / the dinner rush] comes first. That's the
> beauty of it: it's already built — I do the rest from your existing photos and
> menu, you barely lift a finger, and it can be live the day you say go. I can
> hold the demo live for you to sit on. Want me to just get it started so it's
> ready when you surface?

**"Does it actually work on phones?"**
> That's the whole point — it's built phone-first, since that's where people find
> you. Open the demo on yours right now [link] and scroll; that's exactly what your
> customers would get. Looks better on mobile than most sites do on desktop.

**"Can you change [X]?"**
> Of course — that demo's just a starting point I made to show the style. The real
> one is built around your exact photos, colors, and words. Tell me what you'd want
> different and I'll fold it in.

**"Let me think about it."**
> For sure — take your time. The demo stays live at that link so you can show it to
> [partner/family]. I'll check back in a few days; and if you decide sooner, just
> reply "let's do it" and I'll start. No pressure either way.

---

## 2b. The quiet deal — one check-in, toward the sale (2026-11-05)

Six deals sat "waiting on them" for a week with no word from us: a quoted
prospect who goes quiet is not a no, and a silent week after a quote is where
sales die. `deals.py` marks a deal **check-in due** once we have waited four
days; the daily mission sends ONE check-in (`send_email.py --reply` — a reply
to someone who wrote to us is never blocked by the targeting rail; a demo
link in it still needs a `DEMO_OK` inside 24 hours, so `check_demo.py` the
preview right before, or send the price-only shape with no link), at most two
per deal, then the thread is theirs. Never "just checking in": every check-in carries the thing
that moves it — the price and how they pay (nothing due until it's live, where
that applies), one question they can answer in a word — and it is short.

> Hi [name] — the preview's still up at [demo link], and the $[price] stands,
> with nothing due until it's live on your domain. One question so I can plan
> the week: would you want it live on [their domain] this month, or is the
> timing off? Either answer helps — by email, or text or call 555-010-0199.
>
> — Your Name

Over the cap, or for a business with no working domain of its own or a new
business email to set up ("Pay when it's live", top), "(half to start, half
when it's live)" replaces the nothing-due clause — check both before you
write it.

After a scope/quote with no reply: the same shape, naming the one thing they
asked about. After the second check-in, stop; a new reply reopens it.

**They asked us to wait** ("hold until I send my page list", "not before
January"): `deals.py --hold <addr> --on <their date, else three weeks out>
--why "<their words>"` — no check-in until that date; a promise of no
deadline is kept. The day it ends the deal reads `hold ended`, and the one
check-in above goes, naming what we were waiting for ("whenever the page
list is ready, the $[price] stands — want me to start from the one page you
have?").

## 2c. The revisit — their designer's date came (2026-11-05)

`deals.py` marks the deal **revisit due** on the date. First look, then
write: `python3 agents/grade_site.py https://<their domain>` — is it still
the old page, or is the new site live? Real findings only, in their terms.

**Still the old page (the rebuild slipped):**
> Hi [name] — I checked [their domain] this morning and it's still [the same
> warning / the same page]. If the rebuild has slipped, the page I built is
> still up at [demo link], checked and ready — it can be live on your domain
> today for $[price], nothing due until it's live. Want me to start it? A text
> to 555-010-0199 works too.

**The new site is live:**
> Hi [name] — saw the new [their domain] go live, congrats. I went through
> it on a phone like I said I would: [two or three real findings — "the
> phone number isn't tappable", "the menu PDF is 9 MB", "the contact form
> says sent but nothing arrives"]. Happy to fix those for you — or, if the
> new one isn't what you hoped, the page I built is still at [demo link].
> Which would help? Text or call 555-010-0199 if that's easier.

Then set the next revisit three weeks out (`deals.py --revisit`), at most
four in all; a reply reopens the conversation at any point.

## 3. The proposal — "Your site, handled" (it goes with every quote)

Every email that puts a price in writing for the first time in a thread — the
§1 answer to "how much", or a yes that came before any price — carries this
proposal under its own few lines. It IS the quote: who pays what and the
guarantee go on every one, and it is the ONE place care is offered. A later
email that repeats a price already quoted does not send it again. A reply to
someone who said no (the §2 decline note) never carries it — the decline is
the short note, the introduction line and, only when they were kind, the
permission line. Plain text, short lines — no grid a phone can break.

> **Your site, handled — [Business Name]**
> Site, domain, email and Google, all in your name.
> Prepared by Your Name · [date]
>
> **Included, for $[price] once**
> • Your site, built from the page you saw — [their real photos, menu, hours,
>   reviews], phone-first. [One page: one long page with everything a customer
>   comes for, each part a tap away. / Multi-page: the pages we agreed — …]
> • Live on your own domain, [domain] — it stays in your name. [No domain yet:
>   you buy one in your own account at Namecheap or Cloudflare (about $11–20 a
>   year, paid by you) — once the first half is in, I'll walk you through it
>   on a short call or by email — and add hey@youragency.com as a user so I
>   can set it up.]
> • Business email at your domain, in your own account: Google Workspace
>   (about $7 per user a month on an annual plan, or $8.40 month to month,
>   billed by Google) or Zoho Mail's free plan (up to five users). You add me
>   as an admin and I add the records your provider shows. [Leave this line out
>   when [domain] already has working email — that stays exactly as it is.]
> • Your Google listing: you claim and verify your Google Business Profile
>   (Google lets only the owner do that) and add hey@youragency.com as a
>   manager; I set it up, verify your site in Google Search Console and submit
>   it to Google Search. That means verified on Google Maps and submitted to
>   Google Search — nobody can honestly promise a ranking, and I don't.
> • One round of changes once you've seen it live.
>
> **Who pays what**
> • Me: $[price] once — plus $[care] a month only if you want care.
> • Your domain registrar: about $11–20 a year, paid by you directly.
> • Google: $0 for the Business Profile; $7–8.40 per user a month only if you
>   choose Workspace (Zoho's free plan is $0).
> • Nothing else: no markup on domains or email, no exit fee.
>
> **My guarantee**
> Everything is registered to you, in your own accounts, from day one. I only
> have helper access, which you can remove any time. If you stop care, you keep
> your domain, your email and your Google listing, and I send you the site
> files. No surprise charges: the only prices are on this page.
>
> **Optional — monthly care, $[care] a month, cancel any time.** Up to 30
> minutes of edits a month (hours, prices, seasons, photos), live within two
> business days; the site and its certificate watched; reminders 60 and 30 days
> before your domain renews (it stays on your card); your email records kept
> passing; your Google profile kept current. Only if you want it — the site is
> yours either way.
>
> **Timeline:** the site is ready the day you say go, and live on [domain] as
> soon as your two registrar lines are in (usually within the hour). Email and
> Google follow as soon as you've done your parts (signing up, Google's
> verification).
>
> **Paying:** nothing is due until you see it working on your own domain. Then
> one link for the $[price] — or two halves, if that's easier; just say.
> [With the email line in:] If you'd like me to set up the new business email
> too, it's half ($[half]) to start and half when it's live instead.
>
> **To start:** reply "let's do it" — I'll put it on [domain] and send you the
> two small lines your domain needs (or set them for you). Questions first?
> Reply here, or text or call 555-010-0199 — a text is quickest.
>
> — Your Name · hey@youragency.com

The Paying line above is ONLY for a business that already owns a working
domain ("Pay when it's live", top). **No domain of their own yet, they asked
for a new business email, over the cap, or they'd rather pay first** (the old
order — "The money gate" below), the last two blocks read instead:
> **Paying:** [No domain yet, or a new email asked for: since I'm setting up a
> new [domain and email] for you,] half ($[half]) to start, half when it's
> live on your domain — or all at once, if that's simpler. The domain and the
> email plan stay in your name, paid by you, as above.
>
> **To start:** use this secure link for the first half — [Stripe link] [a
> quote before their yes, no link minted yet: reply "let's do it" and I'll
> send you a secure link for the first half]. The moment it's in, I begin:
> you'll get one email from me with [the two small lines your domain needs
> (or I can set them for you) / no domain yet: how to get your domain in your
> own name — a short call or step by step by email]. Questions first? Reply
> here, or text or call 555-010-0199 — a text is quickest.

**Two halves under pay when it's live** (they asked to split it — a business
on its own working domain only; one that needs a domain or a new email pays
its first half BEFORE any work, the old order): the you're-live note carries
the first half (`--stage first`, half the quoted
price) instead of the full link (one already sent is retired first:
`check_payments.py --void <link_id>`), and the thank-you for it carries the
second (`--stage balance --after-live`, which gets its one nudge). The unpaid notice
and the release run only on a full after-live link, so an unpaid first half is
the owner's: it stays on `check_payments.py --unpaid-live`, and goes in the
pickup file under 🔥 once it is `closing.unpaid_notice_days` old.

**"Can I pay by PayPal / Venmo / Zelle?"** — never stall the yes over the
rail. The Stripe link already takes any debit or credit card, Apple Pay and
Google Pay (PayPal's own debit card works). Say that plainly, once. If they
say PayPal is the only way they can pay: don't argue, don't invent a PayPal
address — "PayPal isn't set up on my end yet; if that's the only option for
you, tell me and I'll have it sorted this week" — then pickup file 🔥
"client needs PayPal" and notify the owner. Never accept a promise to pay
later as a payment: under pay when it's live the work starts on a clear yes
and the money follows the live site; in the old order (a new domain or email
to set up included), delivery starts when the machine sees money.

**The money gate (config `closing:`).** The gate is the price, not a person: an
amount outside `closing.price_tiers` is refused in code, so the only prices
that can leave the machine are the owner's own, and every new quote is
`closing.quote`.
- **`pay_when_live: true` — the live path.** First, does it apply at all:
  they already own a working domain (in the thread, `pipeline.md`, or their
  `demo.json` `"website"` — and it resolves: not one `grade_site.py` or
  `launch.md` calls NXDOMAIN; a `demo.json` `"domain"` was theirs once and
  counts only if it resolves AND nothing in their `outreach.md` or thread says
  it lapsed or went to someone else (parked, for sale, forwarding to a
  stranger) — when in doubt it is not theirs; REPLY_MISSION step 4f.0) AND they
  have not asked us to set up a new business email. If not → the old order.
  If so, a clear yes
  gets NO payment link. Then the cap: `python3 agents/check_payments.py
  --unpaid-live --count`. Under `closing.max_unpaid_live` (3) →
  `launch_site.py --deploy --domain <their domain>` and the DNS email
  (REPLY_MISSION "Delivery"); the ONE link is minted with the you're-live
  note — `prepare_payment.py --amount <quoted> --stage full --after-live …`,
  which refuses until the site is `LIVE=` on their domain (§6). At or over
  the cap, or when they'd rather pay first → the old order. `--deploy`
  refuses an unpaid client with no `--domain`, or whose domain does not
  resolve at all: that is the old order too — never a workaround.
- **The old order** — the first half (`--stage first`) on the yes, BEFORE any
  work, the balance (`--stage balance`) with the you're-live note; or the
  whole price up front (`--stage full`, no `--after-live`) if they asked for
  that.

Every link — the after-live one too — leaves under `autosend_payment_link`:
- `autosend_payment_link: false` — the agent fills this proposal,
  writes it + the exact `prepare_payment.py` command into the pickup file,
  tells the client payment details are coming today, and notifies the owner.
  the owner approves the amount, runs the command, sends the link.
- `autosend_payment_link: true` (the setting today) — the agent runs
  `prepare_payment.py` itself (the quoted amount), sends the link via
  `--reply --send`, and IMMEDIATELY notifies the owner (client + amount + link).
  A link charges nobody until the client chooses to pay — but the owner must be
  able to catch a misread the moment it happens.

---

## 4. The two follow-ups (non-repliers: the first 4+ days after the cold email, the second 6 days after the first)

Two nudges per prospect, ever — `outreach.follow_up.max_followups: 2` since
2026-11-08 (the owner's call on the Reddit research: every large 2026 dataset
puts 42–59% of replies in follow-ups and the third email books the most
meetings; the risk is spam complaints, which climb from the third touch, so
`python3 agents/experiment.py --nudges` reads replies, positives and opt-outs
by step, and `max_followups: 1` turns it back off). `send_email.py --followup` enforces the count and the
gap, threads each under your original email, and refuses anyone who replied
(that's a `--reply` thread), opted out, bounced, or is held for the owner.
Follow-ups only switch on once the domain is 4 weeks old with 20+ cold sends
behind it, and a gate can suspend them for the day. `python3 agents/ramp.py`
lists the candidates with `nudge 1 of 2` / `nudge 2 of 2` — first nudges go
before second ones. Neither is a second pitch; each is a short bump with ONE
new thing that makes it easy to say yes or no.

**Nudge 1** (4+ days after the cold email):
> Hi [name] — the first page I built for [business] is still up:
> [demo link]. [ONE new thing: a second finding, or what you'd add next —
> "I'd put your Saturday market hours right under the name."] Should I keep
> it up for you to look at, or take it down? Either answer is fine.
>
> — Your Name

For a thread in the link test's **OFFER arm** (`send_queue.py --arm <addr>`;
their cold email had no link), the one new thing IS the link:
> Hi [name] — here's the page I mentioned, built from your own photos and
> words: [demo link]. Open it on your phone — every button works. Should I
> keep it up for you, or take it down?

**Nudge 2** (`second_delay_days` = 6 after the first, same thread, shorter,
and the only one that says it is the last):
> Hi [name] — last one from me. [Business]'s page is still live at
> [demo link]. If you've gone another way, a one-word no closes this out; if
> you'd want it on [their domain], reply and I'll have it live the day you
> say go.
>
> — Your Name

Rules: three or four sentences, the same link, ONE new thing (the nudges that
replied all carried something new — a built demo, a second finding; the ones
that only repeated the offer got a decline and an opt-out), planned not
apologetic (never "just floating", "just checking in", "in case it got
buried"), a yes/no the owner can answer in a word, "last" only on the second
(it's true — the tool won't allow a third), and the usual "reply STOP"
footer. If the original hook has changed (their site came back, they fixed
the cert), don't nudge at all — `python3 agents/ramp.py --no-nudge <addr>
--why "they fixed it"` (no slot reserved, the nudge refused), note it in
pipeline.md and move on.

**The audit-era nudge — "I went ahead and built it."** Their cold email went
out before every cold email carried a demo: it offered a free preview if they
replied, and they never did. Build the demo first (MISSION step 3), then
nudge 1 carries it — the preview they were offered is now real:

> Hi [name] — [Half a line, the same finding: "the link on your Yelp page
> still goes to a blank page."] I went ahead and built the preview I
> offered, from your own photos and words: [demo link]. Open it on your
> phone. It's yours either way.
>
> [the one line of proof, §0 — the most recent live client]
>
> If you'd like it living on [their domain], just reply.
>
> — Your Name

**No demo, no nudge** (the owner, 2026-10-29: "a demo for every single pitch").
A thread whose business cannot fill a page — no services, no words, no facts
(a missing photo is not that: the page is built type-led and the email asks
for pictures, §0b) — gets no follow-up: `send_email.py --followup` refuses a
nudge without a demo link. Mark it `python3 agents/ramp.py --no-nudge <addr>
--why "no page to build"` (the ramp reserves no slot for it), note
`do-not-nudge` in its pipeline.md row and move on. The audit-only nudge ("the offer stands if you want
it") is retired with the audit-first email it followed.

The proof line is the ONE thing a nudge may add that the first email didn't
have, and only because it is evidence about us, not a new claim about them.
Re-verify the finding before sending: if they fixed it, don't nudge
(`ramp.py --no-nudge <addr>`).

---

## 5. Delivery — putting it on THEIR domain (a yes under pay when it's live, or a payment)

Under pay when it's live this starts on a clear yes (with the cap count under
`closing.max_unpaid_live`), before any money — only for a business that
already owns a working domain and asked for no new business email; in the old
order (every one that needs a domain or a new email) it starts when the first
payment lands. Everything below is the same either way.

The model, said the way a client hears it: *your domain stays yours; I host the
site; two lines at the place your domain is registered connect the two; the
padlock comes with it automatically.* `agents/launch_site.py --deploy` writes
the actual email (`03 - CLIENTS/<slug>/launch-email.txt`) with their
registrar's exact clicks — send that, personalised. What to say when they
write back:

**"How does it get on my domain? Do I need to buy anything?"**
> Nothing to buy and nothing moves. The site lives on my hosting; your domain
> stays registered in your name exactly where it is. Two lines get changed
> where the domain is registered so [domain] points at the new site, and the
> security certificate (the padlock) is issued for you automatically and
> renews itself. Your email keeps working — those settings aren't touched.

**They sent a screenshot of their DNS page**
> Perfect, that's the page. Two rows: the one that says A with @ (right now
> [their value]) — change the value to 76.76.21.21. And www — make it a CNAME
> pointing at cname.vercel-dns.com [or: add a www row, type CNAME, value
> cname.vercel-dns.com]. Leave every other row alone and hit save. I'll email
> you the minute it comes through.

**"I don't know how to do this" / "can't you just do it?"**
> Totally fine — this is the one part that's on your side of the fence, and
> I'll make it painless. [Registrar with delegate access: GoDaddy/Cloudflare →
> "GoDaddy can give me access to just the domain without ever sharing your
> password: Account Settings → Delegate Access → Invite to Access →
> hey@youragency.com, access level 'Domains Only'. I'll set the two lines the
> same day and you can remove me right after."] [No delegate feature → "Send me a screenshot of the DNS page and
> I'll mark exactly which two rows to change — takes you two minutes."]

**They send a password** — never use it, store it, or repeat it:
> Please don't send passwords over email — I'd rather you keep that safe. The
> two easier ways: [delegate access] or a screenshot of the DNS page, and I'll
> point at exactly what to change.

**"Done!"** → run `launch_site.py --check --slug <slug>` and answer from what
it printed: `LIVE=` → §6 · `cert_pending` → "It's in — the padlock is minutes
away; I'll confirm as soon as it's fully live." · `dns_not_pointed` → "Not
through yet on my end — the @ line still shows [value]; usually it just needs
the save button or an old duplicate row deleted. Want to send a screenshot?"
· `www_pending` → "The main line is in and [domain] is live; the www row still
shows [value] — change that one the same way and www follows." · `proxied` →
"Nearly — the orange cloud next to those two rows needs to be grey (DNS only)
so the padlock is issued for you." · `not_verified` → "One more small row
proves the domain is yours: TXT, host _vercel, value [txt]."

**No domain at all** — the old order: this starts only once the first half is
paid ("Pay when it's live", top; `launch_site.py --deploy` refuses an unpaid
client with no domain). They buy it, in THEIR own registrar account, paid by
them: never bought by us, never on the owner's card, never in his Vercel account.
> Easiest is a domain in your own name, in your own account — Namecheap or
> Cloudflare, about $11–20 a year, paid by you (I'd try [business-name].com).
> It takes five minutes: I can walk you through it on a short call — text or
> call 555-010-0199 and we'll find a time — or step by step here by email.
> Once it's yours, add hey@youragency.com as a user on it and reply with the
> name; I'll do the rest. Until then the site is live at [PUBLIC_URL], so you
> can already share it.

Accepting that invitation is the owner's five minutes (pickup file 🔥, like
delegate access); then `launch_site.py --deploy` again with `--domain`. A
client who wants the call goes in the pickup file as a 📞 line — their number,
and that it is the domain walk-through. The balance goes with the you're-live
note once it is on their domain (§6, the old order).

**Business email — only on a domain with no working email today.** Their
`launch.md` says whether the domain carries email (MX). If it does, their email
works: it stays exactly as it is, and no existing MX or TXT record is ever
touched. If it has none:
> For email at [domain], it lives in your own account too: Google Workspace
> (about $7 per user a month on an annual plan, or $8.40 month to month,
> billed by Google) or Zoho Mail's free plan (up to five users). Sign up with
> [domain] as your domain, add hey@youragency.com as an admin, and I'll add
> the records it shows during its setup — you won't need to touch them.

Logging in as their admin and adding exactly the records their provider's
setup shows (at their DNS, through delegate access) is the owner's hands
(pickup file 🔥); without delegate access the records go to the client the way
the site's two lines do (the screenshot path). Nothing else in their DNS moves.
A new email is set up only with money in: this note goes, and the 🔥 line is
written, only once a payment is on file. A client who asked for the email is
in the old order (the first half paid before any work); one on pay when it's
live who never asked gets the note after the site's payment — and if they ask
for it before then, say so in one line ("happy to — I'll set up the email as
soon as the site's paid for").

**Their Google listing.** Only the owner, or someone acting with their
consent, may verify a Business Profile — that part is theirs:
> On Google, go to business.google.com and claim [Business] (or add it if it
> isn't there yet), verify it the way Google offers you, then add
> hey@youragency.com as a manager in the profile's settings. I'll take it
> from there.

Then, the owner's hands (pickup file 🔥, filled from their `demo.json`): accept
the manager invitation and fill the profile in — hours, phone, the website
https://[domain], the categories that are true, their own photos. Search
Console is ours: the owner adds https://[domain]/ as a property and leaves the
HTML tag Google gives in `03 - CLIENTS/<slug>/notes/search-console.txt`
(`notes/` is never published); the next daily run (MISSION step 6, "Search
Console tags") puts it in the page's `<head>`, writes `03 -
CLIENTS/<slug>/sitemap.xml` listing https://[domain]/, redeploys
(`launch_site.py --deploy`), and the 🔥 line becomes "press Verify, then submit
sitemap.xml". A DNS TXT record is the other way, only where we have delegate
access. The promise is "verified on Google Maps and submitted to Google
Search" — never a ranking, a position or a number of calls. The profile
carries their business name as it is in the real world (no keywords added to
it), no fake, bought or swapped reviews and never a review from us, and their
own address or service area — never the owner's address (the P.O. Box) on a
client's profile.

Rules: the domain stays in THEIR name, always. Never nameservers (their email
dies), never an existing MX/TXT record, never a registrar password. New
records only: the site's two (A @, CNAME www), Vercel's `_vercel` TXT when it
asks, the records their own email provider shows on a domain with no working
email, and a Search Console TXT if that is the verification used. Delegate
access and accepting a user, admin or manager invitation are the steps that
need the owner's hands (pickup file 🔥, five minutes each).

---

**They went quiet after the records email** (a `nudge_dns` row — they said
yes or paid, the site is built, and their registrar never changed). One
nudge, ever:

> Hi [name] — no rush at all, just making sure this didn't get buried. Your
> site is built and sitting ready; the only thing left is the two lines at
> [registrar] pointing [domain] at it:
>
> A · @ · [apex IP]
> CNAME · www · [www value]
>
> Happy to walk you through it — text or call 555-010-0199 and it's five
> minutes together — or if you'd rather, give me access at [registrar] and
> I'll set them myself and send you a screenshot when it's live. Whatever's
> easiest.
>
> — Your Name

No deadline, no invoice language, no new price. If nothing happens after that,
it stays theirs to pick up — a client is never chased twice, and never
quietly abandoned either: the launch goes stale in the log and the owner is told
it is a phone call, not a command.

## 6. You're live (send when `launch_site.py` prints `LIVE=`)

> Hi [name] — it's live: https://[domain] (padlock and all — have a look on
> your phone). [One real sentence about it: "the box list is front and center
> and the sign-up button works on a thumb."]
>
> [Pay when it's live:] Now that you've seen it working, here's the link for
> the $[price] whenever you're ready — it's the only payment: [Stripe link].
> [Old order — a new domain or email we set up, over the cap, or they paid
> first: And here's the link for the second half whenever you're ready —
> [Stripe balance link].] [Paid in full up front: no link.]
> If you spot anything you'd like changed, just reply and I'll fold it in —
> one round of changes is included. [If monthly care was agreed: I'll send the
> $[care]/month care link separately — §7.]
>
> Thanks for trusting me with this, [name]. Tell the [CSA members / regulars]
> to have a look.
>
> — Your Name

The link is minted FIRST, so the note never goes out without a way to pay:
under pay when it's live `python3 agents/prepare_payment.py --amount <quoted>
--client "<name>" --slug <slug> --stage full --after-live --description
"One-page website — live on your domain"` (it refuses until `launch_site.py`
has seen `LIVE=`); in the old order — every client who needed a domain or a
new business email, too — `--stage balance` at half the price. Then
`launch_site.py --mark <slug> announced`, pipeline `LIVE 🎉 — awaiting
payment` (or `LIVE 🎉` when paid), `thread.md`. The review ask comes by itself
14 days later (`ask_review`, below) — no pickup-file note for it.

**Monthly care is §7 — a separate note, after the site is live and their
change round is done.** Never fold a recurring charge into the launch email.

**The payment nudge** (a `nudge_payment` row: the pay-when-live link is unpaid
after `closing.balance_nudge_days`; or `nudge_balance`: the old order's second
half). One nudge, ever. No new price, no deadline, no invoice language:

> Hi [name] — hope [the site / the new page] is doing its job. No rush at all,
> just floating [the payment / the second half] back up in case it got
> buried: [same link]. Anything you'd like changed while I'm in there, just
> say the word.

Then `check_payments.py --mark <link_id> nipbiz`. A pay-when-live link that is
still unpaid gets the one notice below, when its day comes, from the machine;
a balance (old order) still unpaid after its nudge goes in the pickup file for
the owner — a second chase from a machine is worse than the money is worth.

**After shipping a change round** (they asked for tweaks, the tweaks are live)
the payment link goes at the END of the email that delivers the work, never in
the one that promises it:

> …all three changes are live now, have a look when you get a minute.
>
> And whenever you're ready, here's the link: [same link]. No rush.

That email counts as their one nudge — mark it `nipbiz`.

**The one notice** (an `unpaid_notice` row: nothing paid
`closing.unpaid_notice_days` after the pay-when-live link). One email, ever,
said kindly — no threats, no "final notice", no fee, no new price. It gives the
date (the row's `release_on`) and, from the row's `old_records_lines`, the
records that bring their old site back:

> Hi [name] — I hope [domain] has been doing its job. I haven't seen the
> payment for the site come through, so I wanted to be clear about where
> things stand, with no pressure either way.
>
> If you'd like to keep it, the link is all it takes: [same link]. The site
> stays up on [domain] until [release_on].
>
> If you'd rather not go ahead, that's completely fine. On [release_on] I'll
> take it off my hosting, and changing these back at [registrar] brings your
> old site back:
>
> A @ [old value]
> [CNAME or A] www [old value]
>
> Either way, thank you for giving it a try. If you'd like to talk it over,
> text or call 555-010-0199.
>
> — Your Name

An `old_records_note` on the row means part or all of the old records is not
on file: say so plainly ("I don't have your old www record — the company that
hosted the old site will"), never invent a value. A client who had no site
before gets the date and the link, without the records paragraph. Mark it in
the same run, right after `SENT`: `check_payments.py --mark <link_id>
noticed` (it records the release date).

**Release day** (a `release_due` row: the notice's date has come, nothing
paid, no word from them since). No email — the notice said everything.
`python3 agents/launch_site.py --release <slug>` → `RELEASED=<domain>`, then
`python3 agents/check_payments.py --mark <link_id> released`; pipeline
`Released — unpaid <date>`, and the run report says so. `RELEASE_FAILED=` or
`REFUSED` → never mark; the tool retries or holds it, and it goes in the
pickup file under ⚠️. If they write back before the date, answer them — a
reply is a person to talk to, and the tool holds the release for the owner. A
payment that arrives after a release is reported by `check_payments.py`;
`launch_site.py --deploy --domain` puts the site back.

**The review, referral and kind-words ask** (an `ask_review` row from
`launch_site.py --pending`: ONCE, 14 days after the you're-live note, a paying
client only, never within 14 days of their last payment — the tool never
offers it to someone opted out, held, or waiting on an answer from us):

> Hi [name] — [opener from the row's `days_since_live`]. How is it going?
> Anything you'd like changed, just say.
>
> [Only when the row's `review_line` is true:] If it's been good for you, a
> short Google review would mean a lot to a one-person shop: [review_url]
>
> And if you know another business owner who could use the same, I'd be glad
> of the introduction.
>
> May I quote you on my site — first name and business, or no name at all? A
> one-word no is fine.
>
> — Your Name

The opener says the true time: under 21 days "it's been a couple of weeks
since [domain] went live"; otherwise "[domain] has been live since [month of
`since`]" (Hollis went live in September — never "a couple of weeks" to her).
While `agency_site.google_review_url` is empty the review sentence is left
out entirely — never a made-up link. It never rides in on a thank-you for a
payment (the tool holds it for 14 days after one); if the same run owes them
an answer, the ask goes in that one email and is marked asked — never two
emails to one client in a run. Then `launch_site.py --mark <slug>
review_asked`. A yes to the quote → REPLY_MISSION "Kind words". An
introduction they make is answered with thanks; the business they name is a
prospect like any other (MISSION step 2, every rail).

**The www variant** (a `nudge_www` event: the bare domain is live, www is
not — they changed one row of two):
> Hi [name] — [domain] is live and looking great. One small thing: the www
> row hasn't come through yet — [registrar] still shows [value] for www.
> Change that row the same way (CNAME → cname.vercel-dns.com) and
> www.[domain] follows on its own; I'll confirm when both are in.

Then `launch_site.py --mark <slug> www_nipbiz`.

## 7. Monthly care (only when they asked for it, at the price already quoted)

$[care] a month — $99 (`closing.quote.care`) for anyone quoted since
2026-11-18, the number in their thread for anyone before (Hollis Organic
Farm: $75). Offered once, in the proposal (§3); never pitched cold, never
pushed again, and never added to a launch email. It covers exactly this:
- up to 30 minutes of edits a month (hours, prices, seasons, photos), live
  within 2 business days;
- the site and its certificate watched;
- domain renewal reminders 60 and 30 days ahead (the domain stays on their
  card — we never pay for it or hold it);
- their email records kept passing;
- their Google profile kept current.
Edits go the change-round way (edit `03 - CLIENTS/<slug>/index.html`,
`launch_site.py --deploy`, confirm it serves). Report any other item as done
only when a command or the owner did it.

The link goes out only after the site is live and their included round of
changes is done — a recurring charge on top of an unfinished job reads like a
trap.

**The round is done** when either you shipped the changes they asked for and
said so, or five business days have passed since the you're-live note with no
change list. The second half matters: a happy client who simply never writes
back would otherwise leave an agreed plan unsent forever. The daily mission
checks for this (MISSION.md step 5).

Prepare the subscription first (one per client, ever):

    python3 agents/prepare_payment.py --amount <the quoted number> \
        --client "<name>" --slug <slug> --stage care \
        --description "Monthly care — <what they get>"

Then send it as a threaded reply. Say the recurring part plainly — the number,
the word "month", and how to stop:

> Hi [name] — here's the monthly care we talked about: [Stripe link]
>
> It's $[care] a month, starting the day you sign up, and it covers [what was
> quoted — for a quote since 2026-11-18, the list above: up to 30 minutes of
> edits a month, live within two business days; the site and its certificate
> watched; reminders before your domain renews; your email records and your
> Google profile kept right]. Stripe bills the card each month — reply
> "cancel" any time and I'll stop it that day, no notice period, no fee.
>
> — Your Name

**When it is paid** `check_payments.py` hands the mission a `paid` event with
`stage: care`. That is NOT a delivery: no site work is owed. Send the welcome
note (REPLY_MISSION "Delivery", step 2), mark it handled, and log the pipeline
row as `Care plan — $[care]/mo`.

**If they ask to cancel**, do it the day they ask — that is the promise. Mint
the portal link at the moment you send it (it expires quickly):

    python3 agents/prepare_payment.py --portal --slug <slug>

> That's done — no more charges, and nothing changes about the site: it stays
> up and it stays yours, and so do your domain, your email and your Google
> listing. I'll send you the site files too, so you have them whatever
> happens. If you ever want to pick it back up, just say the word.

The files are the guarantee's last promise, and the sender carries no
attachments: pickup file 🔥 for the owner — send <client> the public files of
`03 - CLIENTS/<slug>/` (the page and its images; never `notes/`, the spec or
the thread).

No win-back pitch, no "are you sure". Cancelling cleanly is why they trusted
the plan in the first place.

---

## 8. Lists the client edits themselves (a Google Sheet they own)

The one-pager is built, not run through a CMS — on purpose, nothing can break.
But a shop whose for-sale items, used equipment, menu specials or class dates
change every week will only buy if they can change THAT list without us (Cwvuw
Gojzuj, Hillside Weaving Studio, 2026-10-26). Say yes, at the quoted price,
when it is **up to two lists on the one-pager**; more lists, or editable prose,
is a multi-page quote (`closing.price_tiers`). Build it; never ask the owner.

**What you promise, in their words:** one Google spreadsheet they own, one row
per item (name, price, a line of description, a photo), add a row when
something comes in, delete it when it sells, the site updates itself within a
few minutes, no login to the website, nothing in the sheet can break the
design. You pre-fill it with their current items and send a one-page how-to.

**How it works (build it exactly like this, then test it with a sheet of ours):**

1. Make the sheet from a Google account of ours, share it with their Google
   address as editor, then transfer ownership once they accept. Row 1 is the
   header: `name, price, description, photo` (add `sold` if they want to hide
   without deleting). File → Share → Publish to the web → the sheet, as CSV.
   Its URL is `https://docs.google.com/spreadsheets/d/e/<pub id>/pub?output=csv`
   (one tab: add `&gid=<tab id>`).
2. The page fetches that CSV on load and renders the cards; the fetch is
   CORS-open for published sheets. Bake the current rows into the HTML as a
   fallback so a fetch failure shows the last known list, never an empty one:

       <ul id="forsale" data-sheet="https://docs.google.com/spreadsheets/d/e/PUBID/pub?output=csv">…baked rows…</ul>
       <script>
       (async () => {
         for (const el of document.querySelectorAll("[data-sheet]")) {
           try {
             const r = await fetch(el.dataset.sheet + "&_=" + Date.now(), {cache: "no-store"});
             if (!r.ok) continue;
             const rows = parseCsv(await r.text());           // [[name, price, description, photo], …]
             const head = rows.shift().map(h => h.trim().toLowerCase());
             const items = rows.map(r => Object.fromEntries(head.map((h, i) => [h, (r[i] || "").trim()])))
                               .filter(it => it.name && !/^(y|yes|sold|x)$/i.test(it.sold || ""));
             if (!items.length) continue;                      // an emptied sheet keeps the baked list
             el.innerHTML = items.map(it => `<li class="item">${photo(it.photo, it.name)}<h3>${esc(it.name)}</h3>` +
               (it.price ? `<p class="price">${esc(it.price)}</p>` : "") +
               (it.description ? `<p>${esc(it.description)}</p>` : "") + `</li>`).join("");
           } catch (e) { /* keep the baked rows */ }
         }
         function parseCsv(t) { const out = [[]]; let f = "", q = false;
           for (let i = 0; i < t.length; i++) { const c = t[i];
             if (q) { if (c === '"') { if (t[i+1] === '"') { f += '"'; i++; } else q = false; } else f += c; }
             else if (c === '"') q = true; else if (c === ",") { out[out.length-1].push(f); f = ""; }
             else if (c === "\n") { out[out.length-1].push(f); f = ""; out.push([]); }
             else if (c !== "\r") f += c; }
           out[out.length-1].push(f); return out.filter(r => r.some(x => x !== "")); }
         function esc(s) { return s.replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }
         function photo(u, alt) { const m = (u || "").match(/[-\w]{25,}/); if (!u) return "";
           const src = /drive\.google\.com|docs\.google\.com/.test(u) && m ? `https://drive.google.com/thumbnail?id=${m[0]}&sz=w1200` : u;
           return `<img src="${esc(src)}" alt="${esc(alt)}" loading="lazy">`; }
       })();
       </script>

3. Photos: a Google Drive folder of theirs shared "Anyone with the link can
   view"; they paste the file's share link into the photo cell (the snippet
   turns it into a thumbnail URL that serves). A plain image URL works too.
4. Styling: the cards take the page's existing item style; the list is capped
   in height on phones with a "show all" toggle past 12 items.
5. Test before launch: a sheet of ours with three rows, one with a Drive photo,
   one quoted description with a comma; edit a row and see the page change
   (published sheets refresh within about five minutes); unpublish it and see
   the baked list survive. Only then deliver.
6. The how-to is six lines in the you're-live note: open the sheet, add a row
   (name, price, description, photo link), delete a row when it sells, give it
   five minutes, nothing else on the site changes, "reply here if a row ever
   looks wrong and I'll fix it".

Not included: a login, image upload inside the site, or editable paragraphs —
that is a different product. If they need that, quote multi-page or say no.
