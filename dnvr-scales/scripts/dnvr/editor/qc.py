"""Automated quality checks on an exported file. 'fail' blocks review; warnings are flagged."""
from pathlib import Path

from .. import config
from . import ff


def check(path: Path, brief=None, has_subtitles=True, expect_silent=False):
    cfg = config.editing()
    exp, q, loud = cfg["export"], cfg["qc"], cfg["loudness"]
    fails, warns = [], []
    if not path.exists() or path.stat().st_size == 0:
        return {"status": "fail", "fails": ["output file missing or empty"], "warnings": []}
    info = ff.probe(path)
    if (info["width"], info["height"]) != (exp["width"], exp["height"]):
        fails.append(f"resolution {info['width']}x{info['height']}, need {exp['width']}x{exp['height']}")
    if info["vcodec"] != "h264":
        fails.append(f"video codec {info['vcodec']}, need h264")
    if info["pix_fmt"] != "yuv420p":
        fails.append(f"pixel format {info['pix_fmt']}, need yuv420p")
    if not info["has_audio"] or info["acodec"] != "aac":
        fails.append("missing AAC audio track")
    if info["raw"]["format"].get("format_name", "").find("mp4") < 0:
        fails.append("container is not MP4")
    d = info["duration"]
    if d < q["min_duration_s"]:
        fails.append(f"duration {d:.1f}s under {q['min_duration_s']}s")
    if d > q["max_duration_s"]:
        warns.append(f"duration {d:.1f}s over {q['max_duration_s']}s")
    est = (brief or {}).get("estimated_duration_s")
    if est and abs(d - est) > est * q["duration_tolerance"]:
        warns.append(f"duration {d:.1f}s vs brief estimate {est}s")
    errs = ff.decode_errors(path)
    if errs:
        fails.append(f"decode errors: {errs[:200]}")
    lufs = None
    if not expect_silent:
        lufs = ff.ebur128_integrated(path)
        if lufs is None or abs(lufs - loud["integrated_lufs"]) > loud["tolerance_lu"]:
            warns.append(f"loudness {lufs} LUFS, target {loud['integrated_lufs']}")
        sil = [s for s in ff.silences(path, -45, q["max_silence_s"]) if s[1] is not None]
        if sil:
            warns.append(f"{len(sil)} silent gap(s) over {q['max_silence_s']}s")
    else:
        warns.append("video has no audio content (silent track)")
    black = ff.blackdetect(path, q["max_black_s"])
    if black:
        warns.append(f"black frames: {black[:3]}")
    if not has_subtitles:
        warns.append("no subtitles burned in")
    return {"status": "fail" if fails else ("pass_with_warnings" if warns else "pass"),
            "fails": fails, "warnings": warns, "duration": round(d, 2), "lufs": lufs,
            "width": info["width"], "height": info["height"], "vcodec": info["vcodec"], "fps": info["fps"]}
