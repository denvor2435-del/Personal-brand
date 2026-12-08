"""Availability and filming schedule.

Busy time comes from calendar/busy.json, which the OPS agent writes from the authorised
Google Calendar connector (read-only), or from a private iCal URL (GOOGLE_CALENDAR_ICS_URL)
as a fallback. Protected windows (cold calling, sales appointments) are never scheduled over."""
import json
import os
import re
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config, db, log, paths, tz

L = log.get("calendar")


def busy_file():
    return paths.ROOT / config.schedule()["calendar"]["busy_file"]


def save_busy(events, source):
    """events: [{start, end, summary}] with ISO timestamps including offsets."""
    clean = []
    for e in events:
        s, en = tz.parse_iso(e["start"]), tz.parse_iso(e["end"])
        if en <= s:
            continue
        clean.append({"start": s.astimezone(tz.UTC).isoformat(), "end": en.astimezone(tz.UTC).isoformat(),
                      "summary": e.get("summary", "busy")})
    data = {"fetched_at": db.now(), "source": source, "events": sorted(clean, key=lambda x: x["start"])}
    f = busy_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, indent=2) + "\n")
    return data


def load_busy():
    f = busy_file()
    if not f.exists():
        return None
    return json.loads(f.read_text())


def busy_age_hours():
    b = load_busy()
    if not b:
        return None
    return (tz.now_utc() - tz.parse_iso(b["fetched_at"])).total_seconds() / 3600


# ---- iCal fallback (no recurrence expansion: recurring events need the Google connector) ----
def _ics_dt(val, params):
    val = val.strip()
    if re.fullmatch(r"\d{8}", val):
        d = datetime.strptime(val, "%Y%m%d").date()
        return tz.local(d, "00:00", config.schedule()["home_timezone"]), True
    if val.endswith("Z"):
        return datetime.strptime(val, "%Y%m%dT%H%M%SZ").replace(tzinfo=tz.UTC), False
    zname = params.get("TZID", config.schedule()["home_timezone"])
    return datetime.strptime(val, "%Y%m%dT%H%M%S").replace(tzinfo=tz.zone(zname)), False


def parse_ics(text):
    text = re.sub(r"\r?\n[ \t]", "", text)
    events, cur, recurring = [], None, 0
    for line in text.splitlines():
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT" and cur is not None:
            if "RRULE" in cur:
                recurring += 1
            if "start" in cur:
                end = cur.get("end") or (cur["start"] + (timedelta(days=1) if cur.get("allday") else timedelta(hours=1)))
                if cur.get("transp") != "TRANSPARENT":
                    events.append({"start": cur["start"].isoformat(), "end": end.isoformat(), "summary": cur.get("summary", "busy")})
            cur = None
        elif cur is not None and ":" in line:
            head, val = line.split(":", 1)
            name, *ps = head.split(";")
            params = dict(p.split("=", 1) for p in ps if "=" in p)
            if name == "DTSTART":
                cur["start"], cur["allday"] = _ics_dt(val, params)
            elif name == "DTEND":
                cur["end"], _ = _ics_dt(val, params)
            elif name == "SUMMARY":
                cur["summary"] = val
            elif name == "RRULE":
                cur["RRULE"] = val
            elif name == "TRANSP":
                cur["transp"] = val
    return events, recurring


def sync_ics(url=None, attempts=3):
    url = url or os.environ.get("GOOGLE_CALENDAR_ICS_URL")
    if not url:
        raise SystemExit("GOOGLE_CALENDAR_ICS_URL is not set. Use the OPS agent (Google Calendar connector) or set it in .env.")
    last = None
    for i in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                text = r.read().decode("utf-8", "replace")
            events, rec = parse_ics(text)
            now = tz.now_utc()
            events = [e for e in events if tz.parse_iso(e["end"]) > now - timedelta(days=1)]
            data = save_busy(events, "ics")
            if rec:
                data["warning"] = f"{rec} recurring event(s) not expanded; use the Google Calendar connector for full accuracy"
            return data
        except Exception as e:
            last = e
            L.warning("ics fetch attempt %s failed: %s", i + 1, e)
    raise RuntimeError(f"iCal fetch failed after {attempts} attempts: {last}")


# ---- windows ----
def _window(d, w):
    s = tz.local(d, w["start"], w["tz"])
    e = tz.local(d, w["end"], w["tz"])
    if e <= s:
        e += timedelta(days=1)
    return s.astimezone(tz.UTC), e.astimezone(tz.UTC)


def protected(d0: date, days=1):
    """Protected windows for each date in the range, including calendar events that look like sales calls."""
    sch = config.schedule()
    out = []
    for i in range(-1, days + 1):  # include neighbours: windows anchored in other zones can cross midnight
        d = d0 + timedelta(days=i)
        for w in sch["protected_windows"]:
            if tz.DAYS[d.weekday()] in w["days"]:
                s, e = _window(d, w)
                out.append({"start": s, "end": e, "name": w["name"], "kind": "protected"})
    b = load_busy()
    keys = [k.lower() for k in sch.get("protect_calendar_events_matching", [])]
    for ev in (b or {}).get("events", []):
        if any(k in ev["summary"].lower() for k in keys):
            es, ee = tz.parse_iso(ev["start"]), tz.parse_iso(ev["end"])
            if any(o["start"] <= es and ee <= o["end"] for o in out):
                continue  # already covered by a configured window
            out.append({"start": tz.parse_iso(ev["start"]), "end": tz.parse_iso(ev["end"]), "name": ev["summary"], "kind": "appointment"})
    return out


