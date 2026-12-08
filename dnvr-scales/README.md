# DNVR SCALES: AI content operations

A three-agent content system for the **DNVR SCALES** founder brand and the **DNVRLEADS** agency: it researches, scripts, edits, schedules and measures 8 short-form videos a day for owners in one configurable niche (currently US snow removal, plowing, ice management and landscaping).

```
VIRAL (strategy + scripts) ──briefs──▶ OPS (calendar, queue, reports) ◀──videos── CUT (FFmpeg editing)
        ▲                                   │
        └──── analytics/insights.json ◀─────┘   state: SQLite (data/dnvr.db), resumable
```

## Quick start (your Mac/PC)
```bash
cd Personal-brand/dnvr-scales
./dnvr init                     # folders, DB, tool check
pip install faster-whisper      # free local transcription (optional but recommended, ~0.5 GB model on first use)
cp .env.example .env            # optional credentials (see below)
./dnvr dashboard                # http://127.0.0.1:8765
```
Requires Python 3.10+ and FFmpeg (`brew install ffmpeg`). There's nothing else to install, because the CLI and dashboard only use the Python standard library.

In Claude Code (opened at the repo root or in `dnvr-scales/`): `/run-daily`, `/generate-scripts`, `/process-footage`, `/daily-briefing`, `/publish-queue`, `/review-performance`, `/change-niche`.

## Daily workflow
| # | Step | Who | Command |
|---|---|---|---|
| 1 | Calendar and last performance | OPS | `/daily-briefing` |
| 2 | Research + 8 briefs (4 TOFU / 3 MOFU / 1 BOFU) | VIRAL | `/daily-research`, `/generate-scripts` |
| 3 | Filming schedule (avoids dials, shifts, sales calls) | OPS | `./dnvr plan-filming --days 7` |
| 4 | Approve scripts, film, upload | **You** | dashboard, or name files `DNVR-YYYYMMDD-NN*.mp4` in `raw-footage/` |
| 5 | Edit → `finished-videos/` | CUT | `/process-footage` or `./dnvr watch` |
| 6 | Approve or reject | **You** | dashboard Review tab, `./dnvr approve <id>` |
| 7 | Queue | OPS | `/publish-queue` → `calendar/publishing-queue.md` |
| 8 | Metrics + leads | OPS + you | dashboard Analytics, `./dnvr lead add ...` |
| 9 | Insights → next batch | VIRAL | `./dnvr analyse` (automatic in run-daily) |

`./dnvr run-daily` runs or resumes all 9 steps. Human steps show as WAITING and are never marked done for you.

