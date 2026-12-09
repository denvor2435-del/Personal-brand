"""Persistent pain point database (research/pain-points.json).

Each entry is one owner pain, researched to the depth required by config/content-strategy.json.
Evidence is graded honestly: 'page_read' (we opened it), 'search_snippet' (seen only in search
results), 'founder_call' (from the founder's own calls), 'unverified' (blocked or not checked)."""
import json
from collections import Counter
from datetime import date, timedelta

from . import config, db, paths

FILE = paths.RESEARCH / "pain-points.json"
REQUIRED = ["id", "segments", "pain_point", "root_cause", "financial_consequence", "operational_consequence",
            "personal_consequence", "competitive_consequence", "cost_of_inaction", "seasonal_urgency",
            "awareness_level", "service", "evidence", "content_angles", "purchase_likelihood", "scores",
            "status", "date_verified"]
EVIDENCE_LEVELS = {"page_read", "search_snippet", "founder_call", "unverified"}
SCORE_KEYS = ["severity", "frequency", "urgency", "purchase_intent", "solvability"]
SCORE_WEIGHTS = {"severity": 0.25, "frequency": 0.2, "urgency": 0.2, "purchase_intent": 0.2, "solvability": 0.15}
STATUSES = {"verified", "partly-verified", "hypothesis"}
LIKELIHOOD = {"high", "medium", "low"}


def rank_score(p):
    """0-100: weighted 1-5 scores (severity, frequency, urgency, purchase intent, our ability to solve)."""
    s = p.get("scores") or {}
    return round(sum(SCORE_WEIGHTS[k] * s.get(k, 0) for k in SCORE_KEYS) * 20)


def ranked(segment=None):
    pts = [p for p in load()["pain_points"] if not segment or segment in p.get("segments", []) or "home-services" in p.get("segments", [])]
    return sorted(pts, key=lambda p: (-rank_score(p), p["id"]))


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
        st = strategy()
        segs = set(st.get("icp", {}).get("segments", {}))
        for sg in p.get("segments") or []:
            if segs and sg not in segs:
                errors.append(f"{tag}: unknown segment {sg}")
        if p.get("awareness_level") and p["awareness_level"] not in st.get("awareness_levels", {}):
            errors.append(f"{tag}: unknown awareness_level {p['awareness_level']}")
        if p.get("status") and p["status"] not in STATUSES:
            errors.append(f"{tag}: status must be one of {sorted(STATUSES)}")
        if p.get("purchase_likelihood") and p["purchase_likelihood"] not in LIKELIHOOD:
            errors.append(f"{tag}: purchase_likelihood must be high/medium/low")
        sc = p.get("scores") or {}
        for k in SCORE_KEYS:
            if not isinstance(sc.get(k), int) or not 1 <= sc[k] <= 5:
                errors.append(f"{tag}: scores.{k} must be an integer 1-5")
        if p.get("status") == "verified" and not any(e.get("level") in ("page_read", "founder_call") for e in p.get("evidence") or []):
            errors.append(f"{tag}: 'verified' needs page_read or founder_call evidence (use partly-verified or hypothesis)")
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
            "by_service": dict(Counter(p.get("service") for p in data["pain_points"])),
            "by_status": dict(Counter(p.get("status") for p in data["pain_points"]))}


def render_markdown(out=None):
    """Write the readable, ranked view: intelligence/PAIN_POINT_DATABASE.md (generated; edit the JSON)."""
    out = out or paths.ROOT / "intelligence" / "PAIN_POINT_DATABASE.md"
    data, st = load(), strategy()
    pts = ranked()
    svc = {k: v["name"] for k, v in st["services"].items()}
    L = ["# Pain point database (ranked)", "",
         "> Generated by `./dnvr pains render` from `research/pain-points.json`. Edit the JSON, not this file.",
         f"> {len(pts)} pain points · updated {data.get('updated') or '-'} · rank = severity 25% + frequency 20% + urgency 20% + purchase intent 20% + our ability to solve 15% (each 1-5, scaled to 100).",
         "> Status: **verified** = page read or heard on founder calls · **partly-verified** = search-result evidence only · **hypothesis** = reasoning, test on calls.", "",
         "| Rank | Score | Pain point | Segments | Service | Awareness | Buy? | Status |", "|---|---|---|---|---|---|---|---|"]
    for i, p in enumerate(pts, 1):
        L.append(f"| {i} | {rank_score(p)} | [{p['pain_point']}](#{p['id'].lower()}) | {', '.join(p['segments'])} | {svc.get(p['service'], p['service'])} | {p['awareness_level']} | {p['purchase_likelihood']} | {p['status']} |")
    for i, p in enumerate(pts, 1):
        s = p["scores"]
        L += ["", f"## {p['id']}", f"**#{i} · score {rank_score(p)}** · {svc.get(p['service'])} · {', '.join(p['segments'])} · {p['awareness_level']} · buy: {p['purchase_likelihood']} · {p['status']}", "",
              f"- **Surface problem:** {p['pain_point']}", f"- **Underlying cause:** {p['root_cause']}",
              f"- **Financial loss:** {p['financial_consequence']}", f"- **Operational:** {p['operational_consequence']}",
              f"- **Emotional:** {p['personal_consequence']}", f"- **Competitive:** {p['competitive_consequence']}",
              f"- **Cost of inaction:** {p['cost_of_inaction']}", f"- **Genuine urgency:** {p['seasonal_urgency']}",
              f"- **Scores:** severity {s['severity']} · frequency {s['frequency']} · urgency {s['urgency']} · intent {s['purchase_intent']} · solvability {s['solvability']}",
              "- **Content angles:** " + " / ".join(p["content_angles"])]
        if p.get("owner_language"):
            L.append("- **Owner language:** " + " · ".join(f"\"{q}\"" for q in p["owner_language"]))
        L.append("- **Evidence:**")
        for e in p["evidence"]:
            src = f"[{e['url']}]({e['url']})" if e.get("url") else e.get("source", "")
            L.append(f"  - [{e['level']}] {e['summary']} {src}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L) + "\n")
    return out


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
