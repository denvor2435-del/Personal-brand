"""Local content dashboard: python3 dashboard/server.py (or ./dnvr dashboard). Standard library only.

Binds to 127.0.0.1. Every state-changing request must carry the header `X-DNVR-Client: 1`, which
browsers cannot send cross-site without a CORS preflight (that we never approve), so other websites
can't drive it. Set DASHBOARD_TOKEN in .env to also require a token."""
import json
import mimetypes
import os
import re
import sys
import threading
import traceback
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dnvr import analytics, briefing, briefs, calendar_ops, config, db, paths, publishing, tz  # noqa: E402
from dnvr.editor import ingest  # noqa: E402

config.load_env()
STATIC = Path(__file__).resolve().parent / "static"
MEDIA_DIRS = {"finished": paths.FINISHED, "approved": paths.APPROVED, "published": paths.PUBLISHED}
SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")
MAX_UPLOAD = 8 * 1024 ** 3
_jobs = {}


def today():
    return tz.now_utc().astimezone(tz.UK).date()


def video_summary(r, con):
    br = db.brief_of(r)
    flags = [dict(f) for f in db.open_flags(con, r["id"])]
    job = con.execute("SELECT status, started_at, finished_at, detail FROM jobs WHERE video_id=? ORDER BY id DESC LIMIT 1", (r["id"],)).fetchone()
    return {"id": r["id"], "date": r["date"], "slot": r["slot"], "funnel": r["funnel"], "status": r["status"], "title": r["title"],
            "template": r["template"], "hook": (br.get("hook") or {}).get("spoken"), "inspiration": br.get("inspiration"),
            "output_path": r["output_path"], "approved_path": r["approved_path"], "published_path": r["published_path"],
            "scheduled": tz.fmt3(tz.parse_iso(r["scheduled_at"])) if r["scheduled_at"] else None,
            "flags": flags, "job": dict(job) if job else None, "editing_now": _jobs.get(r["id"]) == "running"}


def api_state(q):
    d = q.get("date", [today().isoformat()])[0]
    with db.tx() as con:
        rows = con.execute("SELECT * FROM videos WHERE date=? ORDER BY slot", (d,)).fetchall()
        counts = {r["status"]: r["n"] for r in con.execute("SELECT status, COUNT(*) n FROM videos GROUP BY status")}
        review = con.execute("SELECT * FROM videos WHERE status='REVIEW' ORDER BY date, slot").fetchall()
        unmatched = [dict(r) for r in con.execute("SELECT path, match_method FROM footage WHERE status='unmatched'")]
        dates = [r["date"] for r in con.execute("SELECT DISTINCT date FROM videos ORDER BY date DESC LIMIT 30")]
        return {"date": d, "videos": [video_summary(r, con) for r in rows], "counts": counts, "statuses": db.STATUSES,
                "review": [video_summary(r, con) for r in review], "unmatched_footage": unmatched, "dates": dates,
                "niche": config.brand()["active_niche"], "per_day": config.brand()["posting"]["videos_per_day"]}


def api_video(vid):
    with db.tx() as con:
        r = db.get_video(con, vid)
        out = video_summary(r, con)
        out["brief"] = db.brief_of(r)
        out["events"] = [dict(e) for e in con.execute("SELECT * FROM events WHERE video_id=? ORDER BY id", (vid,))]
    if r["output_path"]:
        edl = (paths.ROOT / r["output_path"]).with_suffix(".json")
        if edl.exists():
            out["edl"] = json.loads(edl.read_text())
    return out


def api_calendar():
    d = today()
    plan = calendar_ops.plan_filming(d, 7)
    prot = [{"name": p["name"], "when": tz.fmt3(p["start"]), "end_uk": p["end"].astimezone(tz.UK).strftime("%H:%M"), "kind": p["kind"]}
            for p in calendar_ops.protected(d, 7) if d <= p["start"].astimezone(tz.UK).date() < d + timedelta(days=7)]
    queue = publishing.write_queue_files()
    return {"filming": plan, "protected": sorted(prot, key=lambda x: x["when"]), "queue": queue,
            "busy_age_hours": calendar_ops.busy_age_hours(), "dst_mismatch": [str(d + timedelta(days=i)) for i in range(7) if tz.dst_mismatch(d + timedelta(days=i))],
            "auto_publish": publishing.auto_enabled()}


def api_analytics():
    ins = analytics.analyse()
    with db.tx() as con:
        leads = [dict(r) for r in con.execute("SELECT * FROM leads ORDER BY id DESC LIMIT 200")]
    return {**ins, "leads": leads}


def api_niche():
    act = config.brand()["active_niche"]
    return {"active": act, "niches": config.list_niches(), "current": config.niche(act)}


def api_references(q):
    d = q.get("date", [today().isoformat()])[0]
    f = paths.RESEARCH / d / "references.json"
    return json.loads(f.read_text()) if f.exists() else {"date": d, "references": [], "queries": []}


def run_edit(vid):
    _jobs[vid] = "running"
    try:
        ingest.process(vid, actor="dashboard")
        _jobs[vid] = "done"
    except Exception as e:
        _jobs[vid] = f"failed: {e}"


