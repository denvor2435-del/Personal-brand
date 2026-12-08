"""Load central configuration. The active niche is merged in so agents read one object."""
import json
import os
import re
from pathlib import Path
from . import paths


def _load(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save(path: Path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def load_env(env_path: Path = None):
    """Minimal .env loader (no dependency). Existing environment variables win."""
    env_path = env_path or paths.ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def brand():
    return _load(paths.CONFIG / "brand.json")


def schedule():
    return _load(paths.CONFIG / "schedule.json")


def editing():
    return _load(paths.CONFIG / "editing.json")


def analytics_cfg():
    return _load(paths.CONFIG / "analytics.json")


def automation():
    return _load(paths.CONFIG / "automation.json")


def list_niches():
    return sorted(p.stem for p in paths.NICHES.glob("*.json") if not p.stem.startswith("_"))


def niche(slug=None):
    slug = slug or brand()["active_niche"]
    p = paths.NICHES / f"{slug}.json"
    if not p.exists():
        raise SystemExit(f"Niche '{slug}' not found. Available: {', '.join(list_niches())}")
    return _load(p)


def full():
    """Brand config with the active niche embedded. This is what agents should read."""
    b = brand()
    b["niche"] = niche(b["active_niche"])
    return b


SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")


def set_niche(slug):
    if slug not in list_niches():
        raise SystemExit(f"Niche '{slug}' not found. Create it with ./dnvr niche new {slug}")
    b = brand()
    old = b["active_niche"]
    b["active_niche"] = slug
    _save(paths.CONFIG / "brand.json", b)
    for s in list_niches():
        n = niche(s)
        n["status"] = "active" if s == slug else "preset"
        _save(paths.NICHES / f"{s}.json", n)
    return old, slug


def new_niche(slug, name=None, short_name=None, who=None):
    if not SLUG_RE.match(slug):
        raise SystemExit("Slug must be lowercase letters, numbers and hyphens.")
    p = paths.NICHES / f"{slug}.json"
    if p.exists():
        raise SystemExit(f"Niche '{slug}' already exists.")
    t = _load(paths.NICHES / "_template.json")
    t["slug"] = slug
    t["name"] = name or slug.replace("-", " ")
    t["short_name"] = short_name or t["name"]
    if who:
        t["audience"]["who"] = who
    _save(p, t)
    return p


def update_niche(slug, fields: dict):
    """Shallow-merge allowed fields from the dashboard."""
    n = niche(slug)
    allowed = {"name", "short_name", "audience", "pain_points_to_validate", "keyword_bank",
               "seasonality", "facts", "offer_angle", "guarantee", "competitor_creators_to_study"}
    for k, v in fields.items():
        if k in allowed:
            n[k] = v
    _save(paths.NICHES / f"{slug}.json", n)
    return n
