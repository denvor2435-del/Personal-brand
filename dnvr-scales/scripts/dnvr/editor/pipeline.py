"""CUT pipeline: raw footage -> finished 1080x1920 H.264 MP4 in finished-videos/ (the review folder).

Stages (all FFmpeg, free and open source):
  1. probe   2. transcribe (sidecar or faster-whisper)   3. decide cuts (pauses, fillers, retakes)
  4. cut + normalise fps/audio   5. mix licensed music with ducking   6. two-pass loudness normalisation
  7. format 9:16, b-roll inserts, colour grade, letterbox, branded subtitles/hook/CTA   8. QC

Originals are never written to: they are opened read-only and every output gets a new versioned name."""
import hashlib
import json
import re
import shutil
from pathlib import Path

from .. import config, log, paths
from . import cuts, ff, qc, subtitles, transcribe

L = log.get("cut")


def load_template(key):
    p = paths.TEMPLATES / f"{key}.json"
    if not p.exists():
        raise ff.FFError(f"Editing template '{key}' not found in editing-templates/")
    return json.loads(p.read_text())


def _licensed(index_file, list_key):
    if not index_file.exists():
        return [], []
    data = json.loads(index_file.read_text())
    ok, bad = [], []
    for item in data.get(list_key, []):
        f = index_file.parent / item.get("file", "")
        if not f.exists():
            bad.append(f"{item.get('file')}: file missing")
        elif not item.get("licence"):
            bad.append(f"{item.get('file')}: no licence recorded, skipped")
        else:
            ok.append({**item, "path": f})
    return ok, bad


def pick_music(tpl, vid):
    tracks, bad = _licensed(paths.ASSETS / "music" / "licenses.json", "tracks")
    moods = set(tpl["music"].get("moods", []))
    fit = [t for t in tracks if moods & set(t.get("moods", []))] or tracks
    fit = [t for t in fit if "instagram" in t.get("platforms_ok", ["instagram"])]
    if not fit:
        return None, bad
    i = int(hashlib.sha1(vid.encode()).hexdigest(), 16) % len(fit)
    return fit[i], bad


def plan_broll(tpl, brief, words, duration, hook_s, end_s):
    cfg = tpl["broll"]
    if not cfg["enabled"]:
        return [], []
    clips, bad = _licensed(paths.ASSETS / "broll" / "index.json", "clips")
    if not clips:
        return [], bad
    wanted = set()
    for b in brief.get("broll") or []:
        if isinstance(b, dict):
            wanted |= {t.lower() for t in b.get("tags", [])}
    plan, used, last = [], set(), -1e9
    for w in words:
        t = w["start"]
        if t < hook_s or t + cfg["clip_s"] > end_s or t - last < cfg["min_gap_s"]:
            continue
        token = re.sub(r"[^a-z]", "", w["word"].lower())
        if len(token) < 3:
            continue
        for c in clips:
            tags = {x.lower() for x in c.get("tags", [])}
            if c["file"] in used or not (token in tags or any(token.startswith(x) for x in tags if len(x) >= 4)):
                continue
            if wanted and not (tags & wanted) and token not in wanted:
                continue
            plan.append({"file": c["file"], "path": c["path"], "start": round(t, 2), "dur": cfg["clip_s"], "matched": token})
            used.add(c["file"])
            last = t
            break
        if len(plan) >= cfg["max_inserts"]:
            break
    return plan, bad


def _norm_tokens(text):
    return [re.sub(r"[^a-z0-9']", "", w.lower()) for w in text.split() if re.sub(r"[^a-z0-9']", "", w.lower())]


def place_on_screen_text(brief, words, hook_s, end_s, hold=2.6):
    """Time each schema-2 on_screen_text item to the moment its PLCUA section starts being spoken.
    Returns (overlays [(start, end, text)], texts that couldn't be placed)."""
    items = brief.get("on_screen_text") if isinstance(brief.get("on_screen_text"), list) else []
    if not items:
        return [], []
    if not words:
        return [], [o.get("text", "") for o in items]
    spoken = [re.sub(r"[^a-z0-9']", "", w["word"].lower()) for w in words]
    starts = {}
    for part in brief.get("script", []):
        sec = part.get("section")
        if sec in starts:
            continue
        key = _norm_tokens(part.get("line", ""))[:3]
        for i in range(len(spoken) - len(key) + 1):
            if key and spoken[i:i + len(key)] == key:
                starts[sec] = words[i]["start"]
                break
    out, missing, last_end = [], [], 0.0
    for o in items:
        t = starts.get(o.get("section"))
        if t is None:
            missing.append(o.get("text", ""))
            continue
        if o.get("section") == "problem" and o.get("text") == (brief.get("hook") or {}).get("on_screen_text"):
            continue  # already shown as the hook overlay
        t = max(t, hook_s, last_end)  # the hook overlay owns the opening seconds
        if t >= end_s:
            missing.append(o.get("text", ""))
            continue
        out.append((t, min(t + hold, end_s), o["text"]))
        last_end = t + hold
    return out, missing


