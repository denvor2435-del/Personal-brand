"""Performance tracking: metrics snapshots, leads, business score, insights for VIRAL and weekly reports.
Leads and revenue rank above views and followers (config/analytics.json weights)."""
import csv
import json
import os
from collections import defaultdict
from datetime import date, datetime, timedelta

from . import config, db, log, paths, tz
from .publishing import GRAPH, _creds, _req

L = log.get("analytics")


def add_metrics(vid, platform="instagram", source="manual", **vals):
    vals = {k: v for k, v in vals.items() if k in db.METRIC_FIELDS and v is not None}
    with db.tx() as con:
        db.get_video(con, vid)
        cols = ["video_id", "platform", "captured_at", "source", *vals]
        con.execute(f"INSERT INTO metrics({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                    [vid, platform, db.now(), source, *vals.values()])


def import_csv(path):
    n = 0
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            vid = row.pop("video_id", "").strip()
            if not vid:
                continue
            plat = row.pop("platform", "instagram") or "instagram"
            vals = {k: float(v) for k, v in row.items() if k in db.METRIC_FIELDS and v not in ("", None)}
            add_metrics(vid, plat, "csv", **vals)
            n += 1
    return n


def add_lead(video_id=None, platform="instagram", ref="", qualified=False, appointment=False, client=False, revenue=0.0, notes=""):
    with db.tx() as con:
        if video_id:
            db.get_video(con, video_id)
        cur = con.execute("INSERT INTO leads(created_at, video_id, platform, ref, qualified, appointment, client, revenue, notes) VALUES (?,?,?,?,?,?,?,?,?)",
                          (db.now(), video_id, platform, ref, int(qualified), int(appointment), int(client), float(revenue or 0), notes))
        return cur.lastrowid


def update_lead(lead_id, **fields):
    allowed = {"qualified", "appointment", "client", "revenue", "notes", "video_id", "ref"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if fields:
        with db.tx() as con:
            con.execute(f"UPDATE leads SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", [*fields.values(), lead_id])


def fetch_instagram():
    """Pull Insights for published Reels with a stored media id. UNTESTED without credentials."""
    tok, uid, ver = _creds()
    metrics = config.analytics_cfg()["instagram_insight_metrics"]
    with db.tx() as con:
        rows = con.execute("SELECT id, platform_ids FROM videos WHERE status IN ('PUBLISHED','ANALYSED')").fetchall()
    done, errors = 0, []
    for r in rows:
        mid = json.loads(r["platform_ids"] or "{}").get("instagram_media_id")
        if not mid:
            continue
        try:
            res = _req("GET", f"{GRAPH}/{ver}/{mid}/insights", {"metric": ",".join(metrics), "access_token": tok})
        except Exception as e:
            errors.append(f"{r['id']}: {e}")
            continue
        v = {m["name"]: (m.get("values") or [{}])[0].get("value") for m in res.get("data", [])}
        add_metrics(r["id"], "instagram", "graph_api",
                    views=v.get("views") or v.get("plays"), reach=v.get("reach"), shares=v.get("shares"), saves=v.get("saved"),
                    likes=v.get("likes"), comments=v.get("comments"), profile_visits=v.get("profile_visits"), follows=v.get("follows"),
                    avg_watch_s=(v.get("ig_reels_avg_watch_time") or 0) / 1000 or None,
                    watch_time_s=(v.get("ig_reels_video_view_total_time") or 0) / 1000 or None)
        done += 1
    return done, errors


def latest_metrics(con):
    """Most recent snapshot per video+platform, summed across platforms."""
    rows = con.execute("""SELECT m.* FROM metrics m JOIN (SELECT video_id, platform, MAX(id) mid FROM metrics GROUP BY video_id, platform) x
                          ON m.id = x.mid""").fetchall()
    out = defaultdict(lambda: defaultdict(float))
    for r in rows:
        for k in db.METRIC_FIELDS:
            if r[k] is not None:
                if k in ("avg_watch_s", "retention_pct"):
                    out[r["video_id"]][k] = max(out[r["video_id"]][k], r[k])
                else:
                    out[r["video_id"]][k] += r[k]
    return out


def lead_totals(con):
    out = defaultdict(lambda: {"qualified_dms": 0, "sales_appointments": 0, "clients": 0, "revenue": 0.0, "leads": 0})
    for r in con.execute("SELECT * FROM leads"):
        k = r["video_id"] or "_unattributed"
        o = out[k]
        o["leads"] += 1
        o["qualified_dms"] += r["qualified"]
        o["sales_appointments"] += r["appointment"]
        o["clients"] += r["client"]
        o["revenue"] += r["revenue"] or 0
    return out


def score(m, l, w):
    return round(w["revenue"] * l["revenue"] + w["clients"] * l["clients"] + w["sales_appointments"] * l["sales_appointments"]
                 + w["qualified_dms"] * l["qualified_dms"] + w["profile_visits"] * m.get("profile_visits", 0)
                 + w["saves"] * m.get("saves", 0) + w["shares"] * m.get("shares", 0) + w["follows"] * m.get("follows", 0)
                 + w["views"] * m.get("views", 0), 2)


def analyse(write=True):
    cfg = config.analytics_cfg()
    w = cfg["business_score_weights"]
    empty_leads = {"qualified_dms": 0, "sales_appointments": 0, "clients": 0, "revenue": 0.0, "leads": 0}
    with db.tx() as con:
        mets, leads = latest_metrics(con), lead_totals(con)
        vids = con.execute("SELECT * FROM videos WHERE status IN ('PUBLISHED','ANALYSED')").fetchall()
        per_video = []
        for v in vids:
            m, l = dict(mets.get(v["id"], {})), leads.get(v["id"], empty_leads)
            br = db.brief_of(v)
            per_video.append({"video_id": v["id"], "title": v["title"], "funnel": v["funnel"], "template": v["template"],
                              "service": br.get("service", "unassigned"), "awareness": br.get("awareness_level"),
                              "segment": br.get("segment", "unassigned"), "delivery_style": br.get("delivery_style", "unassigned"),
                              "hook": (br.get("hook") or {}).get("spoken"), "inspiration": (br.get("inspiration") or {}).get("url"),
                              "has_metrics": bool(m), **{k: m.get(k, 0) for k in db.METRIC_FIELDS}, **l,
                              "business_score": score(m, l, w)})
            if m and v["status"] == "PUBLISHED" and v["published_at"]:
                age = (tz.now_utc() - tz.parse_iso(v["published_at"])).total_seconds() / 3600
                if age >= cfg["analyse_after_hours"]:
                    db.transition(con, v["id"], "ANALYSED", "analytics", f"analysed after {age:.0f}h")
    groups = {}
    for key in ("funnel", "template", "service", "segment", "delivery_style"):
        agg = defaultdict(lambda: defaultdict(float))
        for p in per_video:
            if not p["has_metrics"]:
                continue
            g = agg[p[key]]
            g["videos"] += 1
            for k in ("views", "saves", "shares", "profile_visits", "follows", "qualified_dms", "sales_appointments", "clients", "revenue", "business_score"):
                g[k] += p[k]
        for g in agg.values():
            n = g["videos"]
            g["avg_business_score"] = round(g["business_score"] / n, 2)
            g["avg_views"] = round(g["views"] / n)
            g["qualified_dms_per_1k_views"] = round(1000 * g["qualified_dms"] / g["views"], 2) if g["views"] else 0
            g["save_rate_pct"] = round(100 * g["saves"] / g["views"], 2) if g["views"] else 0
        groups[key] = {k: dict(v) for k, v in sorted(agg.items(), key=lambda kv: -kv[1]["avg_business_score"])}
    ranked = sorted([p for p in per_video if p["has_metrics"]], key=lambda p: -p["business_score"])
    totals = defaultdict(float)
    for p in per_video:
        for k in ("views", "reach", "follows", "profile_visits", "saves", "shares"):
            totals[k] += p[k]
    for l in leads.values():
        for k in ("leads", "qualified_dms", "sales_appointments", "clients", "revenue"):
            totals[k] += l[k]
    recs = []
    if not ranked:
        recs.append("No performance data yet. Log metrics (./dnvr metrics add or CSV) 24-72h after each post.")
    else:
        if groups["service"]:
            best_s = next(iter(groups["service"]))
            recs.append(f"Service pillar with the best business score: {best_s}. Weight next week's pillar mix towards it if the calls agree.")
        if groups["segment"]:
            best_g = next(iter(groups["segment"]))
            recs.append(f"Segment with the best business score: {best_g}. Check it against call notes before re-ranking segments in intelligence/ICP_MASTER.md.")
        if groups["template"]:
            best = next(iter(groups["template"]))
            recs.append(f"Best format by business score: {best}. Make more of it in the next batch.")
        top = ranked[0]
        recs.append(f"Top video: {top['video_id']} ('{top['title']}'). Reuse its hook structure: \"{top['hook']}\".")
        if len(ranked) >= 6:
            low = ranked[-1]
            recs.append(f"Lowest: {low['video_id']} ('{low['title']}'). Don't repeat that angle without a new hook.")
        if totals["views"] and not totals["qualified_dms"]:
            recs.append("Views but no qualified DMs: strengthen MOFU/BOFU CTAs and make sure DMs are being logged as leads.")
    out = {"generated_at": db.now(), "totals": dict(totals), "by_funnel": groups["funnel"], "by_template": groups["template"], "by_service": groups["service"], "by_segment": groups["segment"], "by_delivery_style": groups["delivery_style"],
           "top": ranked[:5], "bottom": ranked[-5:][::-1] if len(ranked) > 5 else [], "videos": per_video,
           "recommendations": recs, "unattributed_leads": leads.get("_unattributed", empty_leads)}
    if write:
        paths.ANALYTICS.mkdir(exist_ok=True)
        (paths.ANALYTICS / "insights.json").write_text(json.dumps(out, indent=2, default=str) + "\n")
    return out


def weekly_report(end: date = None):
    end = end or tz.now_utc().astimezone(tz.UK).date()
    start = end - timedelta(days=6)
    ins = analyse()
    t = ins["totals"]
    with db.tx() as con:
        made = con.execute("SELECT status, COUNT(*) n FROM videos WHERE date BETWEEN ? AND ? GROUP BY status",
                           (start.isoformat(), end.isoformat())).fetchall()
        pub = con.execute("SELECT COUNT(*) n FROM videos WHERE published_at >= ?", (start.isoformat(),)).fetchone()["n"]
        wl = con.execute("SELECT SUM(qualified) q, SUM(appointment) a, SUM(client) c, SUM(revenue) r, COUNT(*) n FROM leads WHERE created_at >= ?",
                         (start.isoformat(),)).fetchone()
    iso = end.isocalendar()
    lines = [f"# Weekly report: {start} to {end} (week {iso.year}-W{iso.week:02d})", "",
             "## Business results (this week)",
             f"- Leads logged: {wl['n'] or 0} · Qualified B2B DMs: {wl['q'] or 0} · Sales appointments: {wl['a'] or 0} · Clients: {wl['c'] or 0} · Revenue: ${wl['r'] or 0:,.0f}",
             "", "## Production",
             f"- Published this week: {pub} (target {7 * config.brand()['posting']['videos_per_day']})",
             "- Pipeline for briefs dated this week: " + (", ".join(f"{r['status']} {r['n']}" for r in made) or "none"),
             "", "## Audience (all-time, latest snapshots)",
             f"- Views {t.get('views', 0):,.0f} · Reach {t.get('reach', 0):,.0f} · Follows {t.get('follows', 0):,.0f} · Profile visits {t.get('profile_visits', 0):,.0f} · Saves {t.get('saves', 0):,.0f} · Shares {t.get('shares', 0):,.0f}",
             "", "## By funnel stage"]
    for k, g in ins["by_funnel"].items():
        lines.append(f"- {k}: {g['videos']:.0f} videos, avg views {g['avg_views']:,}, qualified DMs/1k views {g['qualified_dms_per_1k_views']}, avg score {g['avg_business_score']}")
    lines += ["", "## Top videos (business score)"]
    for p in ins["top"]:
        lines.append(f"- {p['video_id']} {p['title']} · score {p['business_score']} · views {p['views']:,.0f} · qualified DMs {p['qualified_dms']}")
    lines += ["", "## Recommendations for VIRAL"] + [f"- {r}" for r in ins["recommendations"]]
    paths.ANALYTICS.joinpath("reports").mkdir(parents=True, exist_ok=True)
    f = paths.ANALYTICS / "reports" / f"week-{iso.year}-W{iso.week:02d}.md"
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f
