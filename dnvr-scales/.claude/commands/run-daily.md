---
description: Run (or resume) the whole daily workflow with all three agents
argument-hint: "[YYYY-MM-DD]"
---
Run the DNVR daily workflow for "$ARGUMENTS" (today if blank), as the orchestrator described in `CLAUDE.md`:
1. `./dnvr run-daily --date <date>` and read each step's status.
2. For each step that is WAITING or FAILED, hand it to the right subagent: calendar → **ops** (read my Google Calendar, then `./dnvr calendar import-busy`); briefs missing → **viral** (`/generate-scripts`); footage present → **cut** (`./dnvr process`); approved videos → **ops** (`./dnvr queue build`).
3. Re-run `./dnvr run-daily --date <date>` to record progress.
4. Finish with the briefing and the one thing I need to do next (approve scripts, film, upload, approve videos, or post).
Never mark a human step as done for me.
