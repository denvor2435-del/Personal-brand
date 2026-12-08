---
description: OPS syncs the calendar (read-only) and gives today's briefing
argument-hint: "[YYYY-MM-DD]"
---
Use the **ops** subagent: read my Google Calendar for the next 7 days (read only), save it with `./dnvr calendar import-busy`, run `./dnvr briefing --date "$ARGUMENTS"` (blank means today), and give me the briefing with the ONE next action first. Show all times as UK | ET | CT. Don't create calendar events unless I say so.
