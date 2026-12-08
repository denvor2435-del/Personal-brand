"""Raw footage intake: scan raw-footage/, match files to briefs, run the edit, move status.

Matching order: (1) video ID in the file name (DNVR-YYYYMMDD-NN...), (2) transcript similarity to
READY_TO_FILM scripts (needs a transcript). Unmatched files are flagged, never guessed."""
import hashlib
import json
import os
import re
import stat
import time
from difflib import SequenceMatcher
from pathlib import Path

from .. import briefs, config, db, log, paths
from . import ff, pipeline, transcribe

L = log.get("ingest")
ID_IN_NAME = re.compile(r"(DNVR-\d{8}-\d{2})", re.I)


def sha256(p: Path):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def protect(p: Path):
    """Make the original read-only so nothing (including us) overwrites it by accident."""
    try:
        mode = p.stat().st_mode
        p.chmod(mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    except OSError as e:
        L.warning("could not set read-only on %s: %s", p, e)


def candidates():
    exts = set(config.editing()["video_extensions"])
    return sorted(p for p in paths.RAW.rglob("*") if p.is_file() and p.suffix.lower() in exts)


def match(con, p: Path):
    m = ID_IN_NAME.search(p.name)
    if m:
        vid = m.group(1).upper()
        if con.execute("SELECT 1 FROM videos WHERE id=?", (vid,)).fetchone():
            return vid, "filename"
        return None, f"id {vid} in filename but no such brief"
    rows = con.execute("SELECT id, brief_json FROM videos WHERE status='READY_TO_FILM'").fetchall()
    if not rows:
        return None, "no id in filename and no READY_TO_FILM scripts"
    work = paths.WORK / f"_match_{p.stem}"
    tr = transcribe.transcribe(p, work)
    if not tr:
        return None, "no id in filename and no transcript available for script matching"
    said = transcribe.full_text(tr).lower()
    best, score = None, 0.0
    for r in rows:
        txt = briefs.script_text(json.loads(r["brief_json"])).lower()
        s = SequenceMatcher(None, said[:1500], txt[:1500]).ratio()
        if s > score:
            best, score = r["id"], s
    if best and score >= 0.45:
        (paths.WORK / best).mkdir(parents=True, exist_ok=True)
        (paths.WORK / best / "transcript.json").write_text(json.dumps(tr))
        return best, f"transcript similarity {score:.2f}"
    return None, f"best script similarity {score:.2f} below 0.45"


def scan(stable_wait=0.0):
    """Register new footage and attach it to briefs. Returns list of (path, video_id, method)."""
    found = []
    with db.tx() as con:
        known = {r["path"] for r in con.execute("SELECT path FROM footage")}
        for p in candidates():
            rp = paths.rel(p)
            if rp in known:
                continue
            if stable_wait:
                s1 = p.stat().st_size
                time.sleep(stable_wait)
                if p.stat().st_size != s1:
                    continue  # still uploading/copying
            vid, method = match(con, p)
            con.execute("INSERT INTO footage(path, sha256, size, video_id, discovered_at, status, match_method) VALUES (?,?,?,?,?,?,?)",
                        (rp, sha256(p), p.stat().st_size, vid, db.now(), "matched" if vid else "unmatched", method))
            protect(p)
            if not vid:
                db.flag(con, None, "unmatched_footage", f"{rp}: {method}. Rename it to start with the video ID.", "needs_human")
                found.append((rp, None, method))
                continue
            row = db.get_video(con, vid)
            if row["raw_path"] and row["raw_path"] != rp:
                db.flag(con, vid, "duplicate_footage", f"New footage {rp} replaces {row['raw_path']} as the source (old file kept).", "check")
            st = row["status"]
            if st == "SCRIPTED":
                db.transition(con, vid, "READY_TO_FILM", "ingest", "script implicitly approved: footage arrived")
                st = "READY_TO_FILM"
            if st == "READY_TO_FILM":
                db.transition(con, vid, "FILMED", "ingest", f"footage {rp} ({method})", raw_path=rp)
            elif st in ("FILMED", "REVIEW"):
                if st == "REVIEW":
                    db.transition(con, vid, "FILMED", "ingest", "new footage uploaded during review")
                db.update_fields(con, vid, raw_path=rp)
            else:
                db.flag(con, vid, "late_footage", f"Footage {rp} arrived while video is {st}; not used.", "check")
            found.append((rp, vid, method))
    return found


def process(vid, actor="cut"):
    """Edit one FILMED video. Returns the EDL dict, raises on failure (status restored)."""
    with db.tx() as con:
        row = db.get_video(con, vid)
        if row["status"] != "FILMED" or not row["raw_path"]:
            raise RuntimeError(f"{vid} is {row['status']} (needs FILMED with footage)")
        brief = db.brief_of(row)
        db.transition(con, vid, "EDITING", actor, "edit started")
        cur = con.execute("INSERT INTO jobs(video_id, kind, status, started_at) VALUES (?,?,?,?)", (vid, "edit", "running", db.now()))
        job = cur.lastrowid
    raw = paths.ROOT / row["raw_path"]
    try:
        edl = pipeline.edit(vid, raw, brief, row["template"])
    except Exception as e:
        L.exception("edit failed for %s", vid)
        with db.tx() as con:
            db.transition(con, vid, "FILMED", actor, f"edit failed: {str(e)[:200]}")
            db.flag(con, vid, "edit_failed", str(e)[:1000], "error")
            con.execute("UPDATE jobs SET status='failed', finished_at=?, detail=? WHERE id=?", (db.now(), str(e)[:2000], job))
            con.execute("UPDATE footage SET attempts=attempts+1, last_error=? WHERE path=?", (str(e)[:500], row["raw_path"]))
        raise
    with db.tx() as con:
        con.execute("UPDATE jobs SET status='done', finished_at=?, detail=? WHERE id=?", (db.now(), json.dumps(edl["qc"]), job))
        if edl["qc"]["status"] == "fail":
            db.transition(con, vid, "FILMED", actor, "QC failed")
            db.flag(con, vid, "qc_failed", "; ".join(edl["qc"]["fails"]), "error")
        else:
            db.transition(con, vid, "REVIEW", actor, f"exported {edl['output']} (QC {edl['qc']['status']})",
                          output_path=edl["output"], transcript_path=paths.rel(paths.WORK / vid / "transcript.json") if edl["transcript_engine"] else None)
            for w in edl["qc"]["warnings"]:
                db.flag(con, vid, "qc_warning", w, "check")
        for f in edl["flags"]:
            db.flag(con, vid, f["kind"], f["message"], "needs_human" if f["kind"] == "needs_human" else "check")
    return edl


def process_pending(max_attempts=None):
    max_attempts = max_attempts or config.editing()["watch"]["max_attempts"]
    done, failed = [], []
    with db.tx() as con:
        rows = con.execute("SELECT v.id, f.attempts FROM videos v LEFT JOIN footage f ON f.path=v.raw_path "
                           "WHERE v.status='FILMED' AND v.raw_path IS NOT NULL ORDER BY v.date, v.slot").fetchall()
    for r in rows:
        if (r["attempts"] or 0) >= max_attempts:
            continue
        try:
            done.append(process(r["id"]))
        except Exception as e:
            failed.append((r["id"], str(e)[:300]))
    return done, failed


def watch(poll=None, once=False):
    poll = poll or config.editing()["watch"]["poll_seconds"]
    L.info("watching %s every %ss", paths.RAW, poll)
    print(f"Watching {paths.rel(paths.RAW)}/ every {poll}s. Ctrl+C to stop.")
    while True:
        for rp, vid, method in scan(stable_wait=2.0):
            print(f"  new footage {rp} -> {vid or 'UNMATCHED'} ({method})")
        done, failed = process_pending()
        for e in done:
            print(f"  edited {e['video_id']} -> {e['output']} (QC {e['qc']['status']})")
        for vid, err in failed:
            print(f"  FAILED {vid}: {err}")
        if once:
            return
        time.sleep(poll)
