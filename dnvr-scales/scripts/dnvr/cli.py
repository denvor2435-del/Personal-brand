"""./dnvr command-line interface. Run ./dnvr --help."""
import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config, db, paths, tz

config.load_env()


def _date(s):
    if s in (None, "", "today"):
        return tz.now_utc().astimezone(tz.UK).date()
    if s == "tomorrow":
        return tz.now_utc().astimezone(tz.UK).date() + timedelta(days=1)
    return date.fromisoformat(s)


def p(obj):
    print(json.dumps(obj, indent=2, default=str, ensure_ascii=False) if not isinstance(obj, str) else obj)


def cmd_init(a):
    for d in (paths.RESEARCH, paths.SCRIPTS_OUT, paths.RAW, paths.FINISHED, paths.APPROVED, paths.PUBLISHED,
              paths.ANALYTICS, paths.CALENDAR, paths.LOGS, paths.DATA, paths.WORK):
        d.mkdir(parents=True, exist_ok=True)
    with db.tx():
        pass
    from .editor import ff, transcribe
    import shutil
    checks = {"ffmpeg": bool(shutil.which("ffmpeg")), "ffprobe": bool(shutil.which("ffprobe")),
              "faster_whisper": transcribe.available(), "claude_cli": bool(shutil.which("claude")),
              ".env": (paths.ROOT / ".env").exists()}
    p({"db": paths.rel(paths.DB_PATH), "checks": checks, "niche": config.brand()["active_niche"]})


def cmd_status(a):
    d = _date(a.date)
    with db.tx() as con:
        rows = con.execute("SELECT id, funnel, status, title FROM videos WHERE date=? ORDER BY slot", (d.isoformat(),)).fetchall()
        counts = {r["status"]: r["n"] for r in con.execute("SELECT status, COUNT(*) n FROM videos GROUP BY status")}
        flags = db.open_flags(con)
    print(f"{d} · niche {config.brand()['active_niche']}")
    for r in rows:
        print(f"  {r['id']}  {r['funnel']:<4}  {r['status']:<13}  {r['title']}")
    if not rows:
        print("  (no videos for this date)")
    print("All: " + " · ".join(f"{s} {counts.get(s, 0)}" for s in db.STATUSES))
    print(f"Open flags: {len(flags)}" + ("" if not flags else " (./dnvr flags)"))


def cmd_flags(a):
    with db.tx() as con:
        if a.resolve:
            con.execute("UPDATE flags SET resolved=1 WHERE id=?", (a.resolve,))
            return print(f"resolved flag {a.resolve}")
        for f in db.open_flags(con, a.video):
            print(f"#{f['id']} [{f['severity']}] {f['video_id'] or '-'} {f['kind']}: {f['message']}")


def cmd_niche(a):
    if a.action == "show":
        p(config.full()["niche"])
    elif a.action == "list":
        act = config.brand()["active_niche"]
        for s in config.list_niches():
            print(("* " if s == act else "  ") + s)
    elif a.action == "set":
        old, new = config.set_niche(a.slug)
        print(f"Active niche: {old} -> {new}. Every agent reads config/brand.json, so the next batch uses it. "
              f"Check config/niches/{new}.json has pain points, keywords and facts.")
    elif a.action == "new":
        f = config.new_niche(a.slug, a.name, a.short_name, a.who)
        print(f"Created {paths.rel(f)}. Fill it in, then ./dnvr niche set {a.slug}")


def cmd_config(a):
    p(config.full())


def cmd_research(a):
    from . import research
    d = _date(a.date).isoformat()
    if a.action == "init":
        print(paths.rel(research.init_day(d)))
    else:
        r = research.check_day(d, check_urls=a.check_urls)
        p(r)
        sys.exit(0 if r["ok"] else 1)


