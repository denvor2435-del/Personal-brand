"""Daily briefing: today's eight videos, filming slot, protected windows, deadlines, backlog, flags."""
import json
from datetime import date, timedelta

from . import calendar_ops, config, db, paths, tz


def backlog_days(con, from_date: date):
    per_day = config.brand()["posting"]["videos_per_day"]
    rows = con.execute("SELECT date, COUNT(*) n FROM videos WHERE date >= ? AND status NOT IN ('PUBLISHED','ANALYSED') GROUP BY date",
                       (from_date.isoformat(),)).fetchall()
    have = {r["date"]: r["n"] for r in rows}
    days, d = 0, from_date
    while have.get(d.isoformat(), 0) >= per_day:
        days += 1
        d += timedelta(days=1)
    return days


def build(d: date = None):
    d = d or tz.now_utc().astimezone(tz.UK).date()
    b = config.full()
    lines = [f"# Daily briefing · {d.strftime('%A %d %B %Y')}", "",
             f"**Niche:** {b['niche']['name']} · **Mix:** " + " / ".join(f"{n} {k}" for k, n in b["funnel_distribution"].items()), ""]
    if tz.dst_mismatch(d):
        lines += [f"> ⚠️ Clocks out of step this week: UK is {tz.uk_us_gap_hours(d):.0f}h ahead of ET (normally 5h).", ""]
    lines += ["## Protected (no content work)"]
    prot = [p for p in calendar_ops.protected(d, 1) if p["start"].astimezone(tz.UK).date() == d]
    lines += [f"- {p['name']}: {tz.fmt3(p['start'])} → {p['end'].astimezone(tz.UK).strftime('%H:%M')} UK" for p in sorted(prot, key=lambda x: x["start"])] or ["- none"]
    plan = calendar_ops.plan_filming(d, 1)
    lines += ["", "## Filming"]
    for p in plan["plan"]:
        lines.append(f"- {p.get('display') or p.get('note')}")
    lines += [f"- ⚠️ {w}" for w in plan["warnings"]]
    with db.tx() as con:
        vids = con.execute("SELECT * FROM videos WHERE date=? ORDER BY slot", (d.isoformat(),)).fetchall()
        lines += ["", f"## Today's videos ({len(vids)}/{b['posting']['videos_per_day']})"]
        if not vids:
            lines.append("- None yet. Next: run VIRAL (`/generate-scripts`).")
        for v in vids:
            lines.append(f"- `{v['id']}` {v['funnel']} · **{v['status']}** · {v['title']}")
        sched = con.execute("SELECT * FROM videos WHERE status='SCHEDULED' ORDER BY scheduled_at LIMIT 10").fetchall()
        lines += ["", "## Publishing deadlines"]
        lines += [f"- {tz.fmt3(tz.parse_iso(r['scheduled_at']))} · `{r['id']}` {r['title']}" for r in sched] or ["- nothing scheduled"]
        counts = {r["status"]: r["n"] for r in con.execute("SELECT status, COUNT(*) n FROM videos GROUP BY status")}
        lines += ["", "## Pipeline", "- " + " → ".join(f"{s} {counts.get(s, 0)}" for s in db.STATUSES),
                  f"- Backlog: {backlog_days(con, d)} full day(s) of briefs ahead (target {b['backlog_days_target']})"]
        flags = db.open_flags(con)
        needs = [f for f in flags if f["severity"] in ("needs_human", "error")]
        lines += ["", f"## Needs you ({len(needs)})"]
        lines += [f"- [{f['severity']}] {f['video_id'] or '-'}: {f['message']}" for f in needs[:15]] or ["- nothing"]
        lead = con.execute("SELECT COUNT(*) n, SUM(qualified) q, SUM(appointment) a, SUM(client) c, SUM(revenue) r FROM leads").fetchone()
    lines += ["", "## Results so far", f"- Leads {lead['n'] or 0} · qualified {lead['q'] or 0} · appointments {lead['a'] or 0} · clients {lead['c'] or 0} · revenue ${lead['r'] or 0:,.0f}"]
    ins = paths.ANALYTICS / "insights.json"
    if ins.exists():
        recs = json.loads(ins.read_text()).get("recommendations", [])
        lines += ["", "## From the data"] + [f"- {r}" for r in recs[:3]]
    out = paths.CALENDAR / "briefings" / f"{d.isoformat()}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out, "\n".join(lines)
