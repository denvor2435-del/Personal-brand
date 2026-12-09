"""Weekly content engine: 40 scripts a week (Mon-Fri x 8), packed for recording, editing (CUT) and publishing (OPS).

    ./dnvr week plan   --start 2026-12-14   # slots, funnel, windows, times, pillar targets
    ./dnvr week import --start 2026-12-14   # validate + import all 5 days, check weekly totals, write the packs
    ./dnvr archive search "missed calls"    # search every script ever imported
"""
import json
from collections import Counter
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from . import briefs, config, db, paths, tz

US_ZONES = [("ET", "America/New_York"), ("CT", "America/Chicago"), ("MT", "America/Denver"), ("PT", "America/Los_Angeles"), ("UK", "Europe/London")]


def strategy():
    return json.loads((paths.CONFIG / "content-strategy.json").read_text())


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def days(start: date):
    start = monday(start)
    return [start + timedelta(days=i) for i in range(5)]


def week_dir(start: date):
    return paths.SCRIPTS_OUT / f"week-{monday(start).isoformat()}"


def slot_times(d: date):
    """{slot: {zone: 'HH:MM'}} from the ET publish times in config/brand.json."""
    p = config.brand()["posting"]
    out = {}
    for i, t in enumerate(p["publish_times"], 1):
        et = tz.local(d, t, p["publish_times_tz"])
        out[i] = {z: et.astimezone(ZoneInfo(name)).strftime("%H:%M") + ("" if et.astimezone(ZoneInfo(name)).date() == d else " (+1d)") for z, name in US_ZONES}
    return out


def times_for(b):
    """Publish times for a brief: its slot's times, or its own publish_time_et for bonus videos."""
    d = date.fromisoformat(b["date"])
    st = slot_times(d)
    if not b.get("bonus") and int(b["slot"]) in st:
        return st[int(b["slot"])]
    et = tz.local(d, b["publish_time_et"], "America/New_York")
    return {z: et.astimezone(ZoneInfo(name)).strftime("%H:%M") + ("" if et.astimezone(ZoneInfo(name)).date() == d else " (+1d)") for z, name in US_ZONES}


def plan(start: date):
    st = strategy()
    wp = st["weekly_production"]
    out = {"week_of": monday(start).isoformat(), "videos": wp["videos_per_week"], "funnel_totals": wp["week_totals"],
           "pillar_targets": st["pillar_allocation_weekly_counts"], "days": []}
    for d in days(start):
        times = slot_times(d)
        out["days"].append({"date": d.isoformat(), "day": d.strftime("%a"),
                            "slots": [{"slot": int(s), **v, "times": times[int(s)]} for s, v in wp["slot_plan"].items()]})
    return out


def _load_week(start):
    out = []
    for d in days(start):
        out += [b for _, b in briefs.load_day(d.isoformat())]
    return out


def check_week(items):
    st = strategy()
    wp = st["weekly_production"]
    errors, warnings = [], []
    bonus = [b for b in items if b.get("bonus")]
    items = [b for b in items if not b.get("bonus")]
    if len(items) != wp["videos_per_week"]:
        errors.append(f"week has {len(items)} briefs, need {wp['videos_per_week']}")
    fc = Counter(b.get("funnel_stage") for b in items)
    for f, n in wp["week_totals"].items():
        if fc.get(f, 0) != n:
            errors.append(f"week {f}: have {fc.get(f, 0)}, need {n}")
    pc = Counter(b.get("service") for b in items)
    for s, n in st["pillar_allocation_weekly_counts"].items():
        if pc.get(s, 0) != n:
            warnings.append(f"pillar {s}: {pc.get(s, 0)} vs default {n} (fine if deliberate: say why)")
    for b in items:
        want = wp["slot_plan"].get(str(b.get("slot")), {})
        if want and b.get("funnel_stage") != want["funnel"]:
            warnings.append(f"{b['video_id']}: slot {b['slot']} is planned as {want['funnel']}")
        if want and b.get("publish_window") != want["window"]:
            warnings.append(f"{b['video_id']}: slot {b['slot']} window is {want['window']}")
    styles = Counter(b.get("delivery_style") for b in items)
    if len(styles) < 10:
        warnings.append(f"only {len(styles)} creative formats this week; rotate more")
    hooks = [briefs._norm_hook((b.get("hook") or {}).get("spoken")) for b in items]
    if len(set(hooks)) != len(hooks):
        errors.append("duplicate hooks in the week")
    return errors, warnings, {"funnel": dict(fc), "pillars": dict(pc), "styles": dict(styles), "bonus": [b["video_id"] for b in bonus],
                              "segments": dict(Counter(b.get("segment") for b in items))}


