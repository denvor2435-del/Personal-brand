---
description: VIRAL writes and imports the eight daily briefs (4 TOFU / 3 MOFU / 1 BOFU by default)
argument-hint: "[YYYY-MM-DD]"
---
Use the **viral** subagent to produce the full day of briefs for the date "$ARGUMENTS" (tomorrow if blank), following `.claude/agents/viral.md` (research first if `research/<date>/references.json` is empty). Write them to `content-scripts/<date>/`, run `./dnvr brief import --date <date>` until it passes, then show me the 8 titles with funnel stage and anything I need to supply. Don't approve the scripts; I do that.
