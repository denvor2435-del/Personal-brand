# DNVR SCALES: content operations system

The multi-agent content system for **DNVR SCALES** (founder brand) and **DNVRLEADS** (B2B lead gen, dnvrleads.com). The founder is in the UK and sells to US owners in the active niche (`config/brand.json` → `active_niche`).

Run every command from this folder (`cd dnvr-scales`). The CLI is `./dnvr` (see `./dnvr --help`).

## You are the orchestrator
The main Claude Code session coordinates three subagents in `.claude/agents/`:
| Agent | Job | Hands off via |
|---|---|---|
| **viral** | research, the 8 daily briefs, iteration from analytics | `content-scripts/<date>/*.json` → `./dnvr brief import` → SCRIPTED |
| **cut** | footage → finished 1080×1920 MP4s with QC | `./dnvr process` → REVIEW in `finished-videos/` |
| **ops** | calendar, filming plan, queue, briefings, reports | `calendar/`, `analytics/` |

Daily flow (`/run-daily`, or `./dnvr run-daily`, which is resumable with state in `data/dnvr.db`):
1. OPS checks the calendar and past performance → 2. VIRAL writes 8 briefs → 3. OPS plans filming → 4. the founder films and uploads to `raw-footage/` → 5. CUT edits → 6. the founder approves → 7. OPS queues → 8. metrics and leads collected → 9. VIRAL uses `analytics/insights.json`.

**Weekly engine (default):** every Thursday `/generate-week` has VIRAL write the next Mon-Fri's 40 schema-3 scripts (20 TOFU / 15 MOFU / 5 BOFU; pillars 14/12/6/6/2). `./dnvr week plan|import|pack --start <monday>` validates them and writes `content-scripts/week-<monday>/` (WEEK-PACK.md for the founder, CUT-EDITING.md, OPS-PUBLISHING.md). `./dnvr archive search <words>` searches every script; the importer rejects repeated hooks. BOFU offers must exist in `resources/`.

## Shared intelligence (`intelligence/`)
All three agents read these before working: `ICP_MASTER.md`, `CUSTOMER_PSYCHOLOGY.md`, `PAIN_POINT_DATABASE.md` (generated from `research/pain-points.json` by `./dnvr pains render`), `CUSTOMER_LANGUAGE.md`, `DAILY_ROUTINE.md`, `BUYING_BEHAVIOUR.md`, `OBJECTION_DATABASE.md`, `SEASONAL_INTELLIGENCE.md`, `CONTENT_STRATEGY.md` (summary of `config/content-strategy.json`), `RESEARCH_SOURCES.md`. They are a living system: market feedback in `research/call-notes/` (calls, sales calls, DMs, appointments, won/lost deals) updates them, and the founder's calls outrank desk research. Label everything **[source]** or **[hypothesis]**.

Statuses: IDEA → SCRIPTED → READY_TO_FILM → FILMED → EDITING → REVIEW → APPROVED → SCHEDULED → PUBLISHED → ANALYSED. Change them only through `./dnvr` (it enforces the order and logs every change).

## Rules (non-negotiable)
- **Never fabricate:** no invented source links, metrics, testimonials, client results or case studies. Don't report anything as done (edited, scheduled, posted, event created) without a tool result showing it.
- **Business owners are the audience**, not aspiring agency owners. Leads and revenue matter more than followers.
- **Protect cold-calling and sales windows** (`config/schedule.json`). Dials come before content.
- **Time zones:** show UK | ET | CT and use zoneinfo, never fixed offsets.
- **The founder publishes everything personally.** Never post, schedule or upload to Instagram, TikTok or YouTube. Prepare the queue (`./dnvr queue build`) and stop there.
- **Never delete or overwrite `raw-footage/`.**
- **Ask before** installing paid services, anything that costs money, or creating calendar events (unless `calendar.auto_create_events` is true).
- Secrets live only in `.env` (gitignored). Never print or commit them.
- Paid course material (Mino Lee, Launch Lab) never goes into scripts or anything public. Don't name or show prospects or clients without consent.
- The niche lives in `config/niches/`; change it with `./dnvr niche set` or `/change-niche`, never by editing prompts.

## Working vs placeholder
See README, section "Status: what works". Untested integrations (Instagram Insights fetch, faster-whisper on a real machine, the headless `--with-claude` mode) must be described as untested until they've been run.
