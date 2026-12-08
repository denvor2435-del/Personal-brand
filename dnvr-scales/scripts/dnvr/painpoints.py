"""Persistent pain point database (research/pain-points.json).

Each entry is one owner pain, researched to the depth required by config/content-strategy.json.
Evidence is graded honestly: 'page_read' (we opened it), 'search_snippet' (seen only in search
results), 'founder_call' (from the founder's own calls), 'unverified' (blocked or not checked)."""
import json
from collections import Counter
from datetime import date, timedelta

from . import config, db, paths

FILE = paths.RESEARCH / "pain-points.json"
REQUIRED = ["id", "pain_point", "root_cause", "financial_consequence", "operational_consequence",
            "personal_consequence", "seasonal_urgency", "if_ignored_one_week", "if_ignored_winter",
            "evidence", "service", "date_verified"]
EVIDENCE_LEVELS = {"page_read", "search_snippet", "founder_call", "unverified"}


def strategy():
    return json.loads((paths.CONFIG / "content-strategy.json").read_text())


def load():
    if not FILE.exists():
        return {"updated": None, "pain_points": [], "unavailable_sources": []}
    return json.loads(FILE.read_text())


def save(data):
    data["updated"] = db.now()
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def by_id():
    return {p["id"]: p for p in load()["pain_points"]}


def check():
    data, services = load(), strategy()["services"]
    errors, ids = [], set()
    for i, p in enumerate(data["pain_points"]):
        tag = p.get("id", f"#{i}")
        for k in REQUIRED:
            if not p.get(k):
                errors.append(f"{tag}: missing {k}")
        if p.get("id") in ids:
            errors.append(f"{tag}: duplicate id")
        ids.add(p.get("id"))
        if p.get("service") and p["service"] not in services:
            errors.append(f"{tag}: unknown service {p['service']}")
        for j, e in enumerate(p.get("evidence") or []):
            if e.get("level") not in EVIDENCE_LEVELS:
                errors.append(f"{tag}: evidence[{j}] level must be one of {sorted(EVIDENCE_LEVELS)}")
            if e.get("level") in ("page_read", "search_snippet") and not e.get("url"):
                errors.append(f"{tag}: evidence[{j}] needs a url")
            if not e.get("summary"):
                errors.append(f"{tag}: evidence[{j}] needs a summary")
    return {"ok": not errors, "errors": errors, "count": len(data["pain_points"]),
            "by_service": dict(Counter(p.get("service") for p in data["pain_points"]))}


def pillar_report(end: date = None, days=7):
    """Last N days of briefs by service vs the weekly target allocation."""
    end = end or date.today()
    start = end - timedelta(days=days - 1)
    target = strategy()["pillar_allocation_weekly"]
    with db.tx() as con:
        rows = con.execute("SELECT brief_json FROM videos WHERE date BETWEEN ? AND ?", (start.isoformat(), end.isoformat())).fetchall()
    c = Counter(json.loads(r["brief_json"]).get("service", "unassigned") for r in rows)
    n = sum(c.values()) or 1
    return {"from": start.isoformat(), "to": end.isoformat(), "videos": sum(c.values()),
            "services": {s: {"count": c.get(s, 0), "actual": round(c.get(s, 0) / n, 2), "target": t} for s, t in target.items()},
            "unassigned": c.get("unassigned", 0)}
