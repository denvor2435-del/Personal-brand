---
description: VIRAL researches viral short-form references and trends for a date (default tomorrow)
argument-hint: "[YYYY-MM-DD]"
---
Use the **viral** subagent to run Step 0 and Step 1 of `.claude/agents/viral.md` for the date "$ARGUMENTS" (tomorrow if blank): research real high-performing Reels/TikToks/Shorts for the active niche (`./dnvr config`), log every query and reference in `research/<date>/references.json`, then run `./dnvr research check --date <date> --check-urls` and fix every error. Report the best 8 references, which metrics are verified, and the trends worth using.
