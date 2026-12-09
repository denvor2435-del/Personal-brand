# Market feedback notes (the primary source)

This folder is how the ICP learns. Real conversations beat every web source. **No business or owner names, ever.** Use trade + state ("HVAC, Ohio, ~8 staff").

## What to log (one file per day: `YYYY-MM-DD.md`)
Anything from: cold calls, research calls, sales calls / transcripts, inbound DMs or enquiries, booked appointments, closed deals, lost deals, and comments from owners on content.

## Template (copy per conversation, 2 minutes)
```
### [type: cold call | sales call | inbound | appointment | closed | lost]  ·  trade, state, team size
- Pays for leads/marketing now? (Angi, LSA, agency, ads, none):
- What happens when they miss a call?:
- Problem they admitted (their exact words):
- Problem they underestimate:
- Objection (exact words):
- What they already tried / wasted money on:
- Good month revenue (if said):
- Outcome + why (booked / no + reason):
- Pain point id if it matches one (see intelligence/PAIN_POINT_DATABASE.md):
```

## What happens next (VIRAL and OPS)
- **Daily (VIRAL):** read new notes. Heard on **2+ conversations** → add or update a pain point in `research/pain-points.json` with `founder_call` evidence (this can upgrade it to `verified`), and write a script about it within **24 hours**.
- Exact phrases → `intelligence/CUSTOMER_LANGUAGE.md`. New objections → `intelligence/OBJECTION_DATABASE.md`.
- **Weekly (OPS):** count by segment: conversations, appointments, closed and lost deals with reasons. Update the "Assumptions to test" table in `intelligence/ICP_MASTER.md` and note which assumptions calls confirmed or broke.
- **Monthly:** re-rank segments in `ICP_MASTER.md` by appointments and revenue.

Closed deals > lost deals > appointments > sales calls > cold calls > inbound > content performance > desk research.
