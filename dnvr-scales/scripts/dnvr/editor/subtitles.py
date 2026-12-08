"""Branded ASS subtitles: word-synced captions, hook overlay, text cards and CTA end card.
Coordinates use a 1080x1920 canvas and stay inside the Instagram safe zone."""


def ass_color(hex_rgb, alpha=0):
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def esc(text):
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def ts(t):
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def build(path, tpl, brand, safe, words, duration, hook_text=None, cta_text=None, cards=None, overlays=None):
    c = brand["aesthetic"]["colors"]
    white, blue, black = ass_color(c["white"]), ass_color(c["blue"]), ass_color(c["black"])
    shade = ass_color(c["black"], 0x60)
    st, hk = tpl["subtitles"], tpl["hook_overlay"]
    ml, mr = safe["left"], safe["right"]
    cap_mv = 1920 - st["position_y"]
    styles = [
        f"Style: Caption,{st['font']},{st['size']},{white},{blue},{black},{shade},-1,0,0,0,100,100,0,0,1,{st['outline']},0,2,{ml},{mr},{cap_mv},1",
        f"Style: Hook,{hk['font']},{hk['size']},{white},{blue},{black},{shade},-1,0,0,0,100,100,0,0,3,14,0,8,{ml},{mr},{hk['y']},1",
        f"Style: Card,Inter ExtraBold,{(tpl.get('text_cards') or {}).get('size', 64)},{white},{blue},{black},{shade},-1,0,0,0,100,100,0,0,1,4,0,8,{ml},{mr},{(tpl.get('text_cards') or {}).get('y', 820)},1",
        f"Style: CTA,Inter ExtraBold,70,{white},{blue},{black},{shade},-1,0,0,0,100,100,0,0,1,0,0,5,{ml},{mr},0,1",
        f"Style: CTASmall,Inter Medium,44,{blue},{blue},{black},{shade},0,0,0,0,100,100,0,0,1,0,0,5,{ml},{mr},0,1",
    ]
    ev = []
    end_card = tpl["end_card"]["enabled"] and cta_text
    end_start = duration - tpl["end_card"]["duration_s"] if end_card else duration + 1
    if st["enabled"] and words:
        n = max(1, st["words_per_caption"])
        chunks = [words[i:i + n] for i in range(0, len(words), n)]
        for ci, ch in enumerate(chunks):
            c_end = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else ch[-1]["end"] + 0.3
            c_end = min(c_end, ch[-1]["end"] + 0.6, end_start)
            if ch[0]["start"] >= end_start:
                break
            toks = [esc(w["word"].upper() if st["uppercase"] else w["word"]) for w in ch]
            if st.get("highlight_active_word", True):
                for j, w in enumerate(ch):
                    a = w["start"] if j else ch[0]["start"]
                    b = ch[j + 1]["start"] if j + 1 < len(ch) else c_end
                    if b <= a:
                        continue
                    txt = " ".join(("{\\c" + blue + "}" + t + "{\\c" + white + "}") if k == j else t for k, t in enumerate(toks))
                    ev.append(f"Dialogue: 0,{ts(a)},{ts(b)},Caption,,0,0,0,,{txt}")
            else:
                ev.append(f"Dialogue: 0,{ts(ch[0]['start'])},{ts(c_end)},Caption,,0,0,0,,{' '.join(toks)}")
    if hk["enabled"] and hook_text:
        ev.append(f"Dialogue: 1,{ts(0)},{ts(min(hk['duration_s'], duration))},Hook,,0,0,0,,{{\\fad(0,200)}}{esc(hook_text)}")
    for a, b, text in overlays or []:
        ev.append(f"Dialogue: 1,{ts(a)},{ts(min(b, end_start))},Hook,,0,0,0,,{{\\fad(120,120)}}{esc(text)}")
    for a, b, text in cards or []:
        ev.append(f"Dialogue: 1,{ts(a)},{ts(b)},Card,,0,0,0,,{{\\fad(150,150)}}{esc(text)}")
    if end_card:
        ev.append(f"Dialogue: 2,{ts(end_start)},{ts(duration)},CTA,,0,0,0,,{{\\fad(200,0)\\pos(540,900)}}{esc(cta_text)}")
        ev.append(f"Dialogue: 2,{ts(end_start)},{ts(duration)},CTASmall,,0,0,0,,{{\\fad(200,0)\\pos(540,1060)}}{esc(brand['brand']['personal_brand'])}")
    doc = "\n".join([
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        *styles, "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", *ev, ""])
    path.write_text(doc, encoding="utf-8")
    return len(ev)
