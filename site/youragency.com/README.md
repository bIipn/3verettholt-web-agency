# youragency.com — your agency's own site

A single static page (`index.html`) and `vercel.json`. Rename this folder to your
own domain and set `agency_site.domain` in `agents/config.yaml` to match.

Edit the placeholders: your name, email, phone, postal address and prices (keep
them the same as `closing.quote` in the config, so the site and the quotes agree).
Use only your own photos and screenshots of sites you built, with each client's
permission.

It redeploys itself: after every pull, `agents/deploy/run_mission.sh` runs
`agents/deploy/site_autodeploy.sh`, which deploys whenever the committed `site/`
changed, and counts the deploy done only when the domain serves every file byte
for byte. By hand, from the server:

    bash agents/deploy/deploy_site.sh          # deploy, then check the domain
    bash agents/deploy/deploy_site.sh --check  # is our page answering on the domain?

Point the domain at Vercel (`A @ 76.76.21.21`, `CNAME www cname.vercel-dns.com`)
and leave the email records (MX / SPF / DKIM / DMARC) where they are.