def blocked(d0, days=1):
    buf = timedelta(minutes=config.schedule()["buffer_minutes"])
    blocks = [(p["start"] - buf, p["end"] + buf, p["name"]) for p in protected(d0, days)]
    for ev in (load_busy() or {}).get("events", []):
        blocks.append((tz.parse_iso(ev["start"]) - buf, tz.parse_iso(ev["end"]) + buf, ev["summary"]))
    return sorted(blocks)


def free_slots(d: date, minutes):
    sch = config.schedule()
    f = sch["filming"]
    home = sch["home_timezone"]
    earliest, latest = tz.local(d, f["earliest"], home), tz.local(d, f["latest"], home)
    blocks = blocked(d, 1)
    found = []
    for w in f["preferred_windows"]:
        if tz.DAYS[d.weekday()] not in w["days"]:
            continue
        s, e = _window(d, w)
        s, e = max(s, earliest.astimezone(tz.UTC)), min(e, latest.astimezone(tz.UTC))
        cur = s
        for bs, be, _ in blocks:
            if be <= cur or bs >= e:
                continue
            if (bs - cur).total_seconds() >= minutes * 60:
                found.append((cur, cur + timedelta(minutes=minutes)))
                break
            cur = max(cur, be)
        else:
            if (e - cur).total_seconds() >= minutes * 60:
                found.append((cur, cur + timedelta(minutes=minutes)))
    return sorted(found)


def plan_filming(start: date, days=1, videos_needed=None):
    sch = config.schedule()
    per_day = config.brand()["posting"]["videos_per_day"]
    minutes = sch["filming"]["session_minutes"]
    warn = []
    age = busy_age_hours()
    if age is None:
        warn.append("No calendar data (calendar/busy.json): plan ignores your calendar. Ask OPS to sync it.")
    elif age > sch["calendar"]["max_busy_age_hours"]:
        warn.append(f"Calendar data is {age:.0f}h old: re-sync before trusting this plan.")
    plan = []
    for i in range(days):
        d = start + timedelta(days=i)
        if tz.dst_mismatch(d):
            warn.append(f"{d}: UK and US clocks are out of step (gap {tz.uk_us_gap_hours(d):.0f}h, not 5h). Check US-anchored times.")
        existing = [e for e in (load_busy() or {}).get("events", [])
                    if re.search(r"\b(film|filming|batch)\b", e["summary"], re.I)
                    and tz.parse_iso(e["start"]).astimezone(tz.UK).date() == d]
        if existing:
            e = existing[0]
            s, en = tz.parse_iso(e["start"]), tz.parse_iso(e["end"])
            plan.append({"date": d.isoformat(), "start_utc": s.isoformat(), "end_utc": en.isoformat(), "existing_event": e["summary"],
                         "display": f"{tz.fmt3(s)} -> {en.astimezone(tz.UK).strftime('%H:%M')} UK (already in calendar: {e['summary']})",
                         "videos": videos_needed or per_day, "title": e["summary"]})
            continue
        slots = free_slots(d, minutes)
        if not slots:
            plan.append({"date": d.isoformat(), "slot": None, "note": "no free slot in preferred windows"})
            continue
        s, e = slots[0]
        plan.append({"date": d.isoformat(), "start_utc": s.isoformat(), "end_utc": e.isoformat(),
                     "display": f"{tz.fmt3(s)} -> {e.astimezone(tz.UK).strftime('%H:%M')} UK",
                     "videos": videos_needed or per_day,
                     "title": sch["filming"]["event_title"].format(count=videos_needed or per_day, date=d.isoformat())})
    out = {"generated_at": db.now(), "plan": plan, "warnings": warn}
    paths.CALENDAR.mkdir(exist_ok=True)
    (paths.CALENDAR / f"filming-plan-{start.isoformat()}.json").write_text(json.dumps(out, indent=2) + "\n")
    write_ics(paths.CALENDAR / f"filming-plan-{start.isoformat()}.ics",
              [(tz.parse_iso(p["start_utc"]), tz.parse_iso(p["end_utc"]), p["title"]) for p in plan if p.get("start_utc") and not p.get("existing_event")])
    return out


def write_ics(path: Path, events):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//DNVR SCALES//content ops//EN"]
    for i, (s, e, title) in enumerate(events):
        lines += ["BEGIN:VEVENT", f"UID:dnvr-{s.strftime('%Y%m%dT%H%M%SZ')}-{i}@dnvrleads.com",
                  f"DTSTAMP:{tz.now_utc().strftime('%Y%m%dT%H%M%SZ')}",
                  f"DTSTART:{s.astimezone(tz.UTC).strftime('%Y%m%dT%H%M%SZ')}",
                  f"DTEND:{e.astimezone(tz.UTC).strftime('%Y%m%dT%H%M%SZ')}",
                  f"SUMMARY:{title}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    path.write_text("\r\n".join(lines) + "\r\n")
