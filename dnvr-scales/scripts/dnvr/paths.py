"""Project paths. Everything is resolved relative to the dnvr-scales/ root."""
import os
from pathlib import Path

ROOT = Path(os.environ.get("DNVR_ROOT") or Path(__file__).resolve().parents[2])

CONFIG = ROOT / "config"
NICHES = CONFIG / "niches"
RESEARCH = ROOT / "research"
SCRIPTS_OUT = ROOT / "content-scripts"
RAW = ROOT / "raw-footage"
ASSETS = ROOT / "editing-assets"
TEMPLATES = ROOT / "editing-templates"
FINISHED = ROOT / "finished-videos"      # the review folder
APPROVED = ROOT / "approved-videos"
PUBLISHED = ROOT / "published-videos"
ANALYTICS = ROOT / "analytics"
CALENDAR = ROOT / "calendar"
LOGS = ROOT / "logs"
DATA = ROOT / "data"
WORK = ROOT / "data" / "work"            # intermediate edit files (gitignored)
DB_PATH = Path(os.environ.get("DNVR_DB") or DATA / "dnvr.db")


def rel(p) -> str:
    """Path relative to ROOT for display/storage."""
    try:
        return str(Path(p).resolve().relative_to(ROOT.resolve()))
    except ValueError:
        return str(p)