def _next_output(vid):
    paths.FINISHED.mkdir(parents=True, exist_ok=True)
    n = 1
    while any((d / f"{vid}_v{n}.mp4").exists() for d in (paths.FINISHED, paths.APPROVED, paths.PUBLISHED)):
        n += 1
    return paths.FINISHED / f"{vid}_v{n}.mp4"


def edit(vid, raw: Path, brief: dict, template_key=None):
    ff.require()
    brand = config.brand()
    ecfg = config.editing()
    exp, safe, loud = ecfg["export"], ecfg["safe_zone"], ecfg["loudness"]
    tpl = load_template(template_key or brief.get("format") or "talking-head")
    work = paths.WORK / vid
    if work.exists():
        for f in work.iterdir():
            if f.name != "transcript.json":
                f.unlink() if f.is_file() else shutil.rmtree(f)
    work.mkdir(parents=True, exist_ok=True)
    flags, decisions = [], []
    info = ff.probe(raw)
    if not info["has_video"]:
        raise ff.FFError(f"{raw.name} has no video stream")
    dur = info["duration"]

    # 2. transcript
    tr = None
    if info["has_audio"] and tpl["key"] != "text-over-broll":
        tr = transcribe.transcribe(raw, work)
        if tr is None:
            flags.append(("needs_human", "No transcript (install faster-whisper or add a .transcript.json sidecar): pauses cut by silence detection only, no subtitles."))

    # 3. cuts
    if tpl["cut"]["enabled"] and info["has_audio"]:
        if tr and tr.get("segments"):
            keep, decisions = cuts.keep_from_transcript(tr, dur, tpl["cut"])
        else:
            sil = ff.silences(raw, tpl["cut"]["silence_db"], tpl["cut"]["min_silence_s"])
            keep = cuts.keep_from_silence(sil, dur, tpl["cut"])
        if not keep:
            keep = [(0.0, dur)]
            flags.append(("needs_human", "Cut detection found no speech; kept the full clip."))
    else:
        keep = [(0.0, dur)]
    tl = cuts.Timeline(keep)
    if any(d["type"] == "retake_removed" for d in decisions):
        flags.append(("check", f"{sum(d['type'] == 'retake_removed' for d in decisions)} suspected retake(s) removed automatically: check the right take was kept."))

    # text cards (text-over-broll): script lines spread over the video
    cards = []
    if (tpl.get("text_cards") or {}).get("enabled"):
        lines = [p["line"] for p in brief.get("script", []) if isinstance(p, dict) and p.get("line")] \
            if isinstance(brief.get("script"), list) else [s for s in re.split(r"(?<=[.!?])\s+", brief.get("script", "")) if s]
        split = []
        for ln in lines:
            for sent in re.split(r"(?<=[.!?])\s+", ln):
                w = sent.split()
                split += [" ".join(w[i:i + 12]) for i in range(0, len(w), 12)]
        lines = [x for x in split if x]
        per = tpl["text_cards"]["seconds_per_card"]
        t0 = tpl["hook_overlay"]["duration_s"]
        for ln in lines:
            cards.append((t0, t0 + per, ln))
            t0 += per
        need = t0 + (tpl["end_card"]["duration_s"] if tpl["end_card"]["enabled"] else 0)
        target = max(need, 5.0)
    else:
        target = tl.duration

    # 4. cut + normalise
    fr = exp["fps"]
    if len(tl.keep) == 1 and tl.keep[0][0] == 0.0 and abs(tl.keep[0][1] - dur) < 0.01:
        vf = f"[0:v]fps={fr},setpts=PTS-STARTPTS[v]"
        af = "[0:a]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS[a]" if info["has_audio"] and not cards else None
        graph = vf + (";" + af if af else "")
        args = []
        if target > dur:
            args += ["-stream_loop", "-1"]
        args += ["-i", raw]
        if not af:
            args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        args += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]" if af else "1:a", "-t", f"{target:.3f}"]
    else:
        parts, labels = [], []
        for i, (s, e) in enumerate(tl.keep):
            parts.append(f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS,fps={fr}[v{i}]")
            parts.append(f"[0:a]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo[a{i}]")
            labels.append(f"[v{i}][a{i}]")
        parts.append(f"{''.join(labels)}concat=n={len(tl.keep)}:v=1:a=1[v][a]")
        (work / "cut.ffgraph").write_text(";\n".join(parts))
        args = ["-i", raw, "-filter_complex_script", work / "cut.ffgraph", "-map", "[v]", "-map", "[a]"]
    ff.run([*args, "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
            "-c:a", "pcm_s16le", work / "cut.mkv"])
    cut = work / "cut.mkv"
    cdur = ff.probe(cut)["duration"]

    # 5. music mix
    track, music_bad = (None, [])
    if tpl["music"]["enabled"]:
        track, music_bad = pick_music(tpl, vid)
        for m in music_bad:
            flags.append(("check", f"music: {m}"))
        if not track:
            flags.append(("needs_human", "No licensed music in editing-assets/music/licenses.json: exported without music."))
    mix = work / "mix.wav"
    if track:
        vol = tpl["music"]["volume_db"]
        if tpl["music"]["duck"] and not cards:
            g = (f"[1:a]atrim=0:{cdur:.3f},volume={vol}dB,afade=t=out:st={max(0, cdur - 1.5):.3f}:d=1.5[m];"
                 f"[0:a]asplit[v1][v2];[m][v2]sidechaincompress=threshold=0.04:ratio=8:attack=15:release=350[md];"
                 f"[v1][md]amix=inputs=2:duration=first:normalize=0[out]")
        else:
            g = (f"[1:a]atrim=0:{cdur:.3f},volume={vol}dB,afade=t=out:st={max(0, cdur - 1.5):.3f}:d=1.5[m];"
                 f"[0:a][m]amix=inputs=2:duration=first:normalize=0[out]")
        ff.run(["-i", cut, "-stream_loop", "-1", "-i", track["path"], "-filter_complex", g, "-map", "[out]",
                "-ar", "48000", "-ac", "2", "-t", f"{cdur:.3f}", mix])
        decisions.append({"type": "music", "file": track["file"], "licence": track["licence"]})
    else:
        ff.run(["-i", cut, "-map", "0:a", "-ar", "48000", "-ac", "2", mix])

    # 6. loudness, two pass
    norm = work / "norm.wav"
    silent = not info["has_audio"] and not track
    if silent:
        shutil.copy(mix, norm)
    else:
        m = ff.loudness_measure(mix, loud["integrated_lufs"], loud["true_peak"], loud["lra"])
        if float(m["input_i"]) < -60:
            shutil.copy(mix, norm)
            flags.append(("check", "Audio is near-silent; loudness not normalised."))
        else:
            ff.run(["-i", mix, "-af",
                    f"loudnorm=I={loud['integrated_lufs']}:TP={loud['true_peak']}:LRA={loud['lra']}:"
                    f"measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
                    f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true",
                    "-ar", "48000", norm])

    # 7. picture: crop/fit, b-roll, grade, letterbox, subtitles
    words = tl.map_words(tr) if tr else []
    hook_s = tpl["hook_overlay"]["duration_s"]
    end_s = cdur - (tpl["end_card"]["duration_s"] if tpl["end_card"]["enabled"] else 0)
    broll, broll_bad = plan_broll(tpl, brief, words, cdur, hook_s, end_s)
    for b in broll_bad:
        flags.append(("check", f"b-roll: {b}"))
    if tpl["broll"]["enabled"] and not broll:
        flags.append(("needs_human", "No b-roll matched (add tagged clips to editing-assets/broll/index.json or place b-roll manually)."))
    for b in broll:
        decisions.append({"type": "broll", "file": b["file"], "at": b["start"], "matched_word": b["matched"]})

    hook_text = (brief.get("hook") or {}).get("on_screen_text") or (brief.get("hook") or {}).get("spoken")
    cta_text = brief.get("end_card_text") or brief.get("cta")
    if cta_text and len(cta_text) > 60:
        cta_text = cta_text[:57].rsplit(" ", 1)[0] + "..."
        flags.append(("check", "CTA text was shortened for the end card: set brief.end_card_text for exact wording."))
    overlays, missing = place_on_screen_text(brief, words, hook_s, end_s)
    for m in missing:
        flags.append(("needs_human", f"Place on-screen text manually: {m}"))
    for a, b, t in overlays:
        decisions.append({"type": "on_screen_text", "at": round(a, 2), "text": t})
    ass = work / "subs.ass"
    subtitles.build(ass, tpl, brand, safe, words, cdur, hook_text, cta_text, cards, overlays)

    W, H = exp["width"], exp["height"]
    g = []
    if tpl["crop"] == "fill":
        g.append(f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[base]")
    elif tpl["crop"] == "fit_blur":
        g.append(f"[0:v]split[bga][fga];[bga]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=40:3,eq=brightness=-0.18[bg];"
                 f"[fga]scale={W}:-2[fg];[bg][fg]overlay=(W-w)/2:max(0\\,min(H-h\\,H*{tpl['fg_y']}-h/2)),setsar=1[base]")
    else:
        g.append(f"[0:v]scale={W}:-2,pad={W}:{H}:0:max(0\\,min(oh-ih\\,oh*{tpl['fg_y']}-ih/2)):color=black,setsar=1[base]")
    last = "base"
    for i, b in enumerate(broll, start=2):
        g.append(f"[{i}:v]trim=0:{b['dur']},setpts=PTS-STARTPTS+{b['start']}/TB,scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={fr}[b{i}]")
        g.append(f"[{last}][b{i}]overlay=0:0:eof_action=pass:enable='between(t,{b['start']},{b['start'] + b['dur']})'[o{i}]")
        last = f"o{i}"
    gr = tpl["grade"]
    chain = f"eq=contrast={gr['contrast']}:brightness={gr['brightness']}:saturation={gr['saturation']}:gamma={gr['gamma']}"
    if gr.get("cool_shadows"):
        chain += f",colorbalance=bs={gr['cool_shadows']}:rs={-gr['cool_shadows'] / 2}"
    if gr.get("lut"):
        lut = paths.ASSETS / "luts" / gr["lut"]
        if lut.exists():
            chain += f",lut3d=file='{ff.esc_filter_path(lut)}'"
        else:
            flags.append(("check", f"LUT {gr['lut']} not found; skipped."))
    if tpl.get("letterbox_px"):
        lb = tpl["letterbox_px"]
        chain += f",drawbox=x=0:y=0:w=iw:h={lb}:color=black:t=fill,drawbox=x=0:y=ih-{lb}:w=iw:h={lb}:color=black:t=fill"
    if tpl["end_card"]["enabled"] and cta_text:
        chain += f",drawbox=x=0:y=0:w=iw:h=ih:color=black@{tpl['end_card']['dim']}:t=fill:enable='gte(t,{end_s:.2f})'"
    fonts = paths.ASSETS / "fonts"
    chain += f",ass='{ff.esc_filter_path(ass)}':fontsdir='{ff.esc_filter_path(fonts)}',format=yuv420p"
    g.append(f"[{last}]{chain}[vout]")
    (work / "final.ffgraph").write_text(";\n".join(g))

    out = _next_output(vid)
    inputs = ["-i", cut, "-i", norm]
    for b in broll:
        inputs += ["-i", b["path"]]
    ff.run([*inputs, "-filter_complex_script", work / "final.ffgraph", "-map", "[vout]", "-map", "1:a",
            "-c:v", exp["video_codec"], "-profile:v", exp["profile"], "-preset", exp["preset"], "-crf", exp["crf"],
            "-maxrate", exp["maxrate"], "-bufsize", exp["bufsize"], "-r", fr, "-pix_fmt", exp["pix_fmt"],
            "-c:a", exp["audio_codec"], "-b:a", exp["audio_bitrate"], "-ar", exp["audio_rate"],
            "-movflags", "+faststart", "-shortest", out])

    # 8. QC
    report = qc.check(out, brief, has_subtitles=bool(words) or bool(cards), expect_silent=silent)
    for h in tpl.get("human_review", []):
        flags.append(("creative", h))
    edl = {"video_id": vid, "raw": paths.rel(raw), "template": tpl["key"], "output": paths.rel(out),
           "source_duration": dur, "output_duration": report.get("duration"),
           "kept_segments": [[round(s, 3), round(e, 3)] for s, e in tl.keep],
           "transcript_engine": tr.get("engine") if tr else None, "decisions": decisions,
           "flags": [{"kind": k, "message": m} for k, m in flags], "qc": report}
    out.with_suffix(".json").write_text(json.dumps(edl, indent=2, default=str))
    if tr:
        (out.with_suffix(".srt")).write_text(_srt(words), encoding="utf-8")
    return edl


def _srt(words, n=6):
    def t(x):
        ms = int(round(x * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    out = []
    for i in range(0, len(words), n):
        ch = words[i:i + n]
        out.append(f"{i // n + 1}\n{t(ch[0]['start'])} --> {t(ch[-1]['end'])}\n{' '.join(w['word'] for w in ch)}\n")
    return "\n".join(out)
