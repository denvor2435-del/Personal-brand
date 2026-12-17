"""End-to-end and unit tests. Runs in an isolated temp copy of the project (no real data touched).

    python3 -m unittest discover -s tests -v
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="dnvr-test-"))
for d in ("config", "editing-templates", "workflows", "dashboard"):
    shutil.copytree(SRC / d, TMP / d)
shutil.copytree(SRC / "editing-assets" / "fonts", TMP / "editing-assets" / "fonts")
_sch = json.loads((TMP / "config" / "schedule.json").read_text())  # fixed test schedule, independent of live config
_sch["filming"]["preferred_windows"] = [
    {"days": ["Sat"], "start": "08:30", "end": "11:30", "tz": "Europe/London"},
    {"days": ["Mon", "Tue", "Wed", "Thu", "Fri"], "start": "18:00", "end": "21:30", "tz": "Europe/London"}]
(TMP / "config" / "schedule.json").write_text(json.dumps(_sch))
for d in ("raw-footage", "editing-assets/music", "editing-assets/broll", "content-scripts", "research"):
    (TMP / d).mkdir(parents=True, exist_ok=True)
shutil.copy(SRC / "research" / "pain-points.json", TMP / "research" / "pain-points.json")
os.environ["DNVR_ROOT"] = str(TMP)
os.environ["DNVR_DB"] = str(TMP / "data" / "test.db")
os.environ.pop("DNVR_AUTO_PUBLISH", None)
sys.path.insert(0, str(SRC / "scripts"))

from dnvr import analytics, briefing, briefs, calendar_ops, config, db, painpoints, paths, publishing, research, tz, workflow  # noqa: E402
from dnvr.editor import pipeline  # noqa: E402
from dnvr.editor import cuts, ff, ingest, qc  # noqa: E402

DAY = "2026-12-10"
D = date.fromisoformat(DAY)


def make_brief(slot, funnel, fmt="talking-head", **over):
    words = ("If you run a snow removal company, your phone rings most when your crews are out. "
             "That's the moment a property manager calls three companies and books whoever answers first. "
             "So the question isn't whether you get calls. It's how many you miss while you're plowing. "
             "Comment STORM and I'll show you what answering every call looks like.")
    b = {
        "video_id": f"DNVR-{DAY.replace('-', '')}-{slot:02d}", "date": DAY, "slot": slot, "funnel_stage": funnel,
        "niche": "snow-removal", "format": fmt,
        "inspiration": {"url": None, "note": "original idea for tests", "metrics": {"verified": False}},
        "why_it_works": "Names a loss the owner already feels.", "target_audience": "Snow removal owners",
        "title": f"Test video {slot}", "hook": {"spoken": "If you run a snow removal company, listen up.",
                                               "on_screen_text": "Missing calls mid-storm?", "visual_hook": "Phone ringing on a dashboard"},
        "script": [{"section": "hook", "line": words}], "shot_list": [{"description": "to camera"}],
        "broll": [{"description": "website on phone", "tags": ["website"]}],
        "editing_instructions": "standard", "estimated_duration_s": 25, "caption": "Test caption", "hashtags": ["#snowremoval"],
        "cta": "Comment STORM", "business_outcome": "Qualified DMs", "claims": []}
    b.update(over)
    return b


def write_day():
    out = TMP / "content-scripts" / DAY
    out.mkdir(parents=True, exist_ok=True)
    mix = ["TOFU"] * 4 + ["MOFU"] * 3 + ["BOFU"]
    for i, f in enumerate(mix, 1):
        b = make_brief(i, f)
        (out / f"{b['video_id']}.json").write_text(json.dumps(b))


def synth_footage(path, dur=20):
    """Tone bursts stand in for speech: 0.5-3.0 (abandoned take), 4.2-10.0, 11.0-18.5."""
    expr = "0.4*sin(2*PI*220*t)*(between(t,0.5,3.0)+between(t,4.2,10.0)+between(t,11.0,18.5))"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate=30:duration={dur}",
                    "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=48000:d={dur}", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", "-shortest", str(path)], check=True)
    def seg(s, e, text):
        toks = text.split()
        step = (e - s) / len(toks)
        return {"start": s, "end": e, "text": text,
                "words": [{"start": s + i * step, "end": s + (i + 1) * step - 0.05, "word": w} for i, w in enumerate(toks)]}
    tr = {"engine": "test-sidecar", "segments": [
        seg(0.5, 3.0, "If you run a snow removal company"),
        seg(4.2, 10.0, "If you run a snow removal company your phone rings most when crews are out"),
        seg(11.0, 18.5, "um your website loses property managers at night so fix the quote form first")]}
    Path(str(path) + ".transcript.json").write_text(json.dumps(tr))


def synth_assets():
    music = TMP / "editing-assets" / "music" / "test-tone.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=330:duration=30", str(music)], check=True)
    (TMP / "editing-assets" / "music" / "licenses.json").write_text(json.dumps({"tracks": [
        {"file": "test-tone.wav", "title": "Generated tone", "licence": "own (generated for tests)", "moods": ["minimal"], "platforms_ok": ["instagram"]},
        {"file": "missing.mp3", "licence": "x"}]}))
    broll = TMP / "editing-assets" / "broll" / "site.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x4C8DFF:size=1920x1080:rate=30:duration=5",
                    "-c:v", "libx264", "-preset", "ultrafast", str(broll)], check=True)
    (TMP / "editing-assets" / "broll" / "index.json").write_text(json.dumps({"clips": [
        {"file": "site.mp4", "tags": ["website", "quote"], "licence": "own"}, {"file": "nolicence.mp4", "tags": ["website"]}]}))


class T01Timezones(unittest.TestCase):
    def test_dst(self):
        self.assertEqual(tz.uk_us_gap_hours(date(2026, 12, 8)), 5)
        self.assertEqual(tz.uk_us_gap_hours(date(2026, 10, 28)), 4)   # UK back 25 Oct, US 1 Nov
        self.assertEqual(tz.uk_us_gap_hours(date(2026, 3, 15)), 4)    # US forward 8 Mar, UK 29 Mar
        self.assertTrue(tz.dst_mismatch(date(2026, 3, 20)))
        self.assertFalse(tz.dst_mismatch(date(2026, 7, 1)))

    def test_fmt(self):
        t = tz.local(date(2026, 12, 8), "14:00", "Europe/London")
        self.assertIn("09:00 ET", tz.fmt3(t))
        self.assertIn("08:00 CT", tz.fmt3(t))
        t = tz.local(date(2026, 7, 1), "14:00", "Europe/London")
        self.assertIn("09:00 ET", tz.fmt3(t))
        late = tz.local(date(2026, 12, 8), "02:00", "Europe/London")
        self.assertIn("(Mon)", tz.fmt3(late))


class T02Briefs(unittest.TestCase):
    def test_valid(self):
        e, w = briefs.validate(make_brief(1, "TOFU"))
        self.assertEqual(e, [], e)

    def test_example_file_valid(self):
        e, _ = briefs.validate(json.loads((SRC / "workflows" / "brief-example.json").read_text()))
        self.assertEqual(e, [])

    def test_fabrication_guards(self):
        b = make_brief(1, "TOFU", inspiration={"url": "https://www.instagram.com/reel/abc/", "found_via": "q",
                                              "metrics": {"verified": False, "views": 1200000}})
        self.assertTrue(any("verified" in x for x in briefs.validate(b)[0]))
        b = make_brief(1, "TOFU", script=[{"section": "story", "line": "We helped a plow company double revenue. " * 4}])
        self.assertTrue(any("client-result" in x for x in briefs.validate(b)[0]))
        b = make_brief(1, "TOFU", script=[{"section": "story", "line": "78% of owners miss calls during storms and that costs them " * 2}])
        self.assertTrue(any("claims" in x for x in briefs.validate(b)[0]))
        b = make_brief(1, "TOFU", inspiration={"url": "not a url", "found_via": "x"})
        self.assertTrue(any("valid" in x for x in briefs.validate(b)[0]))
        b = make_brief(1, "TOFU", inspiration={"url": None})
        self.assertTrue(any("note" in x for x in briefs.validate(b)[0]))

    def test_day_mix(self):
        bad = [make_brief(i, "TOFU") for i in range(1, 9)]
        errs, _ = briefs.validate_day(bad)
        self.assertTrue(any("MOFU" in e for e in errs))


class T03Calendar(unittest.TestCase):
    def setUp(self):
        calendar_ops.save_busy([], "test")

    def test_protected_and_busy(self):
        wed = date(2026, 12, 9)
        calendar_ops.save_busy([{"start": "2026-12-09T18:00:00+00:00", "end": "2026-12-09T19:30:00+00:00", "summary": "Shift"}], "test")
        slots = calendar_ops.free_slots(wed, 90)
        self.assertTrue(slots)
        self.assertEqual(slots[0][0].astimezone(tz.UK).strftime("%H:%M"), "19:45")
        prot = calendar_ops.protected(wed, 1)
        self.assertTrue(any(p["name"] == "Cold calling" and p["start"].astimezone(tz.UK).strftime("%H:%M") == "14:00" for p in prot))

    def test_sales_call_protected(self):
        calendar_ops.save_busy([{"start": "2026-12-12T09:00:00+00:00", "end": "2026-12-12T09:30:00+00:00", "summary": "Sales call - plow co"}], "test")
        p = calendar_ops.protected(date(2026, 12, 12), 1)
        self.assertTrue(any(x["kind"] == "appointment" for x in p))
        s = calendar_ops.free_slots(date(2026, 12, 12), 90)  # Sat window 08:30-11:30, call 09:00-09:30 (+15 buffer)
        self.assertEqual(s[0][0].astimezone(tz.UK).strftime("%H:%M"), "09:45")

    def test_no_slot(self):
        calendar_ops.save_busy([{"start": "2026-12-09T17:00:00+00:00", "end": "2026-12-09T22:00:00+00:00", "summary": "Shift"}], "test")
        self.assertEqual(calendar_ops.free_slots(date(2026, 12, 9), 90), [])

    def test_ics(self):
        ics = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART;TZID=America/New_York:20261210T100000\r\nDTEND;TZID=America/New_York:20261210T110000\r\n"
               "SUMMARY:Discovery call\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nDTSTART:20261211T120000Z\r\nDTEND:20261211T130000Z\r\nSUMMARY:Gym\r\nRRULE:FREQ=WEEKLY\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        ev, rec = calendar_ops.parse_ics(ics)
        self.assertEqual(len(ev), 2)
        self.assertEqual(rec, 1)
        self.assertEqual(tz.parse_iso(ev[0]["start"]).astimezone(tz.UK).strftime("%H:%M"), "15:00")


class T04Cuts(unittest.TestCase):
    def test_retake_and_timeline(self):
        segs = [{"text": "If you run a snow company", "start": 0, "end": 2}, {"text": "If you run a snow company listen", "start": 3, "end": 6}]
        self.assertEqual(cuts.detect_retakes(segs), {0})
        tl = cuts.Timeline([(1.0, 2.0), (5.0, 7.0)])
        self.assertEqual(tl.duration, 3.0)
        self.assertAlmostEqual(tl.map(5.5), 1.5)
        self.assertIsNone(tl.map(3.0))


class T04bSubtitles(unittest.TestCase):
    def test_ass_fields(self):
        from dnvr.editor import subtitles
        tpl = json.loads((TMP / "editing-templates" / "direct-response.json").read_text())
        f = TMP / "t.ass"
        words = [{"start": 0.2 * i, "end": 0.2 * i + 0.18, "word": w} for i, w in enumerate("one two three four".split())]
        subtitles.build(f, tpl, config.brand(), config.editing()["safe_zone"], words, 8.0, "Hook, with comma", "Comment AUDIT")
        for line in f.read_text().splitlines():
            if line.startswith("Dialogue:"):
                text = line.split(",", 9)[9]
                self.assertFalse(text.startswith(("\\", "0)", "200)")), line)
                self.assertTrue(text.startswith("{") or text[0].isalnum(), line)


class T05EndToEnd(unittest.TestCase):
    """Brief -> approve -> footage -> CUT -> QC -> approve -> queue -> publish -> metrics -> leads -> analytics."""

    @classmethod
    def setUpClass(cls):
        write_day()
        synth_assets()

    def test_full_flow(self):
        rep = briefs.import_day(DAY)
        self.assertEqual(len(rep["imported"]), 8, rep)
        vid = f"DNVR-{DAY.replace('-', '')}-01"
        with db.tx() as con:
            self.assertEqual(db.get_video(con, vid)["status"], "SCRIPTED")
            with self.assertRaises(db.TransitionError):
                db.transition(con, vid, "PUBLISHED")
        publishing.approve_script(vid)

        raw = TMP / "raw-footage" / f"{vid}_take1.mp4"
        synth_footage(raw)
        before = raw.read_bytes()
        found = ingest.scan()
        self.assertEqual(found[0][1], vid)
        self.assertFalse(os.access(raw, os.W_OK) and os.geteuid() != 0)

        edl = ingest.process(vid)
        out = TMP / edl["output"]
        self.assertTrue(out.exists() and out.stat().st_size > 10000)
        self.assertEqual(raw.read_bytes(), before, "original footage changed")
        info = ff.probe(out)
        self.assertEqual((info["width"], info["height"], info["vcodec"], info["pix_fmt"], info["acodec"]), (1080, 1920, "h264", "yuv420p", "aac"))
        self.assertNotEqual(edl["qc"]["status"], "fail", edl["qc"])
        self.assertTrue(any(d["type"] == "retake_removed" for d in edl["decisions"]))
        self.assertTrue(any(d["type"] == "filler_removed" for d in edl["decisions"]))
        self.assertTrue(any(d["type"] == "music" for d in edl["decisions"]))
        self.assertTrue(any(d["type"] == "broll" for d in edl["decisions"]), edl["decisions"])
        self.assertLess(edl["output_duration"], 20)  # pauses and the retake were cut
        self.assertAlmostEqual(edl["qc"]["lufs"], -14, delta=2)
        self.assertTrue(out.with_suffix(".srt").exists())

        with db.tx() as con:
            self.assertEqual(db.get_video(con, vid)["status"], "REVIEW")
            self.assertTrue(db.open_flags(con, vid))

        # second edit never overwrites the first
        publishing.reject_video(vid, "tighter please", "reedit")
        edl2 = ingest.process(vid)
        self.assertNotEqual(edl2["output"], edl["output"])
        self.assertTrue(out.exists())

        publishing.approve_video(vid)
        ids = publishing.build_queue()  # from today: a fixed past date leaves no future slots
        self.assertEqual(ids, [vid])
        q = json.loads((TMP / "calendar" / "publishing-queue.json").read_text())
        self.assertEqual(q["items"][0]["video_id"], vid)
        self.assertIn("ET", q["items"][0]["when"])
        os.environ["DNVR_AUTO_PUBLISH"] = "true"   # even with the env lock open, manual mode never posts
        r = publishing.publish_due()
        os.environ.pop("DNVR_AUTO_PUBLISH")
        self.assertEqual(r["mode"], "manual")
        self.assertIn("Marked published", (TMP / "calendar" / "publishing-queue.md").read_text())

        publishing.mark_published(vid, url="https://www.instagram.com/reel/TEST/")
        self.assertTrue(list((TMP / "published-videos").glob(f"{vid}_*.mp4")))
        analytics.add_metrics(vid, views=1500, saves=40, shares=12, profile_visits=30, follows=9)
        analytics.add_lead(vid, ref="dm-1", qualified=True, appointment=True)
        ins = analytics.analyse()
        self.assertEqual(ins["totals"]["qualified_dms"], 1)
        self.assertGreater(ins["top"][0]["business_score"], 150)
        rep = analytics.weekly_report(D)
        self.assertIn("Qualified B2B DMs: 1", rep.read_text())

        out, text = briefing.build(D)
        self.assertIn("Today's videos (8/8)", text)

    def test_text_over_broll(self):
        vid = f"DNVR-{DAY.replace('-', '')}-08"
        with db.tx() as con:
            db.update_fields(con, vid, template="text-over-broll")
        publishing.approve_script(vid)
        raw = TMP / "raw-footage" / f"{vid}.mov"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30:duration=4",
                        "-c:v", "libx264", "-preset", "ultrafast", str(raw)], check=True)
        ingest.scan()
        edl = ingest.process(vid)
        self.assertGreater(edl["output_duration"], 5)
        self.assertNotEqual(edl["qc"]["status"], "fail", edl["qc"])

    def test_unmatched(self):
        (TMP / "raw-footage" / "random_clip.mp4").write_bytes(b"not a video")
        found = ingest.scan()
        self.assertTrue(any(v is None for _, v, _ in found))


class T06Workflow(unittest.TestCase):
    def test_resumable(self):
        d = date(2026, 12, 20)
        res, out = workflow.run(d)
        st = {s: x for s, x, _ in res}
        self.assertEqual(st["viral_scripts"], "WAITING")
        state = workflow.get_state(d)
        self.assertIn("ops_check", state)
        res2, _ = workflow.run(d)
        self.assertIn("already done", dict((s, x) for s, _, x in res2)["filming_schedule"])
        self.assertTrue(out.exists())


class T07Niche(unittest.TestCase):
    def test_switch(self):
        old, new = config.set_niche("garage-floor-coating")
        self.assertEqual(config.full()["niche"]["slug"], "garage-floor-coating")
        config.new_niche("roofing", "US roofing", "roofing companies", "Roofing owners")
        config.set_niche("snow-removal")
        self.assertEqual(config.niche("roofing")["status"], "preset")


class T08Dashboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(TMP / "dashboard"))
        import server
        from http.server import ThreadingHTTPServer
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def req(self, path, method="GET", body=None, headers=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_pages(self):
        for p in ("/", "/api/state?date=" + DAY, "/api/calendar", "/api/analytics", "/api/niche", "/api/references", "/api/briefing"):
            code, body = self.req(p)
            self.assertEqual(code, 200, (p, body[:300]))

    def test_csrf_and_upload(self):
        code, _ = self.req("/api/leads", "POST", b"{}", {"Content-Type": "application/json"})
        self.assertEqual(code, 403)
        code, body = self.req("/api/leads", "POST", json.dumps({"ref": "dm-x", "qualified": True}).encode(), {"X-DNVR-Client": "1", "Content-Type": "application/json"})
        self.assertEqual(code, 200)
        vid = f"DNVR-{DAY.replace('-', '')}-05"
        code, body = self.req(f"/api/upload?video_id={vid}&filename=../../evil.mp4", "PUT", b"x" * 100, {"X-DNVR-Client": "1"})
        self.assertEqual(code, 200, body)
        saved = json.loads(body)["saved"]
        self.assertTrue(saved.startswith("raw-footage/") and ".." not in saved)
        code, _ = self.req("/media/finished/..%2F..%2Fconfig%2Fbrand.json")
        self.assertEqual(code, 404)

    def test_range(self):
        f = next(iter((TMP / "finished-videos").glob("*.mp4")), None) or next(iter((TMP / "published-videos").glob("*.mp4")), None)
        if not f:
            self.skipTest("no video yet")
        kind = "finished" if f.parent.name == "finished-videos" else "published"
        code, body = self.req(f"/media/{kind}/{f.name}", headers={"Range": "bytes=0-99"})
        self.assertEqual((code, len(body)), (206, 100))


V2_EXAMPLE = json.loads((SRC / "workflows" / "brief-example-v2.json").read_text())


def v2(**over):
    b = json.loads(json.dumps(V2_EXAMPLE))
    b.update(over)
    return b


class TestStrategyV2(unittest.TestCase):
    def test_example_is_valid(self):
        errors, warnings = briefs.validate(v2())
        self.assertEqual(errors, [])

    def test_banned_hook(self):
        b = v2()
        b["script"][0]["line"] = "Want more customers this winter?"
        b["hook"]["spoken"] = b["script"][0]["line"]
        self.assertTrue(any("hook" in e for e in briefs.validate(b)[0]))

    def test_plcua_order_enforced(self):
        b = v2()
        b["script"][1], b["script"][2] = b["script"][2], b["script"][1]
        self.assertTrue(briefs.validate(b)[0])

    def test_stage_direction_in_script_rejected(self):
        b = v2()
        b["script"][1]["line"] = "[cut to phone] " + b["script"][1]["line"]
        self.assertTrue(briefs.validate(b)[0])

    def test_qc_below_pass_mark_rejected(self):
        b = v2()
        b["qc"]["scores"]["pain_depth"] = 10
        b["qc"]["total"] = sum(b["qc"]["scores"].values())
        self.assertTrue(any("85" in e or "pass" in e for e in briefs.validate(b)[0]))

    def test_auto_reject_blocks(self):
        b = v2()
        b["qc"]["auto_reject"]["artificial_urgency"] = True
        self.assertTrue(any("auto-reject" in e for e in briefs.validate(b)[0]))

    def test_unlabelled_number_rejected(self):
        b = v2()
        b["script"][1]["line"] += " That costs you 400 dollars a storm."
        self.assertTrue(briefs.validate(b)[0])

    def test_unknown_pain_point_rejected(self):
        b = v2()
        b["pain"]["pain_point_id"] = "PP-does-not-exist"
        self.assertTrue(briefs.validate(b)[0])

    def test_too_long_rejected(self):
        self.assertTrue(briefs.validate(v2(estimated_duration_s=60))[0])

    def test_pain_database_valid(self):
        r = painpoints.check()
        self.assertTrue(r["ok"], r["errors"])
        self.assertGreaterEqual(r["count"], 50)

    def test_unknown_segment_rejected(self):
        self.assertTrue(any("segment" in e for e in briefs.validate(v2(segment="dentists"))[0]))

    def test_unknown_delivery_style_rejected(self):
        self.assertTrue(any("delivery_style" in e for e in briefs.validate(v2(delivery_style="dance"))[0]))

    def test_missing_segment_rejected(self):
        b = v2()
        del b["segment"]
        self.assertIn("missing field: segment", briefs.validate(b)[0])

    def test_pain_ranking_and_render(self):
        ranked = painpoints.ranked()
        scores = [painpoints.rank_score(p) for p in ranked]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertTrue(all(0 < s <= 100 for s in scores))
        hvac = painpoints.ranked("hvac")
        self.assertTrue(all("hvac" in p["segments"] or "home-services" in p["segments"] for p in hvac))
        out = painpoints.render_markdown(TMP / "intel-test.md")
        self.assertIn(ranked[0]["id"], out.read_text())

    def test_verified_status_needs_strong_evidence(self):
        data = painpoints.load()
        orig = json.loads(json.dumps(data))
        try:
            data["pain_points"][0]["status"] = "verified"
            data["pain_points"][0]["evidence"] = [{"summary": "snippet", "level": "search_snippet", "url": "https://example.com"}]
            painpoints.FILE.write_text(json.dumps(data))
            self.assertTrue(any("verified" in e for e in painpoints.check()["errors"]))
        finally:
            painpoints.FILE.write_text(json.dumps(orig))

    def test_on_screen_text_placed_at_section_start(self):
        b = v2()
        words, t = [], 0.0
        for part in b["script"]:
            for w in part["line"].split():
                words.append({"word": w, "start": t, "end": t + 0.35})
                t += 0.4
        overlays, missing = pipeline.place_on_screen_text(b, words, hook_s=3.0, end_s=t)
        self.assertEqual(missing, [])
        loss_start = len(b["script"][0]["line"].split()) * 0.4
        loss = [o for o in overlays if o[2] == next(x["text"] for x in b["on_screen_text"] if x["section"] == "loss")]
        self.assertAlmostEqual(loss[0][0], max(loss_start, 3.0), places=2)
        for a, c in zip(overlays, overlays[1:]):
            self.assertLessEqual(a[1], c[0] + 1e-6)


if __name__ == "__main__":
    unittest.main(verbosity=2)


WEEK = "2026-12-14"
WEEK_DAYS = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]


def v3(**over):
    b = json.loads((SRC / "content-scripts" / WEEK / "DNVR-20261214-01.json").read_text())
    b.update(over)
    return b


class WeeklyEngineTests(unittest.TestCase):
    """Schema 3, rubric v2, repetitive hooks, archive search and the weekly import."""

    def test_v3_brief_valid(self):
        errors, _ = briefs.validate(v3())
        self.assertEqual(errors, [])

    def test_v3_requires_recording_fields(self):
        b = v3()
        del b["recording_instructions"]
        self.assertTrue(any("recording_instructions" in e for e in briefs.validate(b)[0]))
        self.assertTrue(any("publish_window" in e for e in briefs.validate(v3(publish_window="midnight"))[0]))
        self.assertTrue(any("recording_date" in e for e in briefs.validate(v3(recording_date="2026-12-20"))[0]))
        self.assertTrue(any("b-roll" in e for e in briefs.validate(v3(broll=[]))[0]))

    def test_rubric_v2_needs_all_auto_reject_keys(self):
        b = v3()
        b["qc"] = dict(b["qc"], auto_reject={"generic_motivational": False})
        self.assertTrue(any("every v2 check" in e for e in briefs.validate(b)[0]))
        b = v3()
        b["qc"] = dict(b["qc"], auto_reject=dict(b["qc"]["auto_reject"], targets_agency_owners=True))
        self.assertTrue(any("auto-reject triggered" in e for e in briefs.validate(b)[0]))

    def test_rubric_v2_max_scores(self):
        b = v3()
        sc = dict(b["qc"]["scores"], natural_delivery=9)
        b["qc"] = dict(b["qc"], scores=sc, total=sum(sc.values()))
        self.assertTrue(any("natural_delivery" in e for e in briefs.validate(b)[0]))

    def test_week_plan(self):
        from dnvr import week
        p = week.plan(date(2026, 12, 16))
        self.assertEqual(p["week_of"], WEEK)
        self.assertEqual(len(p["days"]), 5)
        s1 = p["days"][0]["slots"][0]
        self.assertEqual(s1["times"]["ET"], "07:00")
        self.assertEqual(s1["times"]["UK"], "12:00")   # December: UK = ET + 5 (zoneinfo)
        self.assertEqual(s1["times"]["PT"], "04:00")
        self.assertIn("(+1d)", p["days"][0]["slots"][7]["times"]["UK"])

    def test_week_import_packs_archive_and_repeated_hook(self):
        from dnvr import week
        for d in WEEK_DAYS:
            shutil.copytree(SRC / "content-scripts" / d, TMP / "content-scripts" / d,
                            ignore=shutil.ignore_patterns("*.md"), dirs_exist_ok=True)
        r = week.import_week(date.fromisoformat(WEEK))
        self.assertEqual(r["imported"], 41, r)   # 40 + 1 bonus (hopecore)
        self.assertEqual(r["week_errors"], [])
        self.assertEqual(r["counts"]["bonus"], ["DNVR-20261218-09"])
        bonus = json.loads((SRC / "content-scripts" / "2026-12-18" / "DNVR-20261218-09.json").read_text())
        self.assertEqual(week.times_for(bonus)["ET"], "22:00")
        self.assertEqual(week.times_for(bonus)["UK"], "03:00 (+1d)")
        # a bonus brief may not take a regular slot
        bad = dict(bonus, slot=3)
        self.assertTrue(any("bonus videos use slot" in e for e in briefs.validate_day([bad])[0]))
        self.assertEqual(r["counts"]["funnel"], {"TOFU": 20, "MOFU": 15, "BOFU": 5})
        for f in ("WEEK-PACK.md", "CUT-EDITING.md", "OPS-PUBLISHING.md"):
            self.assertTrue((TMP / "content-scripts" / f"week-{WEEK}" / f).exists())
        self.assertTrue((TMP / "content-scripts" / "ARCHIVE.md").exists())
        hits = briefs.search_archive("rubber gloves")
        self.assertTrue(any(h["id"] == "DNVR-20261215-03" for h in hits))
        # a near-copy of an archived hook is rejected
        clone = v3(video_id="DNVR-20261221-01", date="2026-12-21")
        clone["hook"] = dict(clone["hook"], spoken="It's nine on Monday. Your crew is in the shop, waiting for the phone.")
        self.assertIsNotNone(briefs.repeated_hook(clone))
        fresh = v3(video_id="DNVR-20261221-01", date="2026-12-21")
        fresh["hook"] = dict(fresh["hook"], spoken="Your van insurance renews in January and nobody priced it.")
        self.assertIsNone(briefs.repeated_hook(fresh))
