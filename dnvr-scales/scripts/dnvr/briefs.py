"""Video briefs: schema, validation, import into the state DB, and Markdown rendering.

The validator is the main guard against fabrication: unverified metrics may not carry numbers,
every number spoken in a script must be backed by a sourced claim, and client-result language
is blocked while the brand has no clients."""
import json
import re
from datetime import date as Date
from pathlib import Path
from urllib.parse import urlparse

from . import config, db, paths

ID_RE = re.compile(r"^DNVR-(\d{8})-(\d{2})$")
FUNNELS = ("TOFU", "MOFU", "BOFU")
TEMPLATES = ["talking-head", "founder-documentary", "screen-tutorial", "website-audit",
             "whiteboard", "text-over-broll", "industry-commentary", "direct-response"]
SCRIPT_SECTIONS = ("hook", "story", "lesson", "action", "body", "cta")
REQUIRED = ["video_id", "date", "slot", "funnel_stage", "format", "inspiration", "why_it_works",
            "target_audience", "title", "hook", "script", "shot_list", "broll",
            "editing_instructions", "estimated_duration_s", "caption", "cta", "business_outcome"]
WORDS_PER_SECOND = 2.6
RESULT_CLAIMS = re.compile(
    r"\b(our clients?|we helped|we got (?:them|him|her)|my clients?|client results?|case study|"
    r"testimonial|we generated|we booked \d|\d+x (?:their|his|her) (?:revenue|leads))\b", re.I)
NUMBER_RE = re.compile(r"(?<![A-Za-z])(\$?\d[\d,.]*\s?(?:%|k|K|x|percent)?)")


def make_id(d: Date, slot: int) -> str:
    return f"DNVR-{d.strftime('%Y%m%d')}-{slot:02d}"


def script_text(brief) -> str:
    s = brief.get("script")
    if isinstance(s, list):
        return " ".join(x.get("line", "") for x in s if isinstance(x, dict))
    return s or ""


def _valid_url(u):
    try:
        p = urlparse(u)
        return p.scheme in ("http", "https") and bool(p.netloc)
    except Exception:
        return False


REQUIRED_V2 = ["video_id", "date", "slot", "funnel_stage", "awareness_level", "segment", "delivery_style", "target_audience", "service",
               "pain", "supporting_research", "psychological_shift", "format", "title", "hook", "script",
               "on_screen_text", "broll", "editing_instructions", "estimated_duration_s", "caption", "cta",
               "business_outcome", "qc"]
REQUIRED_V3 = ["recording_date", "publish_time_et", "publish_window", "recording_instructions"]
PLCUA = ["problem", "loss", "cause", "urgency", "action"]
HOOK_SIMILARITY = 0.8
STAGE_DIRECTIONS = re.compile(r"\[|\]|\((?:cut|pause|beat|b-roll|zoom|on screen)|\bcut to\b|\bb-roll\b|\bon-screen\b|\bon screen:", re.I)
HYPOTHETICAL_WORDS = re.compile(r"\b(say|let's say|for example|imagine|hypothetical|hypothetically|if you)\b", re.I)


def _strategy():
    return json.loads((paths.CONFIG / "content-strategy.json").read_text())


