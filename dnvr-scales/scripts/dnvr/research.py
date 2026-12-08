"""Research log: references VIRAL found, checked so that nothing fabricated slips through."""
import json
import time
import urllib.request
from pathlib import Path

from . import db, log, paths

L = log.get("research")
REF_REQUIRED = ["url", "platform", "creator", "found_via", "format", "hook_text", "why_it_works"]


def day_file(d) -> Path:
    return paths.RESEARCH / d / "references.json"


def init_day(d):
    f = day_file(d)
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_text(json.dumps({"date": d, "queries": [], "references": [], "trends": [],
                                 "notes": "Only add references you actually opened or that came back in search results."},
                                indent=2) + "\n")
    return f


def check_day(d, check_urls=False):
    f = day_file(d)
    if not f.exists():
        return {"ok": False, "errors": [f"{paths.rel(f)} does not exist"], "references": 0}
    data = json.loads(f.read_text())
    errors, warnings = [], []
    refs = data.get("references", [])
    for i, r in enumerate(refs):
        for k in REF_REQUIRED:
            if not r.get(k):
                errors.append(f"reference[{i}] missing {k}")
        met = r.get("metrics") or {}
        nums = [k for k, v in met.items() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if nums and met.get("verified") is not True:
            errors.append(f"reference[{i}] has numbers {nums} without verified=true")
        if met.get("verified") is True and not (met.get("as_of") and met.get("how_verified")):
            errors.append(f"reference[{i}] verified metrics need as_of and how_verified")
        if check_urls and r.get("url"):
            r["url_check"] = url_status(r["url"])
            if r["url_check"]["status"] in (404, 410):
                errors.append(f"reference[{i}] URL returns {r['url_check']['status']}: {r['url']}")
            elif not r["url_check"]["ok"]:
                warnings.append(f"reference[{i}] URL could not be confirmed ({r['url_check']['status']}); many platforms block bots, open it manually")
    if check_urls:
        f.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    if not data.get("queries"):
        warnings.append("no search queries logged")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "references": len(refs)}


def url_status(url, attempts=2):
    """Best-effort reachability check. Never treated as proof of metrics."""
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Mozilla/5.0 (link-check)"})
            with urllib.request.urlopen(req, timeout=15) as r:
                return {"ok": 200 <= r.status < 400, "status": r.status, "checked_at": db.now()}
        except urllib.error.HTTPError as e:
            return {"ok": False, "status": e.code, "checked_at": db.now()}
        except Exception as e:
            last = str(e)[:120]
            time.sleep(1 + i)
    return {"ok": False, "status": f"error: {last}", "checked_at": db.now()}
