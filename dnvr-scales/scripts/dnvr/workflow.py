"""Daily workflow controller. Each step's state is stored in SQLite (table `workflow`), so a
re-run resumes where it stopped. Steps that need a person end as WAITING, never faked as DONE.

  1 ops_check   2 viral_scripts   3 filming_schedule   4 footage   5 cut   6 approval
  7 scheduling  8 performance     9 feedback"""
import json
import shutil
import subprocess
from datetime import date

from . import analytics, briefing, briefs, calendar_ops, config, db, log, paths, publishing, research, tz
from .editor import ingest

L = log.get("workflow")
DONE, WAITING, FAILED, WARN = "DONE", "WAITING", "FAILED", "DONE_WITH_WARNINGS"
STEPS = ["ops_check", "viral_scripts", "filming_schedule", "footage", "cut", "approval", "scheduling", "performance", "feedback"]
LABELS = {
    "ops_check": "1. OPS checks calendar and previous performance",
    "viral_scripts": "2. VIRAL researches and writes the briefs",
    "filming_schedule": "3. OPS creates the filming schedule",
    "footage": "4. You record and upload raw footage",
    "cut": "5. CUT edits and exports",
    "approval": "6. You approve the videos",
    "scheduling": "7. OPS schedules approved content",
    "performance": "8. Performance data collected",
    "feedback": "9. VIRAL gets the insights for the next batch",
}


def _run_claude(prompt_key, **fmt):
    auto = config.automation()
    if not shutil.which(auto["claude_command"][0]):
        return False, "claude CLI not found"
    prompt = auto["prompts"][prompt_key].format(**fmt)
    try:
        p = subprocess.run([*auto["claude_command"], prompt], cwd=paths.ROOT, capture_output=True, text=True,
                           timeout=auto["claude_timeout_seconds"])
        (paths.LOGS / f"claude-{prompt_key}-{fmt.get('date', '')}.log").write_text(p.stdout + "\n--- stderr ---\n" + p.stderr)
        return p.returncode == 0, f"claude exited {p.returncode}"
    except subprocess.TimeoutExpired:
        return False, "claude timed out"


def step_ops_check(d, with_claude):
    notes = []
    age = calendar_ops.busy_age_hours()
    if (age is None or age > 20) and with_claude:
        ok, msg = _run_claude("ops_calendar", date=d.isoformat())
        notes.append(f"OPS calendar refresh via Claude: {msg}")
        age = calendar_ops.busy_age_hours()
    if age is None or age > config.schedule()["calendar"]["max_busy_age_hours"]:
        import os
        if os.environ.get("GOOGLE_CALENDAR_ICS_URL"):
            try:
                calendar_ops.sync_ics()
                notes.append("calendar synced from iCal URL")
            except Exception as e:
                notes.append(f"iCal sync failed: {e}")
        else:
            notes.append("calendar not synced (ask OPS: /daily-briefing, or set GOOGLE_CALENDAR_ICS_URL)")
    ins = analytics.analyse()
    notes.append(f"analysed {len([v for v in ins['videos'] if v['has_metrics']])} video(s) with metrics")
    status = DONE if calendar_ops.busy_age_hours() is not None and calendar_ops.busy_age_hours() < 24 else WARN
    return status, "; ".join(notes)


def step_viral_scripts(d, with_claude):
    per_day = config.brand()["posting"]["videos_per_day"]
    with db.tx() as con:
        n = con.execute("SELECT COUNT(*) n FROM videos WHERE date=?", (d.isoformat(),)).fetchone()["n"]
    if n >= per_day:
        return DONE, f"{n} briefs in the DB"
    files = briefs.load_day(d.isoformat())
    if len(files) >= per_day:
        rep = briefs.import_day(d.isoformat())
        if rep["errors"] or rep["day_errors"]:
            return FAILED, f"briefs found but invalid: {json.dumps({'errors': rep['errors'], 'day': rep['day_errors']})[:800]}"
        return DONE, f"imported {len(rep['imported'])} briefs"
    if with_claude:
        research.init_day(d.isoformat())
        ok, msg = _run_claude("viral", date=d.isoformat(), count=per_day)
        with db.tx() as con:
            n = con.execute("SELECT COUNT(*) n FROM videos WHERE date=?", (d.isoformat(),)).fetchone()["n"]
        return (DONE, f"VIRAL produced {n} briefs ({msg})") if n >= per_day else (FAILED, f"VIRAL run incomplete: {n}/{per_day} ({msg})")
    return WAITING, f"{len(files)}/{per_day} briefs. Run /generate-scripts in Claude Code (or ./dnvr run-daily --with-claude)."


def step_filming_schedule(d, with_claude):
    plan = calendar_ops.plan_filming(d, 1)
    p = plan["plan"][0]
    if not p.get("start_utc"):
        return WARN, "no free filming slot today in preferred windows: " + "; ".join(plan["warnings"])
    return (WARN if plan["warnings"] else DONE), p["display"] + ("; " + "; ".join(plan["warnings"]) if plan["warnings"] else "")