def import_week(start: date, actor="viral"):
    rep = {"week_of": monday(start).isoformat(), "days": {}, "imported": 0}
    for d in days(start):
        r = briefs.import_day(d.isoformat(), actor=actor)
        rep["days"][d.isoformat()] = {k: r[k] for k in ("found", "imported", "errors", "warnings", "day_errors")}
        rep["imported"] += len(r["imported"])
    items = _load_week(start)
    rep["week_errors"], rep["week_warnings"], rep["counts"] = check_week(items)
    if rep["imported"] == len(items) and not rep["week_errors"]:
        rep["packs"] = [paths.rel(p) for p in write_packs(start, items)]
        rep["archive"] = paths.rel(write_archive())
    return rep


def short_id(b):
    return date.fromisoformat(b["date"]).strftime("%a") + "-" + f"{int(b['slot']):02d}" + (" BONUS" if b.get("bonus") else "")


def _seg(segs, k):
    return "Any trade" if k == "home-services" else segs[k]["name"].split(" (")[0]


def _filming_slots(rd):
    try:
        from . import calendar_ops
        return calendar_ops.plan_filming(date.fromisoformat(rd), 1).get("plan", [])
    except Exception as e:  # calendar cache missing or unreadable: the pack still builds
        return [{"display": f"no filming slot found ({e.__class__.__name__}); run ./dnvr plan-filming --date {rd}"}]


def _svc(st, k):
    return st.get("pillar_names", {}).get(k) or st["services"][k]["name"]


