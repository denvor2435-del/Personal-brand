"""Decide which parts of the raw footage to keep (pause, filler and retake removal) and map
source timestamps to the edited timeline."""
import re
from difflib import SequenceMatcher

FILLERS = {"um", "uh", "erm", "er", "uhm", "hmm", "mm", "ah"}


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


def merge(intervals, max_gap):
    out = []
    for s, e in sorted(intervals):
        if out and s - out[-1][1] <= max_gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [tuple(x) for x in out]


def detect_retakes(segments, threshold=0.6):
    """Indexes of segments that are abandoned takes: the next segment starts the same way."""
    drop = set()
    for i in range(len(segments) - 1):
        a, b = _norm(segments[i]["text"]), _norm(segments[i + 1]["text"])
        if len(a.split()) < 2 or not b:
            continue
        prefix = b[:len(a)]
        if SequenceMatcher(None, a, prefix).ratio() >= threshold or \
                (a.split()[:3] == b.split()[:3] and len(a.split()) >= 3):
            drop.add(i)
    return drop


def keep_from_transcript(tr, duration, cut_cfg):
    segs = tr.get("segments", [])
    decisions = []
    drop = detect_retakes(segs) if cut_cfg.get("remove_retakes") else set()
    for i in sorted(drop):
        decisions.append({"type": "retake_removed", "start": segs[i]["start"], "end": segs[i]["end"], "text": segs[i]["text"]})
    pad, gap = cut_cfg.get("pad_s", 0.08), cut_cfg.get("max_pause_s", 0.35)
    spans = []
    for i, s in enumerate(segs):
        if i in drop:
            continue
        words = s.get("words") or []
        if not words:
            spans.append((s["start"], s["end"]))
            continue
        for w in words:
            if cut_cfg.get("remove_fillers") and _norm(w["word"]) in FILLERS:
                decisions.append({"type": "filler_removed", "start": w["start"], "end": w["end"], "text": w["word"]})
                continue
            spans.append((w["start"], w["end"]))
    spans = [(max(0.0, s - pad), min(duration, e + pad)) for s, e in spans]
    return merge(spans, gap), decisions


def keep_from_silence(silences, duration, cut_cfg):
    pad = cut_cfg.get("pad_s", 0.08)
    keep, cur = [], 0.0
    for s, e in silences:
        e = duration if e is None else e
        if s - cur > 0.05:
            keep.append((max(0.0, cur - pad), min(duration, s + pad)))
        cur = e
    if duration - cur > 0.05:
        keep.append((max(0.0, cur - pad), duration))
    return merge(keep, 0.0)


class Timeline:
    def __init__(self, keep):
        self.keep = [(float(s), float(e)) for s, e in keep if e - s > 0.04]
        self.offsets, t = [], 0.0
        for s, e in self.keep:
            self.offsets.append(t)
            t += e - s
        self.duration = t

    def map(self, t):
        """Source time -> output time, or None if that moment was cut."""
        for (s, e), off in zip(self.keep, self.offsets):
            if s <= t <= e:
                return off + (t - s)
        return None

    def map_words(self, tr):
        out = []
        for seg in tr.get("segments", []):
            words = seg.get("words") or []
            if not words:  # segment-level only: spread words evenly
                toks = seg["text"].split()
                if not toks:
                    continue
                step = (seg["end"] - seg["start"]) / len(toks)
                words = [{"start": seg["start"] + i * step, "end": seg["start"] + (i + 1) * step, "word": w} for i, w in enumerate(toks)]
            for w in words:
                a, b = self.map(w["start"]), self.map(w["end"])
                if a is None and b is None:
                    continue
                a = a if a is not None else max(0.0, b - 0.2)
                b = b if b is not None else a + 0.2
                if _norm(w["word"]) in FILLERS:
                    continue
                out.append({"start": a, "end": max(b, a + 0.05), "word": w["word"]})
        return out
