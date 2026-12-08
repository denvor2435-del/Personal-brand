# Scheduled automation (Phase 7)

All times below are **UK local** (set your machine to Europe/London). Cron uses the machine's clock, so DST is handled for you.

## Option A: cron on your Mac/Linux machine (free)
`crontab -e`, then paste (change the path):

```cron
DNVR=/path/to/Personal-brand/dnvr-scales
# 07:05 daily: run/resume the workflow (no AI calls; marks human steps WAITING) and write the briefing
5 7 * * *    cd $DNVR && ./dnvr run-daily >> logs/cron.log 2>&1
# Every 15 min: process new footage, then publish due posts (auto mode) or list them (manual mode)
*/15 * * * * cd $DNVR && ./dnvr process >> logs/cron.log 2>&1 && ./dnvr publish-due >> logs/cron.log 2>&1
# Sunday 18:10: weekly report
10 18 * * 0  cd $DNVR && ./dnvr report >> logs/cron.log 2>&1
```

Optional, AI-generated scripts every evening for tomorrow. This uses your Claude plan's usage, so turn it on only if you're happy with that:
```cron
40 20 * * *  cd $DNVR && ./dnvr run-daily --date tomorrow --with-claude --step viral_scripts >> logs/cron.log 2>&1
```
Headless runs use `config/automation.json` → `claude_command`. Check `logs/claude-*.log` after the first run.

## Option B: watch the footage folder while you film
```bash
./dnvr watch          # polls raw-footage/ every 15s, edits as files land
```

## Option C: Claude Code scheduled tasks
In a Claude Code session, ask: "every weekday at 07:05 UK, run /run-daily". These run in the cloud and **can't see files on your computer**, so use them for research and scripts (committed to git), not for editing.

## End-to-end test
`python3 -m unittest discover -s tests -v` runs the whole pipeline in a temp folder: briefs → approval → synthetic footage → edit → QC → approve → queue → publish (manual) → metrics → leads → analytics → report → dashboard API.