## Commands
| Task | Command |
|---|---|
| Daily research | `/daily-research [date]` |
| Generate 8 scripts | `/generate-scripts [date]` → `./dnvr brief import --date <d>` validates them |
| Process raw footage | `./dnvr process` (all) · `./dnvr process <id>` · `./dnvr watch` |
| Daily briefing | `./dnvr briefing` · `/daily-briefing` (also syncs the calendar) |
| Publishing queue (you post) | `./dnvr queue build` → `calendar/publishing-queue.md` · `./dnvr publish-due` (what's due now) · `./dnvr published <id> --url ...` |
| Review performance | `./dnvr analyse` · `./dnvr report` · `/review-performance` |
| Whole daily workflow | `./dnvr run-daily` · `/run-daily` |
| Change niche | `./dnvr niche set <slug>` · `./dnvr niche new <slug>` · `/change-niche` · dashboard Niche tab |
| Time zones | `./dnvr tz 14:00` → `Tue 08 Dec 14:00 UK \| 09:00 ET \| 08:00 CT` |

## Configuration (one place)
- `config/brand.json`: brand, offer, voice, aesthetic, funnel mix, posting times, active niche, auto-publish lock.
- `config/niches/<slug>.json`: audience, pain points (hypotheses), keyword bank, seasonality, sourced facts, offer angle, guarantee.
- `config/schedule.json`: protected dial windows, filming windows, buffers (time zones per window).
- `config/editing.json`: export spec, loudness, Instagram safe zone, Whisper model, QC limits.
- `editing-templates/*.json`: the 8 templates (talking-head, founder-documentary, screen-tutorial, website-audit, whiteboard, text-over-broll, industry-commentary, direct-response).

## Status: what works
| Area | Status |
|---|---|
| State DB, status machine, audit log, resumable workflow | ✅ Working, tested |
| Central config + niche switching (CLI, dashboard) | ✅ Working, tested |
| Brief schema + anti-fabrication validator (unverified metrics, uncited numbers, fake client results, bad URLs, 4/3/1 mix) | ✅ Working, tested |
| VIRAL / CUT / OPS subagents + 8 slash commands | ✅ Created. VIRAL hasn't been run on live research yet |
| FFmpeg pipeline: cuts, retake + filler removal, 9:16, grade, letterbox, licensed music with ducking, -14 LUFS two-pass, b-roll inserts, word-synced subtitles, hook text, CTA end card, H.264 export, QC, versioned outputs, read-only originals | ✅ Working, tested on synthetic footage and checked frame by frame |
| Transcription (faster-whisper) | ⚠️ Code ready; **not run here** (model host blocked in the build container). Install it on your machine and run one real clip |
| Footage matching by transcript similarity | ⚠️ Needs faster-whisper; filename matching works |
| Google Calendar (read via connector) → busy times → filming plan + .ics | ✅ Tested on your real calendar (read only) |
| Creating calendar events | 🔒 Off until you approve (`calendar.auto_create_events`) |
| Publishing: **you post everything yourself** (`publishing_mode: "manual"`). The system prepares a checklist queue with file, caption and UK/ET/CT time | ✅ Working, tested |
| Instagram API publisher | 💤 Dormant by your choice: code kept but never runs in manual mode |
| Instagram Insights fetch (optional, read-only stats) | ⚠️ Untested: needs credentials. Manual metric entry works without it |
| Dashboard (videos, scripts, approve/reject, upload, preview, calendar, analytics, leads, niche, references, briefing) | ✅ Working, API tested + browser screenshot |
| Headless `--with-claude` automation | ⚠️ Untested: uses your Claude plan when run |
| Remotion | ❌ Not used. FFmpeg + libass covers the templates with no Node/Chromium render step. Can be added for motion graphics later |

Run the tests: `python3 -m unittest discover -s tests -v` (20 tests, about 1 minute).

## What you need to provide
1. **Footage naming:** start each file with its video ID (`DNVR-20261210-03.mp4`), or upload it from the video's page in the dashboard.
2. **faster-whisper** on your machine: `pip install faster-whisper` (free; downloads the `small.en` model from Hugging Face the first time).
3. **Licensed music:** add tracks to `editing-assets/music/` and list each one with its licence in `licenses.json`.
4. **B-roll:** your own clips in `editing-assets/broll/`, tagged in `index.json`.
5. **Confirm schedule:** the weekday 10:00–13:30 filming window and Tuesday 17:00–20:30 in `config/schedule.json`.
6. **Publishing:** nothing to set up. After you post a video, mark it published (dashboard or `./dnvr published <id> --url <reel url>`) so its metrics and leads attach to it.
7. **Instagram stats (optional):** to pull stats automatically instead of typing them in, set up a Meta developer app with `instagram_business_basic` + `instagram_business_manage_insights`, then put `IG_ACCESS_TOKEN` and `IG_USER_ID` in `.env`.
8. **Niche facts:** any number VIRAL may say on camera goes in `config/niches/snow-removal.json` → `facts` with its source.

## Safety
Secrets only in `.env` (gitignored). The dashboard listens on 127.0.0.1 and requires the `X-DNVR-Client` header (blocks cross-site requests). Uploads can't overwrite files or escape `raw-footage/`. Leads, metrics, the calendar and media stay local (gitignored). Nothing paid is installed, and the system never publishes: you post everything yourself.

Scheduling: see `workflows/scheduling.md`.