def validate_v2(brief, has_clients=False):
    """Schema 2: DNVRLEADS PLCUA framework, service alignment, pain depth and QC score."""
    errors, warnings = [], []
    st = _strategy()
    for k in REQUIRED_V2:
        if k not in brief or brief[k] in (None, "", [], {}):
            if k == "broll" and brief.get(k) == []:
                continue
            errors.append(f"missing field: {k}")
    if errors:
        return errors, warnings
    m = ID_RE.match(str(brief["video_id"]))
    if not m or m.group(1) != brief["date"].replace("-", "") or int(m.group(2)) != int(brief["slot"]):
        errors.append("video_id must be DNVR-YYYYMMDD-NN matching date and slot")
    if brief["funnel_stage"] not in FUNNELS:
        errors.append(f"funnel_stage must be one of {FUNNELS}")
    if brief["format"] not in TEMPLATES:
        errors.append(f"format must be one of {TEMPLATES}")
    if brief["awareness_level"] not in st["awareness_levels"]:
        errors.append(f"awareness_level must be one of {st['awareness_levels']}")
    segs = st.get("icp", {}).get("segments", {})
    if segs and brief["segment"] not in segs:
        errors.append(f"segment must be one of {sorted(segs)}")
    if st.get("delivery_styles") and brief["delivery_style"] not in st["delivery_styles"]:
        errors.append(f"delivery_style must be one of {sorted(st['delivery_styles'])}")
    if brief["service"] not in st["services"]:
        errors.append(f"service must be one of {list(st['services'])}")
    pain = brief["pain"]
    for k in ("pain_point", "root_cause", "financial_consequence", "seasonal_urgency"):
        if not (isinstance(pain, dict) and pain.get(k)):
            errors.append(f"pain.{k} required")
    if isinstance(pain, dict) and pain.get("pain_point_id"):
        from . import painpoints
        if pain["pain_point_id"] not in painpoints.by_id():
            errors.append(f"pain.pain_point_id {pain['pain_point_id']} not in research/pain-points.json")
    for i, r in enumerate(brief["supporting_research"]):
        if not isinstance(r, dict) or not r.get("summary") or not (r.get("url") or r.get("pain_point_id") or r.get("source")):
            errors.append(f"supporting_research[{i}] needs summary and url / pain_point_id / source")
        elif r.get("url") and not _valid_url(r["url"]):
            errors.append(f"supporting_research[{i}] url invalid")

    # hook
    hook = brief["hook"]
    if not isinstance(hook, dict) or not hook.get("spoken") or not hook.get("visual_hook"):
        errors.append("hook.spoken and hook.visual_hook required")
    else:
        hl = hook["spoken"].lower()
        for bad in st["hooks"]["banned_patterns"]:
            if bad in hl:
                errors.append(f"generic hook pattern '{bad}' is banned")
        if len(hook["spoken"].split()) > 15:
            warnings.append("spoken hook is over 15 words")

    # PLCUA script
    script = brief["script"]
    if not isinstance(script, list):
        errors.append("script must be a list of {section, line}")
    else:
        secs = [x.get("section") for x in script if isinstance(x, dict)]
        order = [s_ for i, s_ in enumerate(secs) if i == 0 or secs[i - 1] != s_]
        if order != PLCUA:
            errors.append(f"script sections must run problem, loss, cause, urgency, action in that order (got {order})")
        if script and isinstance(hook, dict) and hook.get("spoken") and script[0].get("line", "").strip() != hook["spoken"].strip():
            warnings.append("first problem line differs from hook.spoken")
        for i, x in enumerate(script):
            if STAGE_DIRECTIONS.search(x.get("line", "")):
                errors.append(f"script[{i}] contains a production instruction; keep it out of the spoken words")
    text = script_text(brief)
    words = len(text.split())
    dur = brief["estimated_duration_s"]
    lo, hi = st["duration_s"]["min"], st["duration_s"]["max"]
    if not isinstance(dur, (int, float)) or not lo <= dur <= hi:
        errors.append(f"estimated_duration_s must be {lo}-{hi}s")
    elif words and not (0.75 * dur <= words / WORDS_PER_SECOND <= 1.3 * dur):
        warnings.append(f"script reads in ~{words / WORDS_PER_SECOND:.0f}s but estimated_duration_s is {dur}")

    # evidence and claims
    all_text = " ".join([text, brief.get("caption", ""), hook.get("spoken", "") if isinstance(hook, dict) else ""])
    if not has_clients and RESULT_CLAIMS.search(all_text):
        errors.append(f"client-result language found ('{RESULT_CLAIMS.search(all_text).group(0)}') but there are no clients yet")
    nums = [n for n in NUMBER_RE.findall(text) if not re.fullmatch(r"[1-9]", n.strip())]
    claims = brief.get("claims") or []
    if nums and not claims:
        errors.append(f"script contains numbers {nums[:5]} but no 'claims' list with sources")
    for c in claims:
        if not isinstance(c, dict) or not c.get("claim") or not c.get("source"):
            errors.append("each claim needs 'claim' and 'source'")
        elif c.get("hypothetical") and not HYPOTHETICAL_WORDS.search(text):
            errors.append("hypothetical financial example must be labelled out loud (say / for example / imagine)")
    if brief.get("inspiration"):
        insp = brief["inspiration"]
        met = (insp or {}).get("metrics") or {}
        if any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in met.values()) and met.get("verified") is not True:
            errors.append("inspiration metrics have numbers but verified is not true")
        if insp.get("url") and not _valid_url(insp["url"]):
            errors.append("inspiration.url invalid")

    # on-screen text for CUT
    for i, o in enumerate(brief["on_screen_text"]):
        if not isinstance(o, dict) or not o.get("text") or o.get("section") not in PLCUA:
            errors.append(f"on_screen_text[{i}] needs text and a PLCUA section")

    # schema 3: weekly engine fields
    if int(brief.get("schema", 2)) >= 3:
        for k in REQUIRED_V3:
            if not brief.get(k):
                errors.append(f"missing field: {k}")
        if not brief.get("broll"):
            errors.append("schema 3 needs at least one b-roll suggestion")
        if brief.get("publish_window") and brief["publish_window"] not in st.get("publish_windows", {}):
            errors.append(f"publish_window must be one of {[w for w in st.get('publish_windows', {}) if not w.startswith('_')]}")
        if brief.get("publish_time_et") and not re.fullmatch(r"\d{2}:\d{2}", str(brief["publish_time_et"])):
            errors.append("publish_time_et must be HH:MM (America/New_York)")
        if brief.get("recording_date") and str(brief["recording_date"]) > str(brief["date"]):
            errors.append("recording_date must be on or before the publishing date")
        if (brief.get("qc") or {}).get("rubric") != "v2":
            errors.append("schema 3 briefs are scored with qc.rubric = 'v2'")

    # QC
    qc = brief["qc"]
    rubric_name = (qc or {}).get("rubric", "v1")
    rub = st.get("quality_rubrics", {}).get(rubric_name, st["quality_rubric"])
    sc = (qc or {}).get("scores") or {}
    for k, mx in rub.items():
        v = sc.get(k)
        if not isinstance(v, (int, float)) or not 0 <= v <= mx:
            errors.append(f"qc.scores.{k} must be 0-{mx}")
    total = sum(v for v in sc.values() if isinstance(v, (int, float)))
    if qc.get("total") != total:
        errors.append(f"qc.total {qc.get('total')} != sum of scores {total}")
    if total < st["pass_mark"]:
        errors.append(f"QC score {total} below pass mark {st['pass_mark']}: rewrite")
    rej = qc.get("auto_reject") or {}
    if rubric_name == "v2":
        missing = [k for k in st.get("auto_reject_v2", {}) if k not in rej]
        if missing:
            errors.append(f"qc.auto_reject must answer every v2 check: missing {missing}")
    elif len(rej) < len(st["auto_reject"]):
        errors.append("qc.auto_reject must answer every auto-reject check (true = fails)")
    failed = [k for k, v in rej.items() if v]
    if failed:
        errors.append(f"auto-reject triggered: {failed}")
    if not qc.get("niche_specific_reason"):
        errors.append("qc.niche_specific_reason required (why this couldn't apply to any industry)")
    return errors, warnings


