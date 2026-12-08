# 03 - CLIENTS

One folder per business the agency has built for or pitched. The folder name is
the business's slug (`joes-bbq`), and it is the key every tool uses. The tools
create these folders as they work; this repository ships with none.

> **Keep this folder private.** Once the machine runs, it fills with your
> prospects' names, addresses, emails and replies. Run from a private repository.

## Inside a folder

| File | What it is |
|---|---|
| `demo.json` | The site spec: name, place, colors, sections, photos (input to `build_demo.py`) |
| `index.html` | The built site |
| `img/` | The business's own photos and logo |
| `email-1.txt` | The first email, as sent |
| `nudge-*.txt` | Follow-ups |
| `outreach.md` | What was found, queued and sent, with dates |
| `thread.md` | The conversation after they replied |
| `ready.json` | The queued send, while it waits for the day run |
| `launch.md`, `launch-email.txt` | For clients: the go-live plan and their DNS instructions |
| `care.md` | For care-plan clients: the domain renewal date and monthly checks |

## Files at this level

| File | What it is |
|---|---|
| `pipeline.md` | Every deal and its stage |
| `NEEDS-OWNER.md` | The pickup file: what only you can do, rewritten every run |
| `VEINS.md` | Which business directories have been worked, and when |
| `kind-words.md` | Client quotes, recorded only with the writer's permission |

The folder name starts with `03 - ` because the machine, the queued sends and
every document refer to it by this exact path. Don't rename it.