def cmd_brief(a):
    from . import briefs
    if a.action == "import":
        r = briefs.import_day(_date(a.date).isoformat(), partial=a.partial)
        p(r)
        sys.exit(0 if not (r["errors"] or r["day_errors"]) else 1)
    elif a.action == "validate":
        br = json.loads(Path(a.file).read_text())
        e, w = briefs.validate(br)
        p({"errors": e, "warnings": w})
        sys.exit(1 if e else 0)
    elif a.action == "show":
        with db.tx() as con:
            p(db.brief_of(db.get_video(con, a.id)))
    elif a.action == "example":
        print((paths.ROOT / "workflows" / "brief-example.json").read_text())


def cmd_approve_script(a):
    from . import publishing
    for vid in a.ids:
        publishing.approve_script(vid, note=a.note or "")
        print(f"{vid}: READY_TO_FILM")


def cmd_reject_script(a):
    from . import publishing
    publishing.reject_script(a.id, a.note)
    print(f"{a.id}: back to IDEA")


def cmd_footage(a):
    from .editor import ingest
    if a.action == "scan":
        for rp, vid, m in ingest.scan():
            print(f"{rp} -> {vid or 'UNMATCHED'} ({m})")
    elif a.action == "list":
        with db.tx() as con:
            for r in con.execute("SELECT * FROM footage ORDER BY discovered_at"):
                print(f"{r['path']}  {r['video_id'] or 'UNMATCHED'}  {r['status']}  {r['match_method']}  attempts={r['attempts']}")
    elif a.action == "rematch":
        with db.tx() as con:
            n = con.execute("DELETE FROM footage WHERE status='unmatched'").rowcount
        print(f"cleared {n} unmatched file(s); run ./dnvr footage scan")


def cmd_process(a):
    from .editor import ingest
    if a.id:
        edl = ingest.process(a.id)
        p({"output": edl["output"], "qc": edl["qc"], "flags": edl["flags"]})
    else:
        ingest.scan()
        done, failed = ingest.process_pending()
        for e in done:
            print(f"{e['video_id']} -> {e['output']} (QC {e['qc']['status']})")
        for v, e in failed:
            print(f"FAILED {v}: {e}")
        if not done and not failed:
            print("Nothing to edit (no FILMED videos with footage).")


def cmd_watch(a):
    from .editor import ingest
    try:
        ingest.watch(a.poll, once=a.once)
    except KeyboardInterrupt:
        print("stopped")


def cmd_qc(a):
    from .editor import qc
    p(qc.check(Path(a.file)))


def cmd_approve(a):
    from . import publishing
    for vid in a.ids:
        publishing.approve_video(vid, note=a.note or "")
        print(f"{vid}: APPROVED (copied to approved-videos/)")


def cmd_reject(a):
    from . import publishing
    publishing.reject_video(a.id, a.note, a.action)
    print(f"{a.id}: rejected ({a.action})")


def cmd_plan_filming(a):
    from . import calendar_ops
    p(calendar_ops.plan_filming(_date(a.date), a.days))


def cmd_calendar(a):
    from . import calendar_ops
    if a.action == "sync-ics":
        r = calendar_ops.sync_ics()
        print(f"{len(r['events'])} events saved to {paths.rel(calendar_ops.busy_file())}" + (f" · {r['warning']}" if r.get("warning") else ""))
    elif a.action == "import-busy":
        data = json.loads(Path(a.file).read_text()) if a.file != "-" else json.load(sys.stdin)
        evs = data["events"] if isinstance(data, dict) else data
        r = calendar_ops.save_busy(evs, a.source)
        print(f"{len(r['events'])} busy blocks saved ({a.source})")
    elif a.action == "protected":
        d = _date(a.date)
        for x in calendar_ops.protected(d, a.days):
            if d <= x["start"].astimezone(tz.UK).date() < d + timedelta(days=a.days):
                print(f"{x['name']}: {tz.fmt3(x['start'])} -> {x['end'].astimezone(tz.UK).strftime('%H:%M')} UK")


def cmd_queue(a):
    from . import publishing
    if a.action == "build":
        ids = publishing.build_queue(days=a.days)
        print(f"scheduled {len(ids)}: {', '.join(ids) or '-'}; see calendar/publishing-queue.md")
    else:
        for it in publishing.write_queue_files():
            print(f"{it['when']}  {it['video_id']}  {it['title']}")


