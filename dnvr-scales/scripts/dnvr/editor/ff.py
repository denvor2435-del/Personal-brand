"""Thin FFmpeg/ffprobe wrappers with logging and clear errors."""
import json
import re
import shutil
import subprocess
from pathlib import Path

from .. import log

L = log.get("ffmpeg")


class FFError(RuntimeError):
    pass


def require():
    missing = [b for b in ("ffmpeg", "ffprobe") if not shutil.which(b)]
    if missing:
        raise FFError(f"Missing {', '.join(missing)}. Install FFmpeg (free): macOS `brew install ffmpeg`, Ubuntu `sudo apt install ffmpeg`.")


def run(args, cwd=None, timeout=3600):
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", *map(str, args)]
    L.info("run: %s", " ".join(cmd)[:2000])
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        tail = "\n".join(p.stderr.strip().splitlines()[-25:])
        raise FFError(f"ffmpeg failed ({p.returncode}):\n{tail}")
    return p.stderr


def probe(path):
    p = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise FFError(f"ffprobe could not read {path}: {p.stderr.strip()[:300]}")
    info = json.loads(p.stdout)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    dur = float(info["format"].get("duration") or (v or {}).get("duration") or 0)
    fps = None
    if v and v.get("avg_frame_rate", "0/0") != "0/0":
        n, d = v["avg_frame_rate"].split("/")
        fps = float(n) / float(d) if float(d) else None
    rot = 0
    if v:
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = int(sd["rotation"])
        rot = int((v.get("tags") or {}).get("rotate", rot))
    w, h = (v["width"], v["height"]) if v else (0, 0)
    if abs(rot) in (90, 270):
        w, h = h, w
    return {"duration": dur, "has_video": v is not None, "has_audio": a is not None, "width": w, "height": h,
            "fps": fps, "vcodec": v and v["codec_name"], "pix_fmt": v and v.get("pix_fmt"),
            "acodec": a and a["codec_name"], "sample_rate": a and int(a.get("sample_rate", 0)), "raw": info}


def silences(path, noise_db=-35, min_s=0.45):
    err = run(["-i", path, "-af", f"silencedetect=noise={noise_db}dB:d={min_s}", "-f", "null", "-"])
    out, start = [], None
    for line in err.splitlines():
        m = re.search(r"silence_start: (-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end: ([\d.]+)", line)
        if m and start is not None:
            out.append((start, float(m.group(1))))
            start = None
    if start is not None:
        out.append((start, None))
    return out


def loudness_measure(path, I=-14, TP=-1.5, LRA=11):
    err = run(["-i", path, "-af", f"loudnorm=I={I}:TP={TP}:LRA={LRA}:print_format=json", "-f", "null", "-"])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", err, re.S)
    if not m:
        raise FFError("could not parse loudnorm measurement")
    return json.loads(m.group(0))


def ebur128_integrated(path):
    err = run(["-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"])
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", err)
    return float(m[-1]) if m else None


def blackdetect(path, min_s=1.0):
    err = run(["-i", path, "-vf", f"blackdetect=d={min_s}:pix_th=0.10", "-an", "-f", "null", "-"])
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)]


def decode_errors(path):
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-f", "null", "-"],
                       capture_output=True, text=True, timeout=1800)
    return p.stderr.strip()


def esc_filter_path(p) -> str:
    """Escape a path for use inside an FFmpeg filter argument."""
    s = str(Path(p).resolve()).replace("\\", "/")
    return s.replace(":", r"\:").replace("'", r"\'").replace(",", r"\,").replace("[", r"\[").replace("]", r"\]")
