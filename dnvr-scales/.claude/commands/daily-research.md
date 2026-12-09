---
description: VIRAL researches viral short-form references and trends for a date (default tomorrow)
argument-hint: "[YYYY-MM-DD]"
---
Use the **viral** subagent to run Step 1 of `.claude/agents/viral.md` for the date "$ARGUMENTS" (tomorrow if blank): read new founder call notes in `research/call-notes/`, research owner pain points (reviews, forums, SIMA, competitors, weather pages you can actually open), update `research/pain-points.json`, run `./dnvr pains check` and `./dnvr pains render`, and update the `intelligence/` files (language, objections, ICP assumptions) with anything new. Optionally log viral format references in `research/<date>/references.json` (`./dnvr research check --date <date> --check-urls`). Report new or changed pain points, evidence levels, and sources that were blocked.