def cmd_publish_due(a):
    from . import publishing
    p(publishing.publish_due())


def cmd_published(a):
    from . import publishing
    publishing.mark_published(a.id, url=a.url)
    print(f"{a.id}: PUBLISHED (file moved to published-videos/)")


def cmd_metrics(a):
    from . import analytics
    if a.action == "add":
        vals = {k: getattr(a, k) for k in db.METRIC_FIELDS}
        analytics.add_metrics(a.id, a.platform, "manual", **vals)
        print("saved")
    elif a.action == "import":
        print(f"imported {analytics.import_csv(a.file)} rows")
    elif a.action == "fetch":
        n, errs = analytics.fetch_instagram()
        print(f"fetched {n}; errors: {errs}")


def cmd_lead(a):
    from . import analytics
    if a.action == "add":
        i = analytics.add_lead(a.video, a.platform, a.ref or "", a.qualified, a.appointment, a.client, a.revenue, a.notes or "")
        print(f"lead #{i} saved")
    elif a.action == "update":
        f = {k: getattr(a, k) for k in ("qualified", "appointment", "client") if getattr(a, k)}
        if a.revenue:
            f["revenue"] = a.revenue
        analytics.update_lead(a.lead_id, **{k: int(v) if isinstance(v, bool) else v for k, v in f.items()})
        print("updated")
    else:
        with db.tx() as con:
            for r in con.execute("SELECT * FROM leads ORDER BY id DESC LIMIT 50"):
                print(f"#{r['id']} {r['created_at'][:10]} video={r['video_id']} q={r['qualified']} appt={r['appointment']} client={r['client']} ${r['revenue']:,.0f} {r['ref']}")


def cmd_analyse(a):
    from . import analytics
    r = analytics.analyse()
    p({"totals": r["totals"], "recommendations": r["recommendations"], "by_funnel": r["by_funnel"]})


def cmd_report(a):
    from . import analytics
    print(paths.rel(analytics.weekly_report(_date(a.date))))


def cmd_briefing(a):
    from . import briefing
    out, text = briefing.build(_date(a.date))
    print(text)
    print(f"\n(saved {paths.rel(out)})")


def cmd_run_daily(a):
    from . import workflow
    d = _date(a.date)
    results, out = workflow.run(d, with_claude=a.with_claude, only=a.step)
    for step, st, detail in results:
        print(f"[{st:<18}] {workflow.LABELS[step]}\n    {detail}")
    print(f"\nBriefing: {paths.rel(out)}")


def cmd_workflow(a):
    from . import workflow
    d = _date(a.date)
    if a.action == "reset":
        workflow.reset(d, a.step)
        print("reset")
    else:
        st = workflow.get_state(d)
        for s in workflow.STEPS:
            x = st.get(s, {})
            print(f"[{x.get('status', 'NOT RUN'):<18}] {workflow.LABELS[s]}  {x.get('detail', '')}")


def cmd_tz(a):
    d = _date(a.date)
    t = tz.local(d, a.time, a.zone)
    print(tz.fmt3(t))
    print(f"UK-ET gap {tz.uk_us_gap_hours(d):.0f}h" + (" (DST mismatch week)" if tz.dst_mismatch(d) else ""))


def cmd_pains(a):
    from . import painpoints
    if a.action == "check":
        r = painpoints.check()
        p(r)
        sys.exit(0 if r["ok"] else 1)
    if a.action == "render":
        print(painpoints.render_markdown())
        return
    for x in painpoints.ranked(a.segment):
        print(f"{painpoints.rank_score(x):>3}  {x['id']:<34} {x['service']:<22} {x.get('status', '?'):<15} {x['pain_point']}")


def cmd_pillars(a):
    from . import painpoints
    r = painpoints.pillar_report(_date(a.date))
    print(f"{r['from']} to {r['to']}: {r['videos']} videos")
    for s_, v in r["services"].items():
        print(f"  {s_:<22} {v['count']:>3}  actual {v['actual']:.0%}  target {v['target']:.0%}")
    if r["unassigned"]:
        print(f"  unassigned (old schema) {r['unassigned']}")