def write_packs(start: date, items=None):
    st = strategy()
    items = items or _load_week(start)
    segs = st["icp"]["segments"]
    wd = week_dir(start)
    wd.mkdir(parents=True, exist_ok=True)
    by_day = {}
    for b in sorted(items, key=lambda b: (b["date"], b["slot"])):
        by_day.setdefault(b["date"], []).append(b)
    rec = {}
    for b in items:
        rec.setdefault(b["recording_date"], []).append(b)

    def when(b):
        t = times_for(b)
        return f"{t['ET']} ET · {t['CT']} CT · {t['PT']} PT · {t['UK']} UK"

    # 1. Week pack for the founder (iPad)
    nb = sum(1 for b in items if b.get("bonus"))
    L = [f"# Week pack · {monday(start).strftime('%d %b %Y')} · {len(items) - nb} scripts" + (f" + {nb} bonus" if nb else ""), "",
         "Audience: owners of US service businesses (home services, cleaning, auto). Each video: one trade, one loss, one action.",
         "**Your freedom:** the first line (PROBLEM) and the last line (ACTION) are fixed. Say everything in between your own way: same point, no new numbers or claims. Add humour where it fits.", "",
         "## Recording plan"]
    for rd in sorted(rec):
        vids = sorted(rec[rd], key=lambda b: (b["date"], b["slot"]))
        kinds = Counter(b["delivery_style"] for b in vids)
        L.append(f"- **{date.fromisoformat(rd).strftime('%a %d %b')}** · {len(vids)} videos · " + ", ".join(f"{k} ×{n}" for k, n in kinds.most_common()))
        for slot in _filming_slots(rd):
            L.append(f"  - Slot: {slot.get('display') or slot.get('note') or slot}")
        L.append("  - " + " · ".join(f"`{short_id(b)}`" for b in vids))
    L.append("")
    L.append("> Filming slots come from the cached calendar (`calendar/busy.json`): re-sync before the weekend. "
             "Talking videos take ~5-8 min each with retakes; screen videos ~10 min. If a block is too short, film the BOFU and Mon-Tue videos first.")
    L += ["", "## The week at a glance", "", "| Day | # | Funnel | Window | Publish | Trade | Format | Pillar | Hook | QC |", "|---|---|---|---|---|---|---|---|---|---|"]
    for d, bs in by_day.items():
        for b in bs:
            t = times_for(b)
            L.append(f"| {date.fromisoformat(d).strftime('%a')} | {b['slot']} | {b['funnel_stage']} | {b['publish_window']} | {t['ET']} ET | {_seg(segs, b['segment'])} | {b['delivery_style']} | {_svc(st, b['service'])} | {b['hook']['spoken']} | {b['qc']['total']} |")
    before = [b for b in items if b.get("requires")]
    if before:
        L += ["", "## Before you film or post these"] + [f"- `{b['video_id']}`: {b['requires']}" for b in before]
    for d, bs in by_day.items():
        L += ["", "---", "", f"# {date.fromisoformat(d).strftime('%A %d %B')}"]
        for b in bs:
            L += ["", f"## {short_id(b)} · {b['title']}",
                  f"`{b['video_id']}` · **{b['funnel_stage']}** · {b['awareness_level']} · {_seg(segs, b['segment'])} · {b['delivery_style']} · {_svc(st, b['service'])} · ~{b['estimated_duration_s']}s · QC {b['qc']['total']}/100",
                  f"**Record:** {date.fromisoformat(b['recording_date']).strftime('%a %d %b')} · **Publish:** {date.fromisoformat(b['date']).strftime('%a %d %b')} {when(b)} ({b['publish_window']})", "",
                  f"**How to record:** {b['recording_instructions']}"]
            if b.get("delivery_notes"):
                L.append(f"**Your delivery:** {b['delivery_notes']}")
            L += [f"**Visual hook:** {b['hook']['visual_hook']}", ""]
            for x in b["script"]:
                L += [f"**{x['section'].upper()}:** {x['line']}", ""]
            L += ["**On screen:** " + " · ".join(o["text"] for o in b["on_screen_text"]),
                  "**B-roll:** " + " · ".join(x if isinstance(x, str) else x.get("description", "") for x in b["broll"]),
                  f"**Caption:** {b['caption']} {' '.join(b.get('hashtags', []))}", f"**CTA:** {b['cta']}"]
            if b.get("requires"):
                L.append(f"**⚠ Needs first:** {b['requires']}")
    p1 = wd / "WEEK-PACK.md"
    p1.write_text("\n".join(L) + "\n", encoding="utf-8")

    # 2. CUT editing requirements
    C = [f"# CUT: editing requirements · week of {monday(start).isoformat()}", "",
         "Process with `./dnvr process` once footage lands in `raw-footage/` (name files by video ID). Subtitles follow what the founder actually said (he may improvise the middle). Flag if the hook or action line changed.", ""]
    for b in sorted(items, key=lambda b: (b["date"], b["slot"])):
        C += [f"## {short_id(b)} · {b['video_id']} · {b['format']} template · {b['delivery_style']}",
              f"- Publish: {b['date']} {b['publish_time_et']} ET (needs to be in REVIEW by the day before)",
              f"- Editing: {b['editing_instructions']}",
              "- On-screen text: " + " | ".join(f"[{o['section']}] {o['text']}" for o in b["on_screen_text"]),
              "- B-roll: " + " | ".join(x if isinstance(x, str) else x.get("description", "") for x in b["broll"]),
              f"- End card: {b.get('end_card_text', '')}", ""]
    p2 = wd / "CUT-EDITING.md"
    p2.write_text("\n".join(C) + "\n", encoding="utf-8")

    # 3. OPS publishing recommendations
    O = [f"# OPS: publishing plan · week of {monday(start).isoformat()}", "",
         "The founder publishes manually (`publishing_mode: manual`). Slots after ~18:00 ET fall after 23:00 UK: queue them for the founder to schedule in each app's own scheduler during his day, never inside dial blocks.",
         "Posting windows are hypotheses (`intelligence/DAILY_ROUTINE.md`); log owner DMs per slot.", "",
         "| Publish (ET) | CT | PT | UK | Video | Funnel | Window | Trade | Pillar | CTA |", "|---|---|---|---|---|---|---|---|---|---|"]
    for b in sorted(items, key=lambda b: (b["date"], b["slot"])):
        t = times_for(b)
        O.append(f"| {date.fromisoformat(b['date']).strftime('%a %d')} {t['ET']} | {t['CT']} | {t['PT']} | {t['UK']} | `{b['video_id']}` | {b['funnel_stage']} | {b['publish_window']} | {b['segment']} | {b['service']} | {b['cta']} |")
    p3 = wd / "OPS-PUBLISHING.md"
    p3.write_text("\n".join(O) + "\n", encoding="utf-8")
    return [p1, p2, p3]


def write_archive():
    """content-scripts/ARCHIVE.md: every imported script, newest first (searchable with ./dnvr archive search)."""
    rows = briefs.search_archive("", limit=0)
    L = ["# Script archive", "", "> Generated by `./dnvr archive build` / `./dnvr week import`. Search: `./dnvr archive search \"words\"`. Never reuse a hook; the importer rejects close matches.", "",
         f"{len(rows)} scripts.", "", "| Date | ID | Status | Funnel | Trade | Pillar | Format | Hook |", "|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: (r["date"], r["id"]), reverse=True):
        L.append(f"| {r['date']} | `{r['id']}` | {r['status']} | {r['funnel'] or ''} | {r['segment'] or ''} | {r['service'] or ''} | {r['style'] or ''} | {r['hook'].replace('|', '/')} |")
    out = paths.SCRIPTS_OUT / "ARCHIVE.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    return out
