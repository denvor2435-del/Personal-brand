"""Approval, publishing queue and Instagram publishing.

Default mode is a MANUAL queue (calendar/publishing-queue.md) you copy into Meta Business Suite's
scheduler. Automatic publishing through the Instagram Graph API needs BOTH brand.posting.auto_publish
= true and DNVR_AUTO_PUBLISH=true, plus credentials; only APPROVED/SCHEDULED videos are ever sent."""
import json
import os
import shutil
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config, db, log, paths, tz

L = log.get("publish")
GRAPH = "https://graph.facebook.com"


# ---------- approval ----------
def approve_script(vid, actor="founder", note=""):
    with db.tx() as con:
        db.transition(con, vid, "READY_TO_FILM", actor, note or "script approved")


def reject_script(vid, note, actor="founder"):
    with db.tx() as con:
        db.transition(con, vid, "IDEA", actor, f"script rejected: {note}")
        db.flag(con, vid, "script_rejected", note, "needs_human")


def approve_video(vid, actor="founder", note=""):
    with db.tx() as con:
        row = db.get_video(con, vid)
        if row["status"] != "REVIEW" or not row["output_path"]:
            raise db.TransitionError(f"{vid} is {row['status']}, nothing to approve")
        src = paths.ROOT / row["output_path"]
        paths.APPROVED.mkdir(exist_ok=True)
        dst = paths.APPROVED / src.name
        if not dst.exists():
            shutil.copy2(src, dst)
        db.transition(con, vid, "APPROVED", actor, note or "video approved", approved_path=paths.rel(dst))
        con.execute("UPDATE flags SET resolved=1 WHERE video_id=? AND resolved=0 AND severity!='error'", (vid,))


def reject_video(vid, note, action="reedit", actor="founder"):
    to = {"reedit": "FILMED", "reshoot": "READY_TO_FILM"}[action]
    with db.tx() as con:
        db.transition(con, vid, to, actor, f"video rejected ({action}): {note}")
        db.flag(con, vid, "video_rejected", f"{action}: {note}", "needs_human")
        if action == "reedit":
            con.execute("UPDATE footage SET attempts=0 WHERE path=(SELECT raw_path FROM videos WHERE id=?)", (vid,))


# ---------- queue ----------
def _slot_times(d: date):
    p = config.brand()["posting"]
    return [tz.local(d, t, p["publish_times_tz"]).astimezone(tz.UTC) for t in p["publish_times"]]


def build_queue(start: date = None, days=7):
    """Give every APPROVED video the next free publishing slot; write manual queue files."""
    start = start or (tz.now_utc().astimezone(tz.ET).date())
    now = tz.now_utc()
    with db.tx() as con:
        taken = {r["scheduled_at"] for r in con.execute("SELECT scheduled_at FROM videos WHERE status='SCHEDULED'")}
        todo = con.execute("SELECT * FROM videos WHERE status='APPROVED' ORDER BY date, slot").fetchall()
        free = [t for i in range(days) for t in _slot_times(start + timedelta(days=i))
                if t > now + timedelta(minutes=30) and t.isoformat() not in taken]
        assigned = []
        regular = []
        for row in todo:  # bonus videos keep their own publish time instead of taking a regular slot
            br = db.brief_of(row)
            if br.get("bonus") and br.get("publish_time_et"):
                t = tz.local(date.fromisoformat(br["date"]), br["publish_time_et"], "America/New_York").astimezone(tz.UTC)
                if t > now and t.isoformat() not in taken:
                    db.transition(con, row["id"], "SCHEDULED", "ops", f"bonus queued for {tz.fmt3(t)}", scheduled_at=t.isoformat())
                    assigned.append(row["id"])
                    continue
            regular.append(row)
        todo = regular
        for row, t in zip(todo, free):
            db.transition(con, row["id"], "SCHEDULED", "ops", f"queued for {tz.fmt3(t)}", scheduled_at=t.isoformat())
            assigned.append(row["id"])
        if len(todo) > len(free):
            L.warning("%s approved videos did not fit in the next %s days", len(todo) - len(free), days)
    write_queue_files()
    return assigned


def queue_rows():
    with db.tx() as con:
        return con.execute("SELECT * FROM videos WHERE status='SCHEDULED' ORDER BY scheduled_at").fetchall()


def write_queue_files():
    rows = queue_rows()
    items = []
    for r in rows:
        br = db.brief_of(r)
        t = tz.parse_iso(r["scheduled_at"])
        caption = br.get("caption", "")
        tags = br.get("hashtags") or []
        if tags:
            caption += "\n\n" + " ".join(h if h.startswith("#") else "#" + h for h in tags)
        items.append({"video_id": r["id"], "funnel": r["funnel"], "title": r["title"], "file": r["approved_path"],
                      "scheduled_utc": r["scheduled_at"], "when": tz.fmt3(t), "caption": caption, "cta": br.get("cta"),
                      "platforms": ["instagram_reels", *config.brand()["posting"]["secondary_platforms"]]})
    paths.CALENDAR.mkdir(exist_ok=True)
    (paths.CALENDAR / "publishing-queue.json").write_text(json.dumps({"generated_at": db.now(), "items": items}, indent=2, ensure_ascii=False) + "\n")
    md = ["# Publishing queue (you post these yourself)", "",
          "For each video: post or schedule it on Instagram (Meta Business Suite > Planner > Create reel > Schedule),",
          "then TikTok and YouTube Shorts with the same file and caption. Once it's live, mark it published:",
          "`./dnvr published <video_id> --url <reel url>` or the Mark published button in the dashboard.", ""]
    for it in items:
        md += [f"## {it['when']}", f"**{it['video_id']}** · {it['funnel']} · {it['title']}", f"- File: `{it['file']}`",
               "- [ ] Instagram Reels  - [ ] TikTok  - [ ] YouTube Shorts  - [ ] Marked published",
               "- Caption:", "", "```", it["caption"], "```", ""]
    (paths.CALENDAR / "publishing-queue.md").write_text("\n".join(md), encoding="utf-8")
    return items