def cmd_week(a):
    from . import week
    d = _date(a.start)
    if a.action == "plan":
        r = week.plan(d)
        print(f"Week of {r['week_of']}: {r['videos']} videos · funnel {r['funnel_totals']} · pillars {r['pillar_targets']}")
        for day in r["days"]:
            print(f"\n{day['day']} {day['date']}")
            for s_ in day["slots"]:
                t = s_["times"]
                print(f"  {s_['slot']}. {s_['funnel']:<5} {s_['window']:<12} {t['ET']} ET | {t['CT']} CT | {t['PT']} PT | {t['UK']} UK")
        return
    if a.action == "pack":
        for x in week.write_packs(d):
            print(paths.rel(x))
        return
    r = week.import_week(d)
    p(r)
    sys.exit(0 if not r["week_errors"] and all(not v["errors"] and not v["day_errors"] for v in r["days"].values()) else 1)


def cmd_archive(a):
    from . import briefs, week
    if a.action == "build":
        print(paths.rel(week.write_archive()))
        return
    rows = briefs.search_archive(" ".join(a.query or []), limit=a.limit)
    for r in rows:
        print(f"{r['date']}  {r['id']:<20} {r['status']:<13} {r['funnel'] or '':<5} {r['segment'] or '':<20} {r['style'] or '':<22} {r['hook']}")
    print(f"{len(rows)} match(es)")


