"""Transcription with word timestamps.

Order: (1) sidecar `<raw>.transcript.json` next to the footage or in the work dir,
(2) faster-whisper (free, local, open source) if installed. Returns None if neither works,
and the pipeline flags that subtitles need a human.

Transcript format: {"engine": str, "language": "en",
  "segments": [{"start": s, "end": s, "text": str, "words": [{"start": s, "end": s, "word": str}]}]}"""
import json
from pathlib import Path

from .. import config, log

L = log.get("transcribe")


def available():
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def _sidecar(raw: Path, work: Path):
    for p in (raw.with_suffix(raw.suffix + ".transcript.json"), raw.with_suffix(".transcript.json"), work / "transcript.json"):
        if p.exists():
            return p
    return None


def transcribe(raw: Path, work: Path):
    work.mkdir(parents=True, exist_ok=True)
    side = _sidecar(raw, work)
    if side:
        data = json.loads(side.read_text())
        data.setdefault("engine", "sidecar")
        L.info("using transcript %s", side)
        _save(work, data)
        return data
    if not available():
        L.warning("faster-whisper not installed; no transcript for %s", raw.name)
        return None
    cfg = config.editing()["transcription"]
    from faster_whisper import WhisperModel
    try:
        model = WhisperModel(cfg["model"], device=cfg["device"], compute_type=cfg["compute_type"])
    except Exception as e:
        L.error("could not load Whisper model %s: %s", cfg["model"], e)
        return None
    segs, info = model.transcribe(str(raw), language=cfg.get("language"), word_timestamps=True, vad_filter=False)
    out = {"engine": f"faster-whisper:{cfg['model']}", "language": info.language, "segments": []}
    for s in segs:
        out["segments"].append({"start": s.start, "end": s.end, "text": s.text.strip(),
                                "words": [{"start": w.start, "end": w.end, "word": w.word.strip()} for w in (s.words or [])]})
    _save(work, out)
    return out


def _save(work, data):
    (work / "transcript.json").write_text(json.dumps(data, indent=1, ensure_ascii=False))


def full_text(tr):
    return " ".join(s["text"] for s in tr.get("segments", []))