def validate(brief: dict, has_clients=False):
    """Return (errors, warnings). Errors block import."""
    if int(brief.get("schema", 1)) >= 2:
        return validate_v2(brief, has_clients)
    errors, warnings = [], []
    for k in REQUIRED:
        if k not in brief or brief[k] in (None, "", []):
            if k == "broll" and brief.get(k) == []:
                continue
            errors.append(f"missing field: {k}")
    if errors:
        return errors, warnings

    m = ID_RE.match(str(brief["video_id"]))
    if not m:
        errors.append("video_id must look like DNVR-YYYYMMDD-NN")
    else:
        if m.group(1) != brief["date"].replace("-", ""):
            errors.append("video_id date does not match brief date")
        if int(m.group(2)) != int(brief["slot"]):
            errors.append("video_id slot does not match slot")
    if brief["funnel_stage"] not in FUNNELS:
        errors.append(f"funnel_stage must be one of {FUNNELS}")
    if brief["format"] not in TEMPLATES:
        errors.append(f"format must be one of {TEMPLATES}")

    insp = brief["inspiration"]
    if not isinstance(insp, dict):
        errors.append("inspiration must be an object")
    else:
        url = insp.get("url")
        if url is None:
            if not insp.get("note"):
                errors.append("inspiration.url is null: add inspiration.note explaining why (e.g. original idea)")
        elif not _valid_url(url):
            errors.append("inspiration.url is not a valid http(s) URL")
        elif not insp.get("found_via"):
            errors.append("inspiration.found_via required (search query, or 'shared by founder')")
        met = insp.get("metrics") or {}
        numeric = {k: v for k, v in met.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        if met.get("verified") is True:
            if not url:
                errors.append("verified metrics need a source URL")
            if not met.get("as_of") or not met.get("how_verified"):
                errors.append("verified metrics need as_of and how_verified")
            if not numeric:
                errors.append("verified metrics but no numbers given")
        elif numeric:
            errors.append("metrics have numbers but verified is not true: remove the numbers or verify them")

    hook = brief["hook"]
    if not isinstance(hook, dict) or not hook.get("spoken"):
        errors.append("hook.spoken required")
    else:
        if not hook.get("visual_hook"):
            errors.append("hook.visual_hook required")
        if len(hook["spoken"].split()) > 15:
            warnings.append("spoken hook is over 15 words")

    if isinstance(brief["script"], list):
        for i, part in enumerate(brief["script"]):
            if not isinstance(part, dict) or not part.get("line"):
                errors.append(f"script[{i}] needs a 'line'")
            elif part.get("section") not in SCRIPT_SECTIONS:
                warnings.append(f"script[{i}] section '{part.get('section')}' not in {SCRIPT_SECTIONS}")
    text = script_text(brief)
    words = len(text.split())
    if words < 20 and brief["format"] != "text-over-broll":
        errors.append("script is under 20 words: write it word for word")
    dur = brief["estimated_duration_s"]
    if not isinstance(dur, (int, float)) or dur <= 0:
        errors.append("estimated_duration_s must be a positive number")
    elif words:
        spoken = words / WORDS_PER_SECOND
        if not (0.6 * dur <= spoken <= 1.4 * dur):
            warnings.append(f"script reads in ~{spoken:.0f}s but estimated_duration_s is {dur}")

    all_text = " ".join([text, brief.get("caption", ""), hook.get("spoken", "") if isinstance(hook, dict) else ""])
    if not has_clients and RESULT_CLAIMS.search(all_text):
        errors.append(f"client-result language found ('{RESULT_CLAIMS.search(all_text).group(0)}') but there are no clients yet")
    nums = [n for n in NUMBER_RE.findall(text) if not re.fullmatch(r"[1-9]", n.strip())]
    claims = brief.get("claims") or []
    if nums and not claims:
        errors.append(f"script contains numbers {nums[:5]} but no 'claims' list with sources")
    for c in claims:
        if not isinstance(c, dict) or not c.get("claim") or not c.get("source"):
            errors.append("each claim needs 'claim' and 'source'")
    if not isinstance(brief["shot_list"], list) or not brief["shot_list"]:
        errors.append("shot_list must be a non-empty list")
    return errors, warnings


def validate_day(briefs):
    """Check the daily mix against config (e.g. 4 TOFU / 3 MOFU / 1 BOFU = 8)."""
    b = config.brand()
    want = b["funnel_distribution"]
    errors = []
    counts = {f: 0 for f in FUNNELS}
    for br in briefs:
        if br.get("bonus"):
            if int(br.get("slot", 0)) <= b["posting"]["videos_per_day"]:
                errors.append(f"{br.get('video_id')}: bonus videos use slot {b['posting']['videos_per_day'] + 1} or above")
            if not re.fullmatch(r"\d{2}:\d{2}", str(br.get("publish_time_et", ""))):
                errors.append(f"{br.get('video_id')}: bonus videos need their own publish_time_et")
    bonus = [br for br in briefs if br.get("bonus")]
    briefs = [br for br in briefs if not br.get("bonus")]
    for br in briefs:
        counts[br.get("funnel_stage")] = counts.get(br.get("funnel_stage"), 0) + 1
    for f, n in want.items():
        if counts.get(f, 0) != n:
            errors.append(f"{f}: have {counts.get(f, 0)}, need {n}")
    slots = sorted(int(br.get("slot", 0)) for br in briefs)
    if slots != list(range(1, b["posting"]["videos_per_day"] + 1)):
        errors.append(f"slots must be 1..{b['posting']['videos_per_day']}, got {slots}")
    titles = [br.get("title", "").strip().lower() for br in briefs]
    if len(set(titles)) != len(titles):
        errors.append("duplicate titles in the day")
    if bonus:
        counts["bonus"] = len(bonus)
    return errors, counts


def day_dir(d: str) -> Path:
    return paths.SCRIPTS_OUT / d


def load_day(d: str):
    out = []
    for p in sorted(day_dir(d).glob("DNVR-*.json")):
        with open(p, encoding="utf-8") as f:
            out.append((p, json.load(f)))
    return out


def import_day(d: str, actor="viral", partial=False):
    """Validate every brief for the date and upsert into the DB. Returns a report dict."""
    items = load_day(d)
    report = {"date": d, "found": len(items), "imported": [], "errors": {}, "warnings": {}, "day_errors": []}
    if not items:
        report["day_errors"].append(f"no briefs in {paths.rel(day_dir(d))}")
        return report
    has_clients = _has_clients()
    ok = []
    for p, br in items:
        errs, warns = validate(br, has_clients=has_clients)
        if p.stem != br.get("video_id"):
            errs.append(f"file name {p.name} must be <video_id>.json")
        if errs:
            report["errors"][p.name] = errs
        else:
            ok.append((p, br))
        if warns:
            report["warnings"][p.name] = warns
    for p, br in items:
        if int(br.get("schema", 1)) < 2:   # legacy v1 briefs predate the archive rule
            continue
        rep = repeated_hook(br, [b for _, b in items if int(b.get("schema", 1)) >= 2])
        if rep:
            report["errors"].setdefault(p.name, []).append(rep)
            ok = [(q, b) for q, b in ok if b.get("video_id") != br.get("video_id")]
    day_errs, counts = validate_day([b for _, b in items])
    report["day_errors"] += day_errs
    report["counts"] = counts
    if (report["errors"] or day_errs) and not partial:
        return report
    niche = config.brand()["active_niche"]
    with db.tx() as con:
        for p, br in ok:
            render_markdown(br, p.with_suffix(".md"))
            row = con.execute("SELECT status FROM videos WHERE id=?", (br["video_id"],)).fetchone()
            status = "SCRIPTED" if script_text(br) else "IDEA"
            fields = dict(date=br["date"], slot=int(br["slot"]), funnel=br["funnel_stage"],
                          title=br["title"], template=br["format"], niche=niche,
                          brief_path=paths.rel(p), brief_json=json.dumps(br, ensure_ascii=False))
            if row is None:
                con.execute(
                    "INSERT INTO videos(id, status, created_at, updated_at, date, slot, funnel, title, template, niche, brief_path, brief_json) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (br["video_id"], status, db.now(), db.now(), *fields.values()))
                con.execute("INSERT INTO events(video_id, at, from_status, to_status, actor, note) VALUES (?,?,?,?,?,?)",
                            (br["video_id"], db.now(), None, status, actor, "brief imported"))
            elif row["status"] in ("IDEA", "SCRIPTED"):
                db.update_fields(con, br["video_id"], **fields)
                if row["status"] != status:
                    db.transition(con, br["video_id"], status, actor, "brief re-imported")
            else:
                report["warnings"].setdefault(p.name, []).append(
                    f"already {row['status']}: brief not overwritten in DB (edit the file only if you mean to re-shoot)")
                continue
            report["imported"].append(br["video_id"])
    return report


def _norm_hook(s):
    return " ".join(re.sub(r"[^a-z0-9' ]", " ", (s or "").lower()).split())


def repeated_hook(br, batch=()):
    """Return an error if this brief's spoken hook is too close to any other hook in the archive or batch."""
    import difflib
    mine = _norm_hook((br.get("hook") or {}).get("spoken"))
    if not mine:
        return None
    others = [(b.get("video_id"), (b.get("hook") or {}).get("spoken")) for b in batch if b.get("video_id") != br.get("video_id")]
    with db.tx() as con:
        for r in con.execute("SELECT id, brief_json FROM videos WHERE id != ?", (br.get("video_id"),)).fetchall():
            others.append((r["id"], (json.loads(r["brief_json"] or "{}").get("hook") or {}).get("spoken")))
    for vid, h in others:
        h = _norm_hook(h)
        if h and difflib.SequenceMatcher(None, mine, h).ratio() >= HOOK_SIMILARITY:
            return f"repetitive hook: too similar to {vid} (\"{h[:60]}\"). Write a new hook"
    return None


def search_archive(query, limit=50):
    """Search every imported brief (title, hook, script, segment, service, style). All words must match."""
    words = [w for w in _norm_hook(query).split() if w]
    out = []
    with db.tx() as con:
        rows = con.execute("SELECT id, date, status, brief_json FROM videos ORDER BY date, slot").fetchall()
    for r in rows:
        b = json.loads(r["brief_json"] or "{}")
        hay = _norm_hook(" ".join([b.get("title", ""), (b.get("hook") or {}).get("spoken", ""), script_text(b),
                                   b.get("segment", ""), b.get("service", ""), b.get("delivery_style", ""), b.get("funnel_stage", ""),
                                   (b.get("pain") or {}).get("pain_point_id", "")]))
        if all(w in hay for w in words):
            out.append({"id": r["id"], "date": r["date"], "status": r["status"], "funnel": b.get("funnel_stage"),
                        "segment": b.get("segment"), "service": b.get("service"), "style": b.get("delivery_style"),
                        "hook": (b.get("hook") or {}).get("spoken", ""), "title": b.get("title")})
    return out[:limit] if limit else out


def _has_clients():
    with db.tx() as con:
        r = con.execute("SELECT COUNT(*) n FROM leads WHERE client=1").fetchone()
    return r["n"] > 0


def render_markdown(br, out: Path):
    if int(br.get("schema", 1)) >= 2:
        return render_v2(br, out)
    insp = br["inspiration"]
    met = insp.get("metrics") or {}
    if met.get("verified"):
        mtxt = ", ".join(f"{k}: {v:,}" for k, v in met.items() if isinstance(v, (int, float)) and not isinstance(v, bool))
        mtxt += f" (as of {met.get('as_of')}, {met.get('how_verified')})"
    else:
        mtxt = "Not verified (no numbers recorded)"
    lines = [
        f"# {br['video_id']} · {br['funnel_stage']} · {br['title']}",
        "",
        f"**Format/template:** {br['format']} · **Est. duration:** {br['estimated_duration_s']}s · **Date:** {br['date']} slot {br['slot']}",
        f"**Target audience:** {br['target_audience']}",
        f"**Business outcome:** {br['business_outcome']}",
        "",
        "## Inspiration",
        f"- Source: {insp.get('url') or 'none (' + insp.get('note', '') + ')'}",
        f"- Found via: {insp.get('found_via', '-')}",
        f"- Source metrics: {mtxt}",
        f"- Why it works: {br['why_it_works']}",
        "",
        "## Hook",
        f"- **Say:** {br['hook']['spoken']}",
        f"- **On screen:** {br['hook'].get('on_screen_text', '')}",
        f"- **Visual hook:** {br['hook']['visual_hook']}",
        "",
        "## Script (word for word)",
    ]
    if isinstance(br["script"], list):
        for part in br["script"]:
            lines.append(f"**{part.get('section', '').upper()}:** {part['line']}")
            lines.append("")
    else:
        lines.append(br["script"])
    lines += ["## Shot list"]
    for i, s in enumerate(br["shot_list"], 1):
        lines.append(f"{i}. {s if isinstance(s, str) else s.get('description', '')}" +
                     ("" if isinstance(s, str) or not s.get("framing") else f" ({s['framing']})"))
    lines += ["", "## B-roll"]
    for b in br["broll"] or ["none"]:
        lines.append(f"- {b if isinstance(b, str) else b.get('description', '')}")
    lines += ["", "## Editing instructions", br["editing_instructions"], "",
              "## Caption", br["caption"], "", f"**CTA:** {br['cta']}"]
    if br.get("claims"):
        lines += ["", "## Claims and sources"]
        lines += [f"- {c['claim']} — {c['source']}" for c in br["claims"]]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_v2(br, out: Path):
    st = _strategy()
    p, qc = br["pain"], br["qc"]
    L = [f"# {br['video_id']} · {br['funnel_stage']} · {br['title']}", "",
         f"**Segment:** {st.get('icp', {}).get('segments', {}).get(br['segment'], {}).get('name', br['segment'])} · **Style:** {br['delivery_style']} · **Service:** {st['services'][br['service']]['name']} · **Awareness:** {br['awareness_level']} · **Format:** {br['format']} · **~{br['estimated_duration_s']}s** · **QC {qc['total']}/100**",
         f"**Target customer:** {br['target_audience']}", ""]
    if br.get("schema_version") == 3:
        L += [f"**Record:** {br['recording_date']} · **Publish:** {br['date']} {br['publish_time_et']} ET ({br['publish_window']} window) · **Pillar:** {st.get('pillar_names', {}).get(br['service'], br['service'])}",
              f"**How to record:** {br['recording_instructions']}"] + ([f"**Needs first:** {br['requires']}"] if br.get("requires") else []) + [""]
    L += ["## Pain", f"- **Pain point:** {p['pain_point']}", f"- **Root cause:** {p['root_cause']}",
         f"- **Financial consequence:** {p['financial_consequence']}", f"- **Seasonal urgency:** {p['seasonal_urgency']}",
         f"- **Psychological shift:** {br['psychological_shift']}", "",
         "## Hook", f"- **Say:** {br['hook']['spoken']}", f"- **Visual hook:** {br['hook']['visual_hook']}", "",
         "## Script (word for word)",
         "_Keep the PROBLEM (hook) and ACTION lines as written. Say the middle in your own words: same loss, same cause, no new numbers._"
         + (f" {br['delivery_notes']}" if br.get("delivery_notes") else ""), ""]
    for x in br["script"]:
        L += [f"**{x['section'].upper()}:** {x['line']}", ""]
    L += ["## On-screen text"] + [f"- ({o['section']}) {o['text']}" for o in br["on_screen_text"]]
    L += ["", "## B-roll (optional)"] + [f"- {b if isinstance(b, str) else b.get('description', '')}" for b in br["broll"] or ["none"]]
    L += ["", "## Editing", br["editing_instructions"], "", "## Caption", br["caption"] + (" " + " ".join(br.get("hashtags", [])) if br.get("hashtags") else ""),
          "", f"**CTA:** {br['cta']}", f"**Business outcome:** {br['business_outcome']}", "", "## Supporting research"]
    L += [f"- {r['summary']}" + (f" ({r['url']})" if r.get("url") else "") + (f" [{r.get('level')}]" if r.get("level") else "") for r in br["supporting_research"]]
    L += ["", "## QC", " · ".join(f"{k} {v}" for k, v in qc["scores"].items()) + f" = **{qc['total']}**",
          f"- Niche-specific because: {qc['niche_specific_reason']}"] + ([f"- Notes: {qc['notes']}"] if qc.get("notes") else [])
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