def cmd_dashboard(a):
    sys.path.insert(0, str(paths.ROOT / "dashboard"))
    import server
    server.serve(a.port)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="dnvr", description="DNVR SCALES content operations")
    sp = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        s = sp.add_parser(name, help=help_)
        s.set_defaults(fn=fn)
        return s

    add("init", cmd_init, "create folders/DB and check tools")
    s = add("status", cmd_status, "videos for a date and pipeline counts"); s.add_argument("--date")
    s = add("flags", cmd_flags, "open flags needing attention"); s.add_argument("--video"); s.add_argument("--resolve", type=int)
    s = add("niche", cmd_niche, "show/list/set/new target niche")
    s.add_argument("action", choices=["show", "list", "set", "new"]); s.add_argument("slug", nargs="?")
    s.add_argument("--name"); s.add_argument("--short-name"); s.add_argument("--who")
    add("config", cmd_config, "print full brand config with active niche")
    s = add("research", cmd_research, "init/check the day's research log")
    s.add_argument("action", choices=["init", "check"]); s.add_argument("--date"); s.add_argument("--check-urls", action="store_true")
    s = add("brief", cmd_brief, "import/validate/show briefs")
    s.add_argument("action", choices=["import", "validate", "show", "example"]); s.add_argument("target", nargs="?")
    s.add_argument("--date"); s.add_argument("--partial", action="store_true")
    s = add("approve-script", cmd_approve_script, "SCRIPTED -> READY_TO_FILM"); s.add_argument("ids", nargs="+"); s.add_argument("--note")
    s = add("reject-script", cmd_reject_script, "SCRIPTED -> IDEA"); s.add_argument("id"); s.add_argument("--note", required=True)
    s = add("footage", cmd_footage, "scan/list/rematch raw footage"); s.add_argument("action", choices=["scan", "list", "rematch"])
    s = add("process", cmd_process, "edit one video or all pending"); s.add_argument("id", nargs="?")
    s = add("watch", cmd_watch, "watch raw-footage/ and edit automatically"); s.add_argument("--poll", type=int); s.add_argument("--once", action="store_true")
    s = add("qc", cmd_qc, "run quality checks on a file"); s.add_argument("file")
    s = add("approve", cmd_approve, "REVIEW -> APPROVED"); s.add_argument("ids", nargs="+"); s.add_argument("--note")
    s = add("reject", cmd_reject, "reject an edit"); s.add_argument("id"); s.add_argument("--note", required=True)
    s.add_argument("--action", choices=["reedit", "reshoot"], default="reedit")
    s = add("plan-filming", cmd_plan_filming, "find filming slots around calendar and protected windows")
    s.add_argument("--date"); s.add_argument("--days", type=int, default=1)
    s = add("calendar", cmd_calendar, "sync-ics / import-busy / protected")
    s.add_argument("action", choices=["sync-ics", "import-busy", "protected"]); s.add_argument("file", nargs="?")
    s.add_argument("--source", default="google-calendar-connector"); s.add_argument("--date"); s.add_argument("--days", type=int, default=1)
    s = add("queue", cmd_queue, "build/show publishing queue"); s.add_argument("action", choices=["build", "show"]); s.add_argument("--days", type=int, default=7)
    add("publish-due", cmd_publish_due, "publish (auto mode) or list (manual) due posts")
    s = add("published", cmd_published, "mark a video as published"); s.add_argument("id"); s.add_argument("--url")
    s = add("metrics", cmd_metrics, "add/import/fetch performance metrics")
    s.add_argument("action", choices=["add", "import", "fetch"]); s.add_argument("id", nargs="?"); s.add_argument("--file")
    s.add_argument("--platform", default="instagram")
    for k in db.METRIC_FIELDS:
        s.add_argument(f"--{k.replace('_', '-')}", dest=k, type=float)
    s = add("lead", cmd_lead, "add/update/list leads")
    s.add_argument("action", choices=["add", "update", "list"]); s.add_argument("lead_id", nargs="?", type=int)
    s.add_argument("--video"); s.add_argument("--platform", default="instagram"); s.add_argument("--ref")
    s.add_argument("--qualified", action="store_true"); s.add_argument("--appointment", action="store_true")
    s.add_argument("--client", action="store_true"); s.add_argument("--revenue", type=float, default=0); s.add_argument("--notes")
    add("analyse", cmd_analyse, "update analytics/insights.json")
    s = add("report", cmd_report, "weekly performance report"); s.add_argument("--date")
    s = add("briefing", cmd_briefing, "daily briefing"); s.add_argument("--date")
    s = add("run-daily", cmd_run_daily, "run/resume the full daily workflow")
    s.add_argument("--date"); s.add_argument("--with-claude", action="store_true"); s.add_argument("--step")
    s = add("workflow", cmd_workflow, "workflow status/reset"); s.add_argument("action", choices=["status", "reset"])
    s.add_argument("--date"); s.add_argument("--step")
    s = add("tz", cmd_tz, "show a time in UK/ET/CT"); s.add_argument("time"); s.add_argument("--zone", default="Europe/London"); s.add_argument("--date")
    s = add("pains", cmd_pains, "pain point database: list (ranked) / check / render"); s.add_argument("action", choices=["list", "check", "render"]); s.add_argument("--segment", default=None)
    s = add("pillars", cmd_pillars, "last 7 days of briefs by service vs target mix"); s.add_argument("--date")
    s = add("week", cmd_week, "weekly engine: plan / import / pack (40 scripts Mon-Fri)")
    s.add_argument("action", choices=["plan", "import", "pack"]); s.add_argument("--start", help="any date in the week (Monday used)")
    s = add("archive", cmd_archive, "search every script ever imported / build content-scripts/ARCHIVE.md")
    s.add_argument("action", choices=["search", "build"]); s.add_argument("query", nargs="*"); s.add_argument("--limit", type=int, default=50)
    s = add("dashboard", cmd_dashboard, "start the local dashboard"); s.add_argument("--port", type=int, default=8765)

    a = ap.parse_args(argv)
    # map positional 'target' for brief
    if a.cmd == "brief":
        if a.action == "import":
            a.date = a.date or a.target
        elif a.action == "validate":
            a.file = a.target
        elif a.action == "show":
            a.id = a.target
    if a.cmd == "metrics" and a.action == "import":
        a.file = a.file or a.id
    try:
        a.fn(a)
    except (db.TransitionError, KeyError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
