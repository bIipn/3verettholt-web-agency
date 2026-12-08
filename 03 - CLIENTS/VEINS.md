# 🧭 VEINS — every directory the agency has worked

The pickup file is rewritten every run; this file is not. One row per vein (a
business directory, chamber roster, farm list or similar): add it the moment a
roster is opened, update it when it is closed. Never re-sweep a roster listed
here as exhausted; a roster that "parses to 0" wants a different URL pattern,
not a second identical pass. Rotate regions so no area is worked too often
(MISSION.md step 2). Tooling that probes or harvests rosters lives in
`agents/tools/` (committed), never in `agents/state/`.

Columns: **Opened · State · Vein · How found · Sites · Qualified · Verdict**.

| Opened | State | Vein | How found | Sites | Qualified | Verdict |
|---|---|---|---|---|---|---|