class H(BaseHTTPRequestHandler):
    server_version = "DNVRDashboard/0.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _authorised(self):
        if self.headers.get("X-DNVR-Client") != "1":
            return False
        tok = os.environ.get("DASHBOARD_TOKEN")
        return not tok or self.headers.get("X-DNVR-Token") == tok

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                return self._file(STATIC / "index.html")
            if u.path.startswith("/static/"):
                f = (STATIC / u.path[len("/static/"):]).resolve()
                if STATIC.resolve() not in f.parents:
                    return self._send(404, {"error": "not found"})
                return self._file(f)
            if u.path.startswith("/media/"):
                _, _, kind, name = u.path.split("/", 3)
                base = MEDIA_DIRS.get(kind)
                f = (base / unquote(name)).resolve() if base else None
                if not f or base.resolve() not in f.parents or not f.exists():
                    return self._send(404, {"error": "not found"})
                return self._file(f, ranged=True)
            routes = {"/api/state": lambda: api_state(q), "/api/calendar": api_calendar, "/api/analytics": api_analytics,
                      "/api/niche": api_niche, "/api/references": lambda: api_references(q),
                      "/api/briefing": lambda: {"text": briefing.build(today())[1]}}
            if u.path in routes:
                return self._send(200, routes[u.path]())
            m = re.fullmatch(r"/api/video/(DNVR-\d{8}-\d{2})", u.path)
            if m:
                return self._send(200, api_video(m.group(1)))
            self._send(404, {"error": "not found"})
        except KeyError as e:
            self._send(404, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            self._send(500, {"error": str(e)})

    def do_POST(self):
        if not self._authorised():
            return self._send(403, {"error": "missing X-DNVR-Client header or token"})
        u = urlparse(self.path)
        try:
            b = self._body()
            m = re.fullmatch(r"/api/video/(DNVR-\d{8}-\d{2})/(\w[\w-]*)", u.path)
            if m:
                vid, action = m.groups()
                if action == "approve-script":
                    publishing.approve_script(vid, actor="dashboard")
                elif action == "reject-script":
                    publishing.reject_script(vid, b.get("note") or "rejected in dashboard", actor="dashboard")
                elif action == "approve-video":
                    publishing.approve_video(vid, actor="dashboard")
                elif action == "reject-video":
                    publishing.reject_video(vid, b.get("note") or "rejected in dashboard", b.get("action", "reedit"), actor="dashboard")
                elif action == "process":
                    if _jobs.get(vid) == "running":
                        return self._send(409, {"error": "already editing"})
                    threading.Thread(target=run_edit, args=(vid,), daemon=True).start()
                elif action == "published":
                    publishing.mark_published(vid, url=b.get("url"), actor="dashboard")
                elif action == "metrics":
                    analytics.add_metrics(vid, b.get("platform", "instagram"), "dashboard",
                                          **{k: float(v) for k, v in b.items() if k in db.METRIC_FIELDS and v not in ("", None)})
                else:
                    return self._send(404, {"error": "unknown action"})
                return self._send(200, {"ok": True})
            if u.path == "/api/niche":
                if b.get("set"):
                    config.set_niche(b["set"])
                if b.get("new"):
                    config.new_niche(b["new"], b.get("name"), b.get("short_name"), b.get("who"))
                if b.get("update"):
                    config.update_niche(config.brand()["active_niche"], b["update"])
                return self._send(200, api_niche())
            if u.path == "/api/leads":
                if b.get("id"):
                    analytics.update_lead(int(b["id"]), **{k: b[k] for k in ("qualified", "appointment", "client", "revenue", "notes") if k in b})
                else:
                    analytics.add_lead(b.get("video_id") or None, b.get("platform", "instagram"), b.get("ref", ""), bool(b.get("qualified")),
                                       bool(b.get("appointment")), bool(b.get("client")), float(b.get("revenue") or 0), b.get("notes", ""))
                return self._send(200, {"ok": True})
            if u.path == "/api/queue":
                return self._send(200, {"scheduled": publishing.build_queue()})
            if u.path == "/api/scan":
                return self._send(200, {"found": ingest.scan()})
            self._send(404, {"error": "not found"})
        except (db.TransitionError, KeyError, ValueError, SystemExit) as e:
            self._send(400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            self._send(500, {"error": str(e)})

    def do_PUT(self):
        """Raw footage upload: PUT /api/upload?video_id=...&filename=... with the file as the body."""
        if not self._authorised():
            return self._send(403, {"error": "forbidden"})
        u = urlparse(self.path)
        if u.path != "/api/upload":
            return self._send(404, {"error": "not found"})
        q = parse_qs(u.query)
        vid = q.get("video_id", [""])[0]
        name = SAFE_NAME.sub("_", Path(q.get("filename", ["upload.mp4"])[0]).name)
        if not re.fullmatch(r"DNVR-\d{8}-\d{2}", vid):
            return self._send(400, {"error": "bad video_id"})
        ext = Path(name).suffix.lower()
        if ext not in config.editing()["video_extensions"]:
            return self._send(400, {"error": f"unsupported file type {ext}"})
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_UPLOAD:
            return self._send(400, {"error": "empty or too large"})
        paths.RAW.mkdir(exist_ok=True)
        dest = paths.RAW / f"{vid}__{name}"
        i = 1
        while dest.exists():  # never overwrite footage
            dest = paths.RAW / f"{vid}__{Path(name).stem}-{i}{ext}"
            i += 1
        part = dest.with_suffix(dest.suffix + ".part")
        with open(part, "wb") as f:
            left = n
            while left:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if left:
            part.unlink(missing_ok=True)
            return self._send(400, {"error": "upload incomplete"})
        os.replace(part, dest)
        found = ingest.scan()
        return self._send(200, {"saved": paths.rel(dest), "matched": found})

    def _file(self, f: Path, ranged=False):
        if not f.exists() or not f.is_file():
            return self._send(404, {"error": "not found"})
        size = f.stat().st_size
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        rng = self.headers.get("Range") if ranged else None
        start, end = 0, size - 1
        if rng and (m := re.match(r"bytes=(\d*)-(\d*)", rng)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        with open(f, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = fh.read(min(1 << 20, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                left -= len(chunk)


def serve(port=8765):
    with db.tx():
        pass
    httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
    print(f"DNVR dashboard on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