def _counts(d):
    with db.tx() as con:
        return {r["status"]: r["n"] for r in con.execute("SELECT status, COUNT(*) n FROM videos WHERE date=? GROUP BY status", (d.isoformat(),))}


def step_footage(d, with_claude):
    ingest.scan()
    c = _counts(d)
    waiting = c.get("SCRIPTED", 0) + c.get("READY_TO_FILM", 0) + c.get("IDEA", 0)
    if waiting == 0 and sum(c.values()):
        return DONE, "all footage received"
    return WAITING, f"{waiting} video(s) still to film/upload (scripts to approve: {c.get('SCRIPTED', 0)})"


def step_cut(d, with_claude):
    done, failed = ingest.process_pending()
    c = _counts(d)
    pending = c.get("FILMED", 0) + c.get("EDITING", 0)
    msg = f"edited {len(done)} now, failed {len(failed)}"
    if failed:
        return FAILED, msg + ": " + "; ".join(f"{v}: {e[:120]}" for v, e in failed)
    if pending == 0 and not any(c.get(s, 0) for s in ("IDEA", "SCRIPTED", "READY_TO_FILM")):
        return DONE, msg
    return WAITING, msg + f"; {pending} waiting to edit, rest waiting on footage"


def step_approval(d, with_claude):
    c = _counts(d)
    before = sum(c.get(s, 0) for s in ("IDEA", "SCRIPTED", "READY_TO_FILM", "FILMED", "EDITING", "REVIEW"))
    if before == 0 and sum(c.values()):
        return DONE, "all approved"
    return WAITING, f"{c.get('REVIEW', 0)} in review (dashboard or ./dnvr approve <id>)"


def step_scheduling(d, with_claude):
    assigned = publishing.build_queue()
    due = publishing.publish_due()
    c = _counts(d)
    left = c.get("APPROVED", 0)
    msg = f"queued {len(assigned)}; publish mode {due['mode']}; due now: {len(due['due'])}"
    return (DONE if left == 0 else WAITING), msg


def step_performance(d, with_claude):
    import os
    notes = []
    if os.environ.get("IG_ACCESS_TOKEN") and os.environ.get("IG_USER_ID"):
        try:
            n, errs = analytics.fetch_instagram()
            notes.append(f"fetched Insights for {n} video(s)" + (f"; errors: {errs[:2]}" if errs else ""))
        except Exception as e:
            notes.append(f"Insights fetch failed: {e}")
    else:
        notes.append("no Instagram API credentials: log metrics manually (dashboard or ./dnvr metrics add)")
    analytics.analyse()
    return WARN, "; ".join(notes)


def step_feedback(d, with_claude):
    ins = analytics.analyse()
    return DONE, "analytics/insights.json updated: " + " | ".join(ins["recommendations"][:2])


FUNCS = {s: globals()[f"step_{s}"] for s in STEPS}


def get_state(d):
    with db.tx() as con:
        return {r["step"]: dict(r) for r in con.execute("SELECT * FROM workflow WHERE date=?", (d.isoformat(),))}


def _save(d, step, status, detail, attempts):
    with db.tx() as con:
        con.execute("INSERT INTO workflow(date, step, status, attempts, updated_at, detail) VALUES (?,?,?,?,?,?) "
                    "ON CONFLICT(date, step) DO UPDATE SET status=excluded.status, attempts=excluded.attempts, "
                    "updated_at=excluded.updated_at, detail=excluded.detail",
                    (d.isoformat(), step, status, attempts, db.now(), detail))


def run(d: date, with_claude=False, only=None):
    max_attempts = config.automation()["step_max_attempts"]
    state = get_state(d)
    results = []
    for step in STEPS:
        if only and step != only:
            continue
        st = state.get(step, {})
        if st.get("status") in (DONE, WARN) and step not in ("performance", "feedback", "scheduling") and not only:
            results.append((step, st["status"], st.get("detail", "") + " (already done)"))
            continue
        attempts = (st.get("attempts") or 0) + 1
        if st.get("status") == FAILED and attempts > max_attempts:
            results.append((step, FAILED, f"retry limit ({max_attempts}) reached: fix and run ./dnvr workflow reset {step}"))
            break
        try:
            status, detail = FUNCS[step](d, with_claude)
        except Exception as e:
            L.exception("step %s failed", step)
            status, detail = FAILED, f"{type(e).__name__}: {e}"
        _save(d, step, status, detail, attempts if status == FAILED else 0)
        results.append((step, status, detail))
        if status in (FAILED,):
            break
        # human-gated steps don't stop later steps that can still make progress on older videos
    out, text = briefing.build(d)
    return results, out


def reset(d, step=None):
    with db.tx() as con:
        if step:
            con.execute("DELETE FROM workflow WHERE date=? AND step=?", (d.isoformat(), step))
        else:
            con.execute("DELETE FROM workflow WHERE date=?", (d.isoformat(),))
