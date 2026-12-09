---
description: VIRAL writes next week's 40 scripts (Mon-Fri x 8, schema 3) and the recording, editing and publishing packs
argument-hint: "[any date in the target week; default next week]"
---
Use the **viral** subagent to run the weekly engine in `.claude/agents/viral.md` ("Weekly engine") for the week containing "$ARGUMENTS" (next Monday if blank): research and update the ICP and pain point database, check `analytics/insights.json` and the call notes, run `./dnvr week plan --start <monday>`, search the archive before writing hooks, write all 40 schema-3 briefs to `content-scripts/<date>/`, and run `./dnvr week import --start <monday>` until it passes with zero errors. Then show me: the recording plan, a 40-row table (day, slot, ET time, funnel, trade, format, pillar, hook, QC), anything I must set up first (`requires`), and the path to `content-scripts/week-<monday>/WEEK-PACK.md`. Don't approve the scripts; I do that.