def mark_published(vid, url=None, media_id=None, actor="founder"):
    with db.tx() as con:
        row = db.get_video(con, vid)
        src = paths.ROOT / (row["approved_path"] or row["output_path"])
        paths.PUBLISHED.mkdir(exist_ok=True)
        dst = paths.PUBLISHED / src.name
        if src.exists() and not dst.exists():
            shutil.move(str(src), dst)
        ids = json.loads(row["platform_ids"] or "{}")
        if url:
            ids["instagram_url"] = url
        if media_id:
            ids["instagram_media_id"] = media_id
        db.transition(con, vid, "PUBLISHED", actor, f"published {url or media_id or ''}",
                      published_path=paths.rel(dst), published_at=db.now(), platform_ids=json.dumps(ids))


# ---------- Instagram Graph API (automatic mode) ----------
def auto_enabled():
    p = config.brand()["posting"]
    return (p.get("publishing_mode", "manual") == "auto" and bool(p.get("auto_publish"))
            and os.environ.get("DNVR_AUTO_PUBLISH", "").lower() == "true")


def _creds():
    tok, uid = os.environ.get("IG_ACCESS_TOKEN"), os.environ.get("IG_USER_ID")
    ver = os.environ.get("META_GRAPH_VERSION", "v21.0")
    if not tok or not uid:
        raise RuntimeError("IG_ACCESS_TOKEN and IG_USER_ID must be set in .env for automatic publishing")
    return tok, uid, ver


def _req(method, url, params=None, data=None, headers=None, attempts=3):
    last = None
    for i in range(attempts):
        try:
            if params:
                url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
            req = urllib.request.Request(url, method=method, data=data, headers=headers or {})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode()[:500]
            if e.code in (400, 401, 403):
                raise RuntimeError(f"Graph API {e.code}: {body}")
            last = f"{e.code}: {body}"
        except Exception as e:
            last = str(e)
        time.sleep(2 ** i)
    raise RuntimeError(f"Graph API request failed after {attempts} attempts: {last}")


def publish_limit_ok():
    tok, uid, ver = _creds()
    r = _req("GET", f"{GRAPH}/{ver}/{uid}/content_publishing_limit", {"fields": "config,quota_usage", "access_token": tok})
    d = (r.get("data") or [{}])[0]
    total = (d.get("config") or {}).get("quota_total")
    return total is None or d.get("quota_usage", 0) < total, d


def publish_instagram(vid):
    """Resumable upload of the local file as a Reel, wait for processing, publish. UNTESTED without credentials."""
    tok, uid, ver = _creds()
    with db.tx() as con:
        row = db.get_video(con, vid)
    if row["status"] != "SCHEDULED":
        raise RuntimeError(f"{vid} is {row['status']}: only SCHEDULED (approved) videos can be published")
    f = paths.ROOT / row["approved_path"]
    br = db.brief_of(row)
    caption = br.get("caption", "") + ("\n\n" + " ".join(br.get("hashtags", [])) if br.get("hashtags") else "")
    ok, quota = publish_limit_ok()
    if not ok:
        raise RuntimeError(f"Instagram publishing quota reached: {quota}")
    c = _req("POST", f"{GRAPH}/{ver}/{uid}/media",
             {"media_type": "REELS", "upload_type": "resumable", "caption": caption, "share_to_feed": "true", "access_token": tok})
    cid = c["id"]
    data = f.read_bytes()
    _req("POST", f"https://rupload.facebook.com/ig-api-upload/{ver}/{cid}", data=data,
         headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(len(data))})
    for _ in range(60):
        st = _req("GET", f"{GRAPH}/{ver}/{cid}", {"fields": "status_code,status", "access_token": tok})
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") == "ERROR":
            raise RuntimeError(f"Instagram processing error: {st}")
        time.sleep(10)
    else:
        raise RuntimeError("Instagram processing timed out")
    pub = _req("POST", f"{GRAPH}/{ver}/{uid}/media_publish", {"creation_id": cid, "access_token": tok})
    media = _req("GET", f"{GRAPH}/{ver}/{pub['id']}", {"fields": "permalink", "access_token": tok})
    mark_published(vid, url=media.get("permalink"), media_id=pub["id"], actor="ops-auto")
    return media


def publish_due():
    """Called on a timer. Auto mode publishes due items; manual mode lists what to post now."""
    now = tz.now_utc()
    due = [r for r in queue_rows() if tz.parse_iso(r["scheduled_at"]) <= now]
    if not due:
        return {"mode": "auto" if auto_enabled() else "manual", "due": []}
    if not auto_enabled():
        return {"mode": "manual", "due": [r["id"] for r in due],
                "message": "Due now: post these yourself, then run ./dnvr published <id> --url <url> (or use the dashboard)."}
    results = []
    for r in due:
        try:
            results.append({"id": r["id"], "ok": True, "permalink": publish_instagram(r["id"]).get("permalink")})
        except Exception as e:
            L.error("publish %s failed: %s", r["id"], e)
            with db.tx() as con:
                db.flag(con, r["id"], "publish_failed", str(e)[:500], "error")
            results.append({"id": r["id"], "ok": False, "error": str(e)[:300]})
    return {"mode": "auto", "due": results}
