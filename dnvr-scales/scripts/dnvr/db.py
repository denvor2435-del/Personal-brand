"""SQLite state store: videos, status history, flags, footage, jobs, metrics, leads, workflow.

Every status change goes through `transition()`, which enforces the production pipeline and
writes an audit event, so interrupted sessions can resume from the stored state."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from . import paths

STATUSES = ["IDEA", "SCRIPTED", "READY_TO_FILM", "FILMED", "EDITING", "REVIEW",
            "APPROVED", "SCHEDULED", "PUBLISHED", "ANALYSED"]

# Forward path plus the explicit "go back" moves (rejections, failures, unscheduling).
TRANSITIONS = {
    "IDEA": {"SCRIPTED"},
    "SCRIPTED": {"READY_TO_FILM", "IDEA"},
    "READY_TO_FILM": {"FILMED", "SCRIPTED"},
    "FILMED": {"EDITING", "READY_TO_FILM"},
    "EDITING": {"REVIEW", "FILMED"},
    "REVIEW": {"APPROVED", "EDITING", "READY_TO_FILM", "FILMED"},
    "APPROVED": {"SCHEDULED", "REVIEW"},
    "SCHEDULED": {"PUBLISHED", "APPROVED"},
    "PUBLISHED": {"ANALYSED"},
    "ANALYSED": set(),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
  id TEXT PRIMARY KEY,
  date TEXT NOT NULL,
  slot INTEGER NOT NULL,
  funnel TEXT NOT NULL,
  status TEXT NOT NULL,
  title TEXT,
  template TEXT,
  niche TEXT,
  brief_path TEXT,
  brief_json TEXT,
  raw_path TEXT,
  transcript_path TEXT,
  output_path TEXT,
  approved_path TEXT,
  published_path TEXT,
  scheduled_at TEXT,
  published_at TEXT,
  platform_ids TEXT DEFAULT '{}',
  notes TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_videos_date ON videos(date);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  video_id TEXT, at TEXT, from_status TEXT, to_status TEXT, actor TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS flags (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  video_id TEXT, at TEXT, severity TEXT, kind TEXT, message TEXT, resolved INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS footage (
  path TEXT PRIMARY KEY, sha256 TEXT, size INTEGER, video_id TEXT,
  discovered_at TEXT, status TEXT, match_method TEXT, attempts INTEGER DEFAULT 0, last_error TEXT
);
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  video_id TEXT, kind TEXT, status TEXT, started_at TEXT, finished_at TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS metrics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  video_id TEXT, platform TEXT, captured_at TEXT, source TEXT,
  views INTEGER, reach INTEGER, watch_time_s REAL, avg_watch_s REAL, retention_pct REAL,
  shares INTEGER, saves INTEGER, likes INTEGER, comments INTEGER,
  profile_visits INTEGER, follows INTEGER
);
CREATE TABLE IF NOT EXISTS leads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT, video_id TEXT, platform TEXT, ref TEXT,
  qualified INTEGER DEFAULT 0, appointment INTEGER DEFAULT 0, client INTEGER DEFAULT 0,
  revenue REAL DEFAULT 0, notes TEXT
);
CREATE TABLE IF NOT EXISTS workflow (
  date TEXT, step TEXT, status TEXT, attempts INTEGER DEFAULT 0, updated_at TEXT, detail TEXT,
  PRIMARY KEY (date, step)
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
"""

METRIC_FIELDS = ["views", "reach", "watch_time_s", "avg_watch_s", "retention_pct", "shares",
                 "saves", "likes", "comments", "profile_visits", "follows"]


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect():
    paths.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(paths.DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    return con


@contextmanager
def tx():
    con = connect()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


class TransitionError(Exception):
    pass


def get_video(con, vid):
    r = con.execute("SELECT * FROM videos WHERE id=?", (vid,)).fetchone()
    if not r:
        raise KeyError(f"Unknown video id {vid}")
    return r


def brief_of(row):
    return json.loads(row["brief_json"]) if row["brief_json"] else {}


def transition(con, vid, to_status, actor="system", note="", **fields):
    row = get_video(con, vid)
    frm = row["status"]
    if to_status not in STATUSES:
        raise TransitionError(f"Unknown status {to_status}")
    if to_status != frm and to_status not in TRANSITIONS[frm]:
        raise TransitionError(f"{vid}: cannot move {frm} -> {to_status}")
    sets = ["status=?", "updated_at=?"]
    vals = [to_status, now()]
    for k, v in fields.items():
        sets.append(f"{k}=?")
        vals.append(v)
    vals.append(vid)
    con.execute(f"UPDATE videos SET {', '.join(sets)} WHERE id=?", vals)
    con.execute("INSERT INTO events(video_id, at, from_status, to_status, actor, note) VALUES (?,?,?,?,?,?)",
                (vid, now(), frm, to_status, actor, note))
    return frm


def update_fields(con, vid, **fields):
    if not fields:
        return
    sets = [f"{k}=?" for k in fields] + ["updated_at=?"]
    con.execute(f"UPDATE videos SET {', '.join(sets)} WHERE id=?", [*fields.values(), now(), vid])


def flag(con, vid, kind, message, severity="warning"):
    con.execute("INSERT INTO flags(video_id, at, severity, kind, message) VALUES (?,?,?,?,?)",
                (vid, now(), severity, kind, message))


def open_flags(con, vid=None):
    if vid:
        return con.execute("SELECT * FROM flags WHERE video_id=? AND resolved=0 ORDER BY id", (vid,)).fetchall()
    return con.execute("SELECT * FROM flags WHERE resolved=0 ORDER BY id").fetchall()


def kv_get(con, key, default=None):
    r = con.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def kv_set(con, key, value):
    con.execute("INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value)))
