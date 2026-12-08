# agents/tools — roster tooling the missions keep

Scripts the daily mission writes to probe or harvest a directory vein (a chamber
roster, an association member list) live here and are committed with the run,
so the next run reuses them instead of rebuilding them in `agents/state/`
(gitignored — anything there is gone from the next run's view).

Rules: one script per job, a docstring on line 2 saying how to call it, roster
URL in → site URLs (one per line) out, no secrets, no prospect emails written
here (those go to `03 - CLIENTS/pipeline.md`). `agents/sweep.py` takes the URL
list from there. The ledger of every vein worked is `03 - CLIENTS/VEINS.md`.
