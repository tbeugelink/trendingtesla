"""Story-style vertical Short: hook -> tension -> payoff, every shot moving. The soundtrack is the voice.

Usage:  python3 video/story.py <slug> [en|nl]        -> video/out/<slug>-<lang>-short.mp4 (+ .txt for upload.py)

The script comes from the article's "short":
- "story" (optional, best): a list of beats {"text": "...", "part": "hook|tension|payoff", "img": "file or gen/...",
  "move": "punch|push|pan|rise|zoom", "sfx": "sound-effect prompt", "speed": 0.95}. One beat = one shot.
- otherwise the plain "en"/"nl" script is split into beats automatically (first = hook, last two = payoff).
Rules of the first story Shorts (Falcon 1, Cybercab): no still image anywhere, subjects kept horizontally centred,
a hard opening (punch-in + shake + impact), launches move top-to-bottom so the rocket seems to rise ("rise"),
closing shots zoom in with a light tremble, emphasis via capitals and commas, no artificial cartoon effects.
Shorts speak with Kokoro (am_fenrir, speed 1.0, video/free_tts.py) unless TTS_ENGINE=elevenlabs.
Kokoro speaks the whole narration in one pass. Each beat's picture and overlay start when that
beat's words start in the recording. The ElevenLabs fallback (Tony Smyles, video/short.py short_voice)
still voices beats separately. A stored Noah id does not override it. Long videos stay on Noah.
"""
import base64
import hashlib
import json
import math
import os
import random
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

os.environ["VIDEO_FORMAT"] = "portrait"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import short as S  # noqa: E402  (fonts, photos, label, metadata, spoken text)
from PIL import Image, ImageDraw  # noqa: E402

W, H, FPS = 1080, 1920, 30
OUT = S.OUT
KEY = os.environ.get("ELEVENLABS_API_KEY", "")
VOICE = (os.environ.get(f"ELEVENLABS_VOICE_ID_{os.environ.get('STORY_VOICE', '1')}") or
         os.environ.get("ELEVENLABS_VOICE_ID") or
         S.TONY_VOICE_ID).strip()  # ElevenLabs fallback only; Kokoro ignores this id
if VOICE == S.NOAH_VOICE_ID:
    VOICE = S.TONY_VOICE_ID
CAPTIONS = os.environ.get("STORY_CAPTIONS", "0") == "1"  # running subtitles off: only key words pop in
# Picture pace. The spoken pace is FREE_TTS_SPEED (1.0, Kokoro am_fenrir), not these numbers.
SPEED = {"hook": 1.05, "tension": 1.05, "payoff": 1.05}
# Stitched silence between separately voiced beats. The ElevenLabs fallback still uses these.
# Kokoro speaks the whole Short in one pass and does not insert them.
GAP = {"hook": 0.35, "tension": 0.12, "payoff": 0.3}
# The one-pass file starts this far in, so the 80 ms mix fade finishes before the first word.
VOICE_LEAD = 0.10
SFX_VOL, BED_VOL = 0.45, 0.14
# Shorts are voice only. The music bed stays off unless SHORT_MUSIC=1.
# A beat's own natural "sfx" can still play. USE_DEFAULT_SFX brings back the impact and the bass drop.
USE_DEFAULT_SFX = False
MUSIC_BED = os.environ.get("SHORT_MUSIC") == "1"
DEFAULT_SFX = {  # natural cinematic sounds only (no whistles, coins, spins)
    "hook": "Deep cinematic impact hit with a low boom and short rumble tail",
    "payoff": "Deep cinematic bass drop with a soft sub boom, then silence",
    "bed": "Low tense cinematic ambient drone, dark and subtle, slowly building, no melody",
}
END_SEC = 2.2
END_HOLD = 0.5  # the closing key word (the core message) stays a moment after the voice ends
# Loopable Shorts (8 Nov 2026): no end card and no spoken slogan any more; the last line flows straight
# back into the hook. A small silent line on the last beat keeps the promise of the full story on the site.
# STORY_ENDCARD=1 brings the old "Like and subscribe" end card back.
ENDCARD = os.environ.get("STORY_ENDCARD") == "1"
MAX_SEC = 35


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"xi-api-key": KEY, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def tts(text, speed, out):
    chars, starts, ends = S.tts_elevenlabs(text, out, speed=speed, voice=VOICE, preset="short")
    return S.words_timed(chars, starts, ends)


def spoken_pieces(beats, lang):
    """The words Kokoro will say, one string per beat, in order."""
    pieces = []
    for b in beats:
        text = S.spoken(b["text"], lang).strip()
        b["_spoken"] = text
        pieces.append(text)
    return pieces


def slice_words(pieces, words, audio_dur):
    """Word timings belonging to each beat. Times stay relative to the audio file."""
    counts = [len(p.split()) for p in pieces]
    if words and sum(counts) == len(words):
        out, i = [], 0
        for n in counts:
            out.append(words[i:i + n])
            i += n
        return out
    print(f"::warning::word timings ({len(words)}) do not match the script ({sum(counts)} words); "
          "splitting the recording by word count")
    total = sum(counts) or 1
    out, cursor = [], 0.0
    span_all = audio_dur if audio_dur > 0 else 0.0
    for piece, n in zip(pieces, counts):
        span = span_all * (n / total) if n else 0.0
        step = span / n if n else 0.0
        out.append([(w, cursor + k * step, cursor + (k + 1) * step) for k, w in enumerate(piece.split())])
        cursor += span
    return out


def continuous_bounds(slices, audio_dur, lead=VOICE_LEAD, end_hold=END_HOLD):
    """Picture (start, duration) for each beat of one continuous recording.

    Beat 0 is on screen from the first frame. Every later beat starts when its first
    word starts. Nothing is inserted between beats: they tile the timeline through
    the end of the file, plus the closing hold.
    """
    speech = []
    for sl in slices:
        if sl:
            speech.append(float(sl[0][1]))
        elif speech:
            speech.append(speech[-1])
        else:
            speech.append(0.0)
    for i in range(1, len(speech)):
        if speech[i] < speech[i - 1]:
            speech[i] = speech[i - 1]
    abs_t = [lead + t for t in speech]
    for i in range(1, len(abs_t)):
        if abs_t[i] < abs_t[i - 1] + 0.04:
            abs_t[i] = abs_t[i - 1] + 0.04
    picture = [0.0] + abs_t[1:]
    end = lead + max(0.0, audio_dur) + end_hold
    if abs_t:
        end = max(end, abs_t[-1] + end_hold)
    bounds = []
    for i in range(len(slices)):
        t0 = picture[i]
        t1 = abs_t[i + 1] if i + 1 < len(slices) else end
        if t1 < t0:
            t1 = t0
        bounds.append((t0, t1 - t0))
    return bounds


def voice_continuous(beats, lang, tmp, caps, pops):
    """Speak every beat as one Kokoro recording and time the pictures from its words."""
    pieces = spoken_pieces(beats, lang)
    full = " ".join(p for p in pieces if p)
    if not full:
        raise SystemExit("::error::Short script has no spoken words")
    path = tmp / "voice.mp3"
    chars, starts, ends = S.tts_elevenlabs(full, path, speed=SPEED["hook"], voice=VOICE, preset="short")
    words = S.words_timed(chars, starts, ends)
    dur = S.duration(path)
    if dur > 0 and words:
        words = [(w, min(s, dur), min(max(e, min(s, dur)), dur)) for w, s, e in words]
    slices = slice_words(pieces, words, dur)
    bounds = continuous_bounds(slices, dur)
    print(f"::notice::Short narration: one pass, {len(full.split())} words, beats follow the word timings")
    for i, b in enumerate(beats):
        t0, beat_dur = bounds[i]
        sl = slices[i]
        b["_t0"] = t0
        b["_dur"] = beat_dur
        b["_voice"] = None
        b["_words"] = [(w, VOICE_LEAD + s0) for w, s0, _ in sl]
        if CAPTIONS and sl:
            caps += groups(sl, VOICE_LEAD)
        if sl:
            pops += [(p0, p1, txt, i) for p0, p1, txt in find_pops(b, sl, VOICE_LEAD)]
        img = getattr(b.get("_img"), "name", "?")
        print(f"beat {i} {b['part']:7s} {b['move']:5s} {beat_dur:5.2f}s {img}: {b['text'][:60]}")
    body_end = bounds[-1][0] + bounds[-1][1] if bounds else 0.0
    return body_end, path


def voice_separate(beats, lang, tmp, caps, pops, preview):
    """ElevenLabs fallback, and the silent preview: one clip per beat, with the stitched gaps."""
    t = 0.25
    for i, b in enumerate(beats):
        if preview:
            span = re.match(r"\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", str(b.get("t") or ""))
            dur = max(0.8, float(span.group(2)) - float(span.group(1))) if span else max(1.6, len(b["text"].split()) * 0.42)
            words = []
            b["_voice"] = None
        else:
            f = tmp / f"v{i:02d}.mp3"
            words = tts(S.spoken(b["text"], lang), float(b.get("speed") or SPEED[b["part"]]), f)
            dur = S.duration(f)
            b["_voice"] = f
        b["_t0"] = t
        if CAPTIONS and words:
            caps += groups(words, t)
        voice_shift = 0 if preview else (0.25 if i == 0 else 0)
        if words:
            pops += [(p0, p1, txt, i) for p0, p1, txt in find_pops(b, words, t + voice_shift)]
        b["_words"] = [(w, t + voice_shift + s0) for w, s0, _ in words]
        nxt = beats[i + 1]["part"] if i + 1 < len(beats) else None
        gap = 0.0 if preview else (GAP["payoff"] if nxt == "payoff" and b["part"] != "payoff" else GAP[b["part"]])
        b["_dur"] = dur + gap + voice_shift + (END_HOLD if i == len(beats) - 1 else 0)
        t += b["_dur"]
        img = getattr(b.get("_img"), "name", "?")
        print(f"beat {i} {b['part']:7s} {b['move']:5s} {dur:5.2f}s {img}: {b['text'][:60]}")
    return t


def sfx(prompt, dur, tmp):
    f = tmp / f"sfx-{hashlib.md5(f'{prompt}|{dur}'.encode()).hexdigest()[:10]}.mp3"
    if not f.exists():
        f.write_bytes(post("https://api.elevenlabs.io/v1/sound-generation",
                           {"text": prompt, "duration_seconds": max(0.5, min(22.0, dur)), "prompt_influence": 0.5}))
    return f


def beats_from(a, lang):
    sh = a.get("short") or {}
    if sh.get("story"):
        bs = [dict(b) for b in sh["story"] if (b.get(lang) or b.get("text"))]
        for b in bs:
            b["text"] = b.get(lang) or b["text"]
        return bs
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", sh.get(lang, "").strip()) if s.strip()]
    beats, cur = [], ""
    for s in sents:  # one shot per sentence, very short sentences join the next (a shot needs ~2 s or more)
        cur = f"{cur} {s}".strip()
        if len(cur.split()) >= 6:
            beats.append(cur)
            cur = ""
    if cur:
        beats[-1:] = [f"{beats[-1]} {cur}"] if beats else [cur]
    n = len(beats)
    return [{"text": t, "part": "hook" if i == 0 else "payoff" if i >= n - 2 and n > 3 else "tension"}
            for i, t in enumerate(beats)]


ROCKET = re.compile(r"\b(launch|lift[s]? off|liftoff|rocket|starship|falcon|booster|ignition)\b", re.I)


def plan_moves(beats):
    alt = ["push", "pan", "push", "pan"]
    k = 0
    for i, b in enumerate(beats):
        if b.get("move"):
            continue
        if i == 0:
            b["move"] = "punch"
        elif b["part"] == "payoff" and i == len(beats) - 1:
            b["move"] = "zoom"
        elif ROCKET.search(b["text"]):
            b["move"] = "rise"
        else:
            b["move"] = alt[k % len(alt)]
            k += 1


def resolve(x):
    q = S.build.STATIC / "img" / (x if "/" in x else f"topics/{x}")
    return q if q.exists() else None


def resolve_picture(x):
    """A beat picture: a path, or {"src", "x", "w"} for a full-height 9:16 crop of that file."""
    if isinstance(x, str):
        return resolve(x)
    if not isinstance(x, dict) or not x.get("src"):
        return None
    src = resolve(x["src"])
    if not src:
        return None
    if "x" not in x and "w" not in x:
        return src
    im = Image.open(src)
    width, height = im.size
    crop_w = int(x["w"]) if x.get("w") else round(height * 9 / 16)
    crop_w = max(1, min(crop_w, width))
    left = int(x["x"]) if x.get("x") is not None else (width - crop_w) // 2
    left = max(0, min(left, width - crop_w))
    dest = OUT / "story-crops" / f"{src.stem}-x{left}-w{crop_w}.jpg"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        im.convert("RGB").crop((left, 0, left + crop_w, height)).save(dest, quality=95)
    return dest


TESLA_FACTS = (
    "Facts Tesla owners know (must be right): Model 3 and Model Y have the charge port behind a small flap in the "
    "LEFT (driver's side) REAR tail light, nowhere else, and only one port; at a Supercharger cars usually back in, "
    "so the post stands behind the car's left rear corner and its single cable goes into that left rear tail light. "
    "Superchargers (V3/V4) are slim white posts with a red accent, one thick black cable each, a small Tesla logo. "
    "Model 3/Y inside: one large landscape touchscreen in the middle of the dashboard, NO screen behind the steering "
    "wheel, a round two-spoke steering wheel, a clean flat dashboard with a wood or fabric strip. Screens never show "
    "invented readable text: messages are short and blurred or simply a red warning box with an icon. ")
VERT = ("Photorealistic editorial photo, VERTICAL 9:16 portrait format, natural light, sharp focus, realistic "
        "proportions, colourful but natural colours (never grey). The main subject large and sharp in the middle of the "
        "frame (the centre third), clean background, no readable text, no logos other than on the real product, "
        "no licence plates, no recognisable real person. It must show exactly this moment of the story: ")


REFS = {}


def gen_scene(a, b, scene):
    """A new vertical photo for one moment of the story (Nano Banana), cached in static/img/gen/story/."""
    sys.path.insert(0, str(S.ROOT / "tools"))
    import gen_image as G
    g = a.get("gen_image") or {}
    subject = b.get("subject") or g.get("subject") or "the Tesla product in the story"
    h = hashlib.md5(f"{scene}|{subject}".encode()).hexdigest()[:10]
    f = S.build.STATIC / "img/gen/story" / f"{a['slug'][:70]}-{h}.jpg"
    qa_f = f.parent / "qa.json"
    qa = json.loads(qa_f.read_text()) if qa_f.exists() else {}
    if f.exists():
        if f.name in qa:
            return f
        ok, why = check_scene(G, Image.open(f), scene, subject, b)
        if ok:
            qa[f.name] = "ok"
            qa_f.write_text(json.dumps(qa, indent=1))
            return f
        print(f"::warning::kept photo rejected ({why[:160]}), making a new one")
    refs = []
    for r in (b.get("refs") or g.get("refs") or [])[:3]:
        k = json.dumps(r, sort_keys=True)
        if k not in REFS:  # fetch each reference once per video (Wikimedia limits repeated requests)
            try:
                rr = {**G.commons(r["commons"]), **r} if r.get("commons") and not r.get("src") else r
                REFS[k] = G.load_ref(rr["src"])
            except Exception as e:
                print(f"::warning::scene reference skipped: {e}")
                REFS[k] = None
        if REFS[k] is not None:
            refs.append(REFS[k])
    base = VERT + scene.strip() + "\n\n" + TESLA_FACTS + (b.get("facts") or a.get("facts") or "") + "\n" + \
        G.RULES.format(subject=subject)
    for attempt in range(3):
        im = scene_image(G, base, refs)
        ok, why = check_scene(G, im, scene, subject, b)
        if ok:
            break
        print(f"::warning::scene photo rejected ({why[:160]}), trying again")
        base += f"\nA previous attempt was wrong: {why}. Fix exactly that."
    else:
        raise RuntimeError(f"no correct photo for: {scene[:60]}")
    f.parent.mkdir(parents=True, exist_ok=True)
    im.save(f, "JPEG", quality=92)
    qa[f.name] = "ok"
    qa_f.write_text(json.dumps(qa, indent=1))
    return f


def scene_image(G, prompt, refs):
    parts = [{"text": prompt}]
    for r in refs:
        import io
        buf = io.BytesIO()
        r.save(buf, "JPEG", quality=90)
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}})
    d = G.api(f"models/{G.model()}:generateContent",
              {"contents": [{"role": "user", "parts": parts}],
               "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "9:16"}}})
    for c in d.get("candidates", []):
        for pt in c.get("content", {}).get("parts", []):
            blob = pt.get("inline_data") or pt.get("inlineData")
            if blob and blob.get("data"):
                import io
                return Image.open(io.BytesIO(base64.b64decode(blob["data"]))).convert("RGB")
    raise RuntimeError("no image in the response")


CHECKER = []


def init_checker(G):
    if CHECKER:
        return
    names = [m["name"].split("/", 1)[1] for m in G.api("models?pageSize=200").get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", []) and "flash" in m["name"]
             and "image" not in m["name"] and "tts" not in m["name"] and "live" not in m["name"]]
    def ver(n):  # newest version first: gemini-3.8-flash before gemini-2.5-flash
        m = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
        return float(m.group(1)) if m else 0.0
    good = [n for n in names if "lite" not in n and "preview" not in n and "exp" not in n] or names
    good.sort(key=lambda n: (ver(n), -len(n)), reverse=True)
    CHECKER.extend(good[:3] or [None])
    print(f"photo check model: {CHECKER[0]}")


def check_scene(G, im, scene, subject, b):
    """Ask a Gemini vision model whether the photo gets the real details right. Returns (ok, problems)."""
    import io
    init_checker(G)
    if not CHECKER[0]:
        return True, ""
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=85)
    q = ("You check AI-made photos for a Tesla news channel whose viewers are Tesla owners who notice every wrong "
         f"detail. Subject: {subject}. The photo must show: {scene}\n{TESLA_FACTS}{b.get('facts') or ''}\n"
         "Check strictly: wrong product design or version, charge port in the wrong place or more than one port, "
         "a cable going to the wrong side of the car, invented readable text on screens or signs, extra or missing "
         "parts, physically impossible things, and whether it really shows the requested moment. "
         'Answer only JSON: {"ok": true or false, "problems": "short list, empty when ok"}')
    for mdl in CHECKER:
      try:
        d = G.api(f"models/{mdl}:generateContent",
                  {"contents": [{"role": "user", "parts": [{"text": q}, {"inline_data": {
                      "mime_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}}]}],
                   "generationConfig": {"responseMimeType": "application/json", "temperature": 0}})
        txt = d["candidates"][0]["content"]["parts"][0]["text"]
        r = json.loads(txt[txt.find("{"):txt.rfind("}") + 1])
        return bool(r.get("ok")), str(r.get("problems") or "")
      except Exception as e:  # try the next model; the check is a safety net and never blocks the video
        print(f"::warning::photo check with {mdl} failed: {str(e)[:150]}")
    return True, ""


CREDITS = {}  # photo file -> credit line for the description
USED = set()  # Commons pages already used in this video
FOCUS = {}  # photo file -> horizontal position of its subject (0..1), for the vertical crop


def real_photo(a, b, spec):
    """A real, freely licensed photo from Wikimedia Commons for one moment: several searches, Gemini picks the
    photo that best shows what is said (and where its subject is, for the vertical crop). Cached with its credit."""
    import html
    import io
    import urllib.parse
    sys.path.insert(0, str(S.ROOT / "tools"))
    import gen_image as G
    import real_photos as R
    want = spec.get("want") or b["text"]
    qs = spec["q"] if isinstance(spec.get("q"), list) else [spec.get("q") or want]
    h = hashlib.md5((json.dumps(spec, sort_keys=True) + b["text"]).encode()).hexdigest()[:10]
    d = S.build.STATIC / "img/real/story"
    f = d / f"{a['slug'][:70]}-{h}.jpg"
    meta_f = d / "credits.json"
    meta = json.loads(meta_f.read_text()) if meta_f.exists() else {}
    if f.exists() and f.name in meta:
        CREDITS[f] = meta[f.name]["credit"]
        USED.add(meta[f.name]["page"])
        return f, meta[f.name].get("focus", 0.5)
    cands, seen = [], set()
    for q in qs:
        qq = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
                                     "gsrsearch": q, "gsrlimit": 12, "prop": "imageinfo",
                                     "iiprop": "url|extmetadata|mime|size", "iiurlwidth": 1600})
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://commons.wikimedia.org/w/api.php?{qq}",
                                                               headers=G.UA), timeout=60) as r:
                pages = sorted(json.load(r).get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
        except Exception as e:
            print(f"::warning::Commons search '{q}' failed: {e}")
            continue
        for p in pages:
            ii = (p.get("imageinfo") or [{}])[0]
            m = ii.get("extmetadata", {})
            lic = m.get("LicenseShortName", {}).get("value", "")
            if ii.get("mime") != "image/jpeg" or not R.free_licence(lic) or p.get("title") in seen:
                continue
            if min(ii.get("width", 0), ii.get("height", 0)) < 900:
                continue
            seen.add(p.get("title"))
            artist = re.sub(r"<[^>]+>", "", html.unescape(m.get("Artist", {}).get("value", ""))).strip() or "unknown"
            artist = re.sub(r"\s+", " ", artist)[:60]
            cands.append({"src": ii.get("thumburl") or ii["url"], "page": ii.get("descriptionurl"),
                          "credit": f"{artist}, {lic}, Wikimedia Commons"})
    best = None
    for c in [c for c in cands if c["page"] not in USED][:8]:  # a different real photo for every moment
        try:
            with urllib.request.urlopen(urllib.request.Request(c["src"], headers=G.UA), timeout=60) as r:
                im = Image.open(io.BytesIO(r.read())).convert("RGB")
        except Exception:
            continue
        sc, fx = rate_photo(G, im, want, b)
        print(f"real photo {sc}/10 for '{want[:50]}': {c['page']}")
        if sc >= 7 and (not best or sc > best[0]):
            best = (sc, fx, im, c)
            if sc >= 9:
                break
    if not best:
        raise RuntimeError(f"no fitting real photo for: {want[:60]}")
    d.mkdir(parents=True, exist_ok=True)
    best[2].save(f, "JPEG", quality=92)
    meta[f.name] = {"credit": best[3]["credit"], "page": best[3]["page"], "focus": best[1], "want": want}
    meta_f.write_text(json.dumps(meta, indent=1))
    CREDITS[f] = best[3]["credit"]
    USED.add(best[3]["page"])
    return f, best[1]


def rate_photo(G, im, want, b):
    """Gemini: how well does this real photo show `want` (0-10), and where is its subject (0 = left, 1 = right)?"""
    import io
    init_checker(G)
    buf = io.BytesIO()
    small = im.copy()
    small.thumbnail((1024, 1024))
    small.save(buf, "JPEG", quality=85)
    q = (f"Rate this photo for a Tesla news Short. It must clearly show: {want}. Score 0-10: 10 = shows exactly "
         "that, sharp and attractive; 5 = related but not that moment or detail; 0 = something else, a wrong car or "
         "product, a diagram, a screenshot or a poor photo. A recognisable real person (face visible) always scores 0. Also give focus_x: the horizontal position (0-1) of the "
         'main subject. Answer only JSON: {"score": n, "focus_x": x}')
    for mdl in CHECKER:
        try:
            d = G.api(f"models/{mdl}:generateContent",
                      {"contents": [{"role": "user", "parts": [{"text": q}, {"inline_data": {
                          "mime_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}}]}],
                       "generationConfig": {"responseMimeType": "application/json", "temperature": 0}})
            txt = d["candidates"][0]["content"]["parts"][0]["text"]
            r = json.loads(txt[txt.find("{"):txt.rfind("}") + 1])
            return float(r.get("score", 0)), min(1.0, max(0.0, float(r.get("focus_x", 0.5))))
        except Exception as e:
            print(f"::warning::photo rating with {mdl} failed: {str(e)[:120]}")
    return 0.0, 0.5


CLIP_SEC = 3  # shortest clip this model makes. About $0.10 a second at 720p.
AI_CAP = 1  # the hook only. One try is about $0.30; one retry makes the Short at most about $0.80
AI_RESERVE = 0.45  # held back before each try. The $15 month cap is checked again before a retry.
HOOK_MOTION = ("Motion amount is minimal. The camera does one very slow push-in, with a little parallax. "
               "The raised doors may shift a few degrees. The car stays the exact vehicle in the photo.")
HOOK_STILL = ("Motion amount is almost zero. The camera does one barely visible push-in and then holds. "
              "The car, its colour, its doors and the background do not change.")
HOOK_NEGATIVE = ("a different car, a different colour, a lake, a new background, a new building, a second vehicle, "
                 "people, text, a logo, a cut, morphing, melting, extra parts")


class ClipReader:
    """Frames of the hook clip, one after the other, scaled to the Short's size (never the whole clip in memory)."""

    def __init__(self, path):
        self.p = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf",
                                   f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}",
                                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        self.last = None

    def next(self):
        raw = self.p.stdout.read(W * H * 3)
        if len(raw) == W * H * 3:
            self.last = Image.frombytes("RGB", (W, H), raw)
        return self.last


def clip_ok(G, clip, first):
    """Gemini compares two frames of the clip with the photo it started from: same subject, nothing distorted or
    added? Returns (ok, note). A check that cannot run counts as not ok: then the still photo is used."""
    import io
    init_checker(G)
    parts = [{"text": "The FIRST image is a photo. The other two are frames of a short AI video that started from "
              "that photo. The frames must show the exact same vehicle: the same colour, the same shape, and the same "
              "background. A different car, a different place, or a new object means same_subject is false. "
              "Reject melting, bending, doubling or morphing, and any text, logo, watermark or person that is not in "
              'the photo. Answer only JSON: {"same_subject": true/false, "distorted": true/false, '
              '"added_text_or_person": true/false, "note": "one short line"}'},
             {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(first).decode()}}]
    span = S.duration(clip) if Path(str(clip)).exists() else CLIP_SEC
    for at in (max(0.2, span * 0.45), max(0.4, span - 0.25)):
        fr = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(clip), "-frames:v", "1",
                             "-vf", "scale=576:-1", "-f", "image2pipe", "-vcodec", "mjpeg", "-"], capture_output=True).stdout
        if not fr:
            return False, "could not read a frame of the clip"
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(fr).decode()}})
    for mdl in CHECKER:
        try:
            d = G.api(f"models/{mdl}:generateContent", {"contents": [{"role": "user", "parts": parts}],
                                                       "generationConfig": {"responseMimeType": "application/json", "temperature": 0}})
            txt = d["candidates"][0]["content"]["parts"][0]["text"]
            j = json.loads(txt[txt.find("{"):txt.rfind("}") + 1])
            ok = bool(j.get("same_subject")) and not j.get("distorted") and not j.get("added_text_or_person")
            return ok, str(j.get("note", ""))[:160]
        except Exception as e:
            print(f"::warning::clip check with {mdl} failed: {str(e)[:120]}")
    return False, "the clip check could not run"


def hook_clip(a, beats, shots, tmp, slug, report):
    """The first seconds of the Short as a moving picture made from the hook photo (test from 12 Nov 2026: does a
    moving hook keep more viewers from swiping away?). Returns (ClipReader, end time) or None; every failure, a
    rejected clip or a spent budget simply falls back to the still photo. STORY_CLIP=0 switches it off."""
    if os.environ.get("STORY_CLIP", "1") == "0" or not os.environ.get("GEMINI_API_KEY"):
        return None
    if (a.get("short") or {}).get("hook_clip") is False:  # news about a real event of today: no AI footage of it
        report.append("hook clip not used: switched off for this article (short.hook_clip = false)")
        return None
    try:
        sys.path.insert(0, str(S.ROOT / "tools"))
        import gen_image as G
        import video_clip as VC
        ok, spent = VC.allowed_now(0.45)
        if not ok:
            report.append(f"hook clip skipped: clip budget reached (${spent:.2f} of ${VC.MONTH_CAP:.0f} this month)")
            return None
        photo, fx = shots[0]["img"], shots[0].get("fx", 0.5)
        out = tmp / "hook-clip.mp4"
        for attempt, motion in ((1, HOOK_MOTION), (2, HOOK_STILL)):
            info = VC.make(photo, f"A {CLIP_SEC}-second clip. {motion}", out, "720p", fx, note=slug,
                           duration=f"{CLIP_SEC}s", negative=HOOK_NEGATIVE)
            (OUT / f"{slug}-clip.jsonl").open("a", encoding="utf-8").write(json.dumps(
                {k: v for k, v in info.items() if k != "response"}) + "\n")
            dur = S.duration(out)
            good, note = clip_ok(G, out, VC.first_frame(photo, fx))
            if good and dur >= 2.0:
                hook_end = beats[1]["_t0"] if len(beats) > 1 else dur
                # the clip runs for the hook beat; a hook slightly longer than the clip holds the last frame
                end = hook_end if hook_end <= dur + 1.5 else dur
                report.append(f"hook clip used: first {end:.1f} s move (${info['cost_usd']:.2f}, try {attempt}): {note}")
                return ClipReader(out), end
            report.append(f"hook clip try {attempt} rejected (${info['cost_usd']:.2f}): {note}")
            if not VC.allowed_now(0.45)[0]:
                break
    except Exception as e:
        report.append(f"hook clip skipped: {str(e)[:160]}")
    return None


def beat_blob(b):
    return " ".join(str(b.get(k) or "") for k in ("text", "visual", "overlay"))


def footage_plan(beats):
    """How each beat is pictured: stock exterior, a moving clip of our own photo, or that photo held still."""
    import clips as CL
    ai = [0] if beats else []  # one clip: the hook. Every later beat stays a still or stock.
    lines = []
    for i, b in enumerate(beats):
        names = []
        for im in (b.get("_imgs") or [b.get("_img")]):
            if im:
                names.append(Path(str(im)).name)
        if b.get("stock") is False:
            lines.append(f"beat {i + 1}: pinned still ({', '.join(names[:4])}) — {(b.get('text') or '').strip()}")
            continue
        stock = [n for n in names if CL.stock_topic_for_photo(n)]
        own = [n for n in names if n not in stock]
        parts = []
        if i in ai and (own or not stock):
            parts.append("own-photo AI clip" + (f" ({', '.join(own[:2])})" if own else ""))
        elif own or not stock:
            parts.append("own-photo still" + (f" ({', '.join(own[:2])})" if own else ""))
        if stock:
            parts.append("stock exterior (" + ", ".join(stock) + ")")
        lines.append(f"beat {i + 1}: {' + '.join(parts)} — {(b.get('text') or '').strip()}")
    return lines, ai


def own_photo_clips(beats, shots, tmp, slug, report, ai_beats):
    """Turn the hook photo into one short clip. STORY_CLIP=0 or a local silent preview skips the paid call.
    A preview_slug render does call it, so the preview matches the real Short."""
    if not ai_beats:
        return
    if os.environ.get("STORY_CLIP", "1") == "0" or os.environ.get("STORY_PREVIEW") == "1" or not os.environ.get("GEMINI_API_KEY"):
        report.append(f"own-photo clip not generated (switch off or no key). A render with the key makes the hook "
                      f"({CLIP_SEC}s, about ${AI_RESERVE:.2f}, month cap $15).")
        return
    import clips as CL
    sys.path.insert(0, str(S.ROOT / "tools"))
    import gen_image as G
    import video_clip as VC
    for bi in ai_beats:
        shot = next((s for s in shots if s["beat"] == bi and not s.get("footage")
                     and not CL.stock_topic_for_photo(Path(str(s["img"])).name)), None)
        if not shot:
            report.append(f"own-photo clip beat {bi + 1}: no own photo without stock")
            continue
        out = tmp / f"own-clip-{bi}.mp4"
        used = False
        for attempt, motion in ((1, HOOK_MOTION), (2, HOOK_STILL)):
            ok, spent = VC.allowed_now(AI_RESERVE)
            if not ok:
                report.append(f"own-photo clip skipped: clip budget reached (${spent:.2f} of ${VC.MONTH_CAP:.0f})")
                break
            try:
                info = VC.make(shot["img"], f"A {CLIP_SEC}-second clip. {motion}", out, "720p",
                               shot.get("fx", 0.5), note=slug, duration=f"{CLIP_SEC}s", negative=HOOK_NEGATIVE)
            except Exception as e:
                report.append(f"own-photo clip beat {bi + 1} try {attempt} skipped: {str(e)[:160]}")
                break
            (OUT / f"{slug}-clip.jsonl").open("a", encoding="utf-8").write(
                json.dumps({k: v for k, v in info.items() if k != "response"}) + "\n")
            good, note = clip_ok(G, out, VC.first_frame(shot["img"], shot.get("fx", 0.5)))
            if good:
                shot["footage"] = {"id": f"own-{bi}", "path": str(out), "start": 0.0, "credit": "", "page": "",
                                   "licence": "own", "w": W, "h": H, "fps": FPS}
                report.append(f"own-photo clip beat {bi + 1} try {attempt}: {Path(str(shot['img'])).name} "
                              f"(${info['cost_usd']:.2f})")
                used = True
                break
            report.append(f"own-photo clip beat {bi + 1} try {attempt} rejected (${info['cost_usd']:.2f}): {note}")
        if not used and not shot.get("footage"):
            report.append(f"own-photo clip beat {bi + 1}: still photo")


def assign_images(a, beats):
    # only photos chosen for this article (its new gen/ photos first, then its own images and car galleries):
    # better to repeat a fitting photo than to show an unrelated topic photo
    own = [q for q in (resolve(x) for x in a.get("images") or []) if q]
    for m in a.get("models", []):
        own += [q for q in (S.build.STATIC / "img/models" / g for g in S.build.MODELS.get(m, {}).get("gallery", [])) if q.exists()]
    own = [q for q in dict.fromkeys(own) if q.name not in S.BLOCKED]
    if len(own) < 3:
        own += [q for q in S.photos(a) if q not in own][:3 - len(own)]
    gen = [p for p in own if "/gen/" in str(p)]
    order = gen + [p for p in own if p not in gen]
    a["_pool"] = order
    j, used = 0, {}
    for i, b in enumerate(beats):
        raw = b.get("img")
        listed = []
        if isinstance(raw, list):
            for x in raw:
                q = resolve_picture(x)
                if q and q not in listed:
                    listed.append(q)
            p = listed[0] if listed else None
        else:
            p = resolve_picture(raw) if raw else None
            if p:
                listed = [p]
        if not p:
            p = order[j % len(order)]
            if i and p == beats[i - 1]["_img"] and len(order) > 1:
                j += 1
                p = order[j % len(order)]
            j += 1
        b["_img"] = p
        b["_imgs"] = list(listed)  # the photos the beat names, in that order; a close-up library photo may follow
        for lb in ([b["lib"]] if isinstance(b.get("lib"), str) else b.get("lib") or []):
            q = S.build.STATIC / "img/lib" / lb  # checked detail photos come first
            if q.exists():
                b["_imgs"].append(q)
            else:
                print(f"::warning::library photo {lb} not found")
        for ph in ([b["photo"]] if isinstance(b.get("photo"), dict) else b.get("photo") or []):
            try:  # a real photo first where details matter (charge port, plug, screen, a real place)
                rf, fx = real_photo(a, b, ph)
                FOCUS[rf] = fx
                b["_imgs"].append(rf)
            except Exception as e:
                print(f"::warning::real photo failed: {e}")
        for sc in ([b["scene"]] if isinstance(b.get("scene"), str) else b.get("scene") or []):
            try:  # one generated photo per moment of the story: what is said is what you see
                b["_imgs"].append(gen_scene(a, b, sc))
            except Exception as e:
                print(f"::warning::scene photo failed, using an article photo: {e}")
        if b["_imgs"]:
            b["_img"] = b["_imgs"][0]
        b["_use"] = used.get(p, 0)  # 0 = whole photo; 1, 2, ... = a different close-up detail of it
        used[p] = b["_use"] + 1


XFADE = 0.15  # seconds of crossfade between shots: a short flash, not a long dissolve
SHOT_MAX = 2.0  # seconds: longer sentences are cut into several shots
FRAMINGS = [(1.0, 0.0, 0.0), (1.45, -0.28, -0.05), (1.45, 0.28, -0.05), (1.6, 0.0, -0.12), (1.35, -0.15, 0.05),
            (1.35, 0.15, 0.05)]  # (zoom, x, y offset as share of the free room): whole photo, then close-ups that
#                                  stay near the middle height, where the subject is (not the sky or the ground)
MOVES = ["in", "panL", "out", "panR", "tilt", "in"]


def load_src(p):
    from PIL import ImageEnhance
    im = Image.open(p).convert("RGB")
    im = ImageEnhance.Contrast(ImageEnhance.Color(im).enhance(1.2)).enhance(1.08)  # less flat, more colour
    room = 1.12 if im.height > im.width else 1.30  # generated vertical photos are smaller: less spare room
    s = max(H * room / im.height, W * 1.12 / im.width)  # room to move in every direction
    return im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)


def load_src_whole(p):
    """Scale a whole-car picture to cover the frame. No extra punch-in room, no padding, no stretch."""
    from PIL import ImageEnhance
    im = Image.open(p).convert("RGB")
    im = ImageEnhance.Contrast(ImageEnhance.Color(im).enhance(1.2)).enhance(1.08)
    s = max(H / im.height, W / im.width)
    return im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)


def ease(x):
    return 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, x)))


LIBDESC = {}


def anchor_of(im, b):
    """Time the voice names what photo `im` shows (a meaningful word of its library description), or None."""
    if not LIBDESC:
        f = S.ROOT / "ops/library.json"
        LIBDESC.update(json.loads(f.read_text()) if f.exists() else {})
    d = set(re.findall(r"[a-z0-9]{4,}", (LIBDESC.get(Path(str(im)).name, "") + " " +
                                          Path(str(im)).stem.replace("-", " ")).lower()))
    d -= {"tesla", "white", "black", "with", "from", "night", "behind", "photo", "close", "front", "view"}
    for w, st in b.get("_words") or []:
        if re.sub(r"[^a-z0-9]", "", w.lower()) in d:
            return st
    return None


def make_shots(beats, pool, rnd):
    """Cut every beat into shots of at most SHOT_MAX s; each shot gets its own photo or framing and its own move."""
    rot = [(im, f) for f in range(len(FRAMINGS)) for im in pool]  # every photo whole first, then close-ups
    k, shots, last = 0, [], None
    for bi, b in enumerate(beats):
        own = b.get("_imgs") or []
        # whole: each named picture once, full car in frame, gentle centred zoom only.
        # No close-up, no sideways pan, no second framing of the same file. Other Shorts leave whole unset.
        if b.get("whole") and own:
            n = len(own)
            for j, img0 in enumerate(own):
                shots.append({"img": img0, "f": 0, "move": "in", "shake": False, "whole": True,
                              "fx": 0.5, "t0": b["_t0"] + j * b["_dur"] / n,
                              "dur": b["_dur"] / n, "beat": bi})
            last = own[-1]
            continue
        # hold: keep the named picture whole and centred, with a gentle zoom only.
        # No close-up, no sideways pan. Other Shorts leave hold unset.
        if b.get("hold") and own:
            img0 = own[0]
            n = max(1, math.ceil(b["_dur"] / SHOT_MAX - 0.15))
            for j in range(n):
                shots.append({"img": img0, "f": 0, "move": "in", "shake": False,
                              "fx": 0.5, "t0": b["_t0"] + j * b["_dur"] / n,
                              "dur": b["_dur"] / n, "beat": bi})
            last = img0
            continue
        # lock: this beat named its pictures. Extra time reframes that photo.
        # The pool and a second file must not appear mid-sentence. Other Shorts leave lock unset.
        if b.get("lock") and own:
            img0 = own[0]
            n = max(1, math.ceil(b["_dur"] / SHOT_MAX - 0.15))
            for j in range(n):
                fi = 0 if j == 0 else 1 + ((j - 1) % (len(FRAMINGS) - 1))
                if bi == 0 and j == 0:
                    mv = "punch"
                elif bi == len(beats) - 1 and j == n - 1:
                    mv = "zoom"
                else:
                    mv = MOVES[(len(shots) + j) % len(MOVES)]
                shots.append({"img": img0, "f": fi, "move": mv, "shake": bool(b.get("shake")),
                              "fx": FOCUS.get(img0, 0.5), "t0": b["_t0"] + j * b["_dur"] / n,
                              "dur": b["_dur"] / n, "beat": bi})
            last = img0
            continue
        anc = [anchor_of(im, b) for im in own]
        if len(own) > 1 and any(x is not None for x in anc[1:]):  # sync: cut to each named photo when it is said
            cuts = [b["_t0"]] + [max(b["_t0"] + 0.6, x - 0.2) if x is not None else None for x in anc[1:]]
            for q in range(1, len(cuts)):  # unnamed photos: halfway between their neighbours
                if cuts[q] is None:
                    nxt = next((c for c in cuts[q + 1:] if c is not None), b["_t0"] + b["_dur"])
                    cuts[q] = (cuts[q - 1] + nxt) / 2
            cuts = sorted(cuts) + [b["_t0"] + b["_dur"]]
            spans = [(cuts[q], cuts[q + 1]) for q in range(len(own))]
            # Named photos stay on screen. Close anchors ("lights" then "fridge") used to
            # drop the middle photo when its span fell under 0.4s. Equal shares keep every
            # named file visible; a very short beat uses b["_dur"] / len(own) as the floor.
            if any(en - st < 0.5 for st, en in spans):
                n = len(own)
                share = (b["_dur"] / n) if n else b["_dur"]
                spans = [(b["_t0"] + q * share, b["_t0"] + (q + 1) * share) for q in range(n)]
            for q, im in enumerate(own):
                st, en = spans[q]
                if en <= st:
                    continue
                mv = "punch" if bi == 0 and q == 0 else MOVES[(len(shots) + rnd.randrange(2)) % len(MOVES)]
                shots.append({"img": im, "f": 0, "move": mv, "shake": bool(b.get("shake")), "fx": FOCUS.get(im, 0.5),
                              "t0": st, "dur": en - st, "beat": bi})
            last = own[-1]
            continue
        n = max(len(own), 1, math.ceil(b["_dur"] / SHOT_MAX - 0.15))
        for j in range(n):
            if own:  # this beat's own scene photos; extra shots are close-ups of them (still on topic)
                q = j * len(own) // n
                img = own[q]
                fi = 0 if j == q * n // len(own) else 1 + (j % (len(FRAMINGS) - 1))
            elif j == 0 and b.get("img"):
                img, fi = b["_img"], 0
            else:
                for _ in range(len(rot)):
                    img, fi = rot[k % len(rot)]
                    k += 1
                    if img != last or len(pool) == 1:
                        break
            last = img
            if bi == 0 and j == 0:
                mv = "punch"
            elif b.get("move") == "rise":
                mv = "rise"
            elif bi == len(beats) - 1 and j == n - 1:
                mv = "zoom"
            else:
                mv = MOVES[(len(shots) + rnd.randrange(2)) % len(MOVES)]
            shots.append({"img": img, "f": fi, "move": mv, "shake": bool(b.get("shake")), "fx": FOCUS.get(img, 0.5), "t0": b["_t0"] + j * b["_dur"] / n, "dur": b["_dur"] / n,
                          "beat": bi})
    return shots


def frame(src, sh_, t, pop_t):
    """Crop box (source pixels) at t seconds into the shot; pop_t = seconds since a key word popped (or None)."""
    sw, shh = src.size
    u = t / sh_["dur"]
    z0, fx, fy = FRAMINGS[sh_["f"]]
    mv = sh_["move"]
    z, ox, oy = z0, fx, fy
    u = t / (sh_["dur"] + XFADE)  # even, steady motion that keeps going through the crossfade (no stop-start)
    if sh_.get("whole"):
        z, ox, oy = 1.0 + 0.10 * u, 0.0, 0.0  # centred zoom, at most 1.10
    elif mv in ("in", "punch", "zoom"):
        z = z0 * (1.0 + 0.07 * u)
    elif mv == "out":
        z = z0 * (1.07 - 0.07 * u)
    elif mv in ("panL", "panR"):
        z = z0 * 1.05
        ox = fx + (0.10 if mv == "panR" else -0.10) * (u - 0.5)
    elif mv == "tilt":
        z = z0 * 1.05
        oy = fy + 0.12 * (u - 0.5)
    fh = min(H / z, shh)
    fw = min(fh * W / H, sw)
    cx = sw * sh_.get("fx", 0.5) + ox * (sw - fw) / 2
    cy = shh / 2 + oy * (shh - fh) / 2
    if mv == "rise":  # camera moves top-to-bottom: the subject seems to rise
        cy = fh / 2 + (shh - fh) * min(1.0, u)
    shake = 3.0 if mv == "rise" or sh_.get("shake") else 0.0  # shaking only fits rockets and launches
    if shake:
        cx += shake * (math.sin(t * 47.0) + 0.5 * math.sin(t * 83.0 + 1.3))
        cy += shake * (math.cos(t * 41.0) + 0.5 * math.sin(t * 71.0 + 0.7))
    cx = min(max(cx, fw / 2), sw - fw / 2)
    cy = min(max(cy, fh / 2), shh - fh / 2)
    return (cx - fw / 2, cy - fh / 2, cx + fw / 2, cy + fh / 2)


FCAP = S.font(S.FB, 92)
FPOP = S.font(S.FB, 230)
NUM = re.compile(r"^[$€£]?\d[\d.,]*[%kKmM]?$")


def norm(w):
    return re.sub(r"[^\w$€£%'-]", "", w).lower()


POP_H = 640


def pop_img(txt):
    """A key word or number, huge and yellow, on its own; two or more words on two lines (never more)."""
    words = txt.split()  # at most two lines: split where the two lines are most even
    lines = [txt] if len(words) == 1 else min(
        ([" ".join(words[:k]), " ".join(words[k:])] for k in range(1, len(words))),
        key=lambda ls: max(FPOP.getlength(x) for x in ls))
    f = FPOP
    while max(f.getlength(ln) for ln in lines) > W - 110 and f.size > 90:
        f = S.font(S.FB, f.size - 8)
    lh = int(f.size * 1.02)
    im = Image.new("RGBA", (W, POP_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    y = (POP_H - lh * len(lines)) / 2 - f.size * 0.12
    for ln in lines:
        x = (W - f.getlength(ln)) / 2
        d.text((x + 8, y + 10), ln, font=f, fill=(0, 0, 0, 150))
        d.text((x, y), ln, font=f, fill=(255, 214, 0), stroke_width=12, stroke_fill=(0, 0, 0))
        y += lh
    return im


OV = "\x00"  # marks a beat overlay (the full statement of the beat), not a key word


OV_MIN = 72  # smallest overlay font: below this it gets too small, so the sentence is split instead


def ov_lines(txt, size):
    f = S.font(S.FB, size)
    lines, cur = [], ""
    for w in txt.split():
        t = (cur + " " + w).strip()
        if f.getlength(t) <= W * 0.92 or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def ov_fits(txt):
    return len(ov_lines(txt, OV_MIN)) <= 2


def ov_split(txt):
    """Split a sentence that needs 3+ lines into two parts that each fit on 2 lines (at a colon or full stop if
    possible, otherwise in the middle)."""
    words = txt.split()
    best = None
    for k in range(1, len(words)):
        a, b = " ".join(words[:k]), " ".join(words[k:])
        if not (ov_fits(a) and ov_fits(b)):
            continue
        score = abs(len(a) - len(b)) - (40 if words[k - 1][-1:] in ":.;,!?" else 0)
        if best is None or score < best[0]:
            best = (score, a, b)
    return [best[1], best[2]] if best else [txt]


def overlay_img(txt, dark=False):
    """Sound-off text (9 Nov 2026, v3.1): the beat's statement, big white letters with a thick black edge,
    numbers and years in yellow, centred, at most 2 lines; stays on screen for the whole beat. dark=True puts a soft
    semi-transparent band behind it (bright backgrounds: explosions, sunsets)."""
    words = txt.split()
    f = S.font(S.FB, 104)
    while True:
        lines, cur = [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if f.getlength(t) <= W * 0.92 or not cur:
                cur = t
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        if len(lines) <= 2 or f.size <= OV_MIN:
            break
        f = S.font(S.FB, f.size - 4)
    lh = int(f.size * 1.08)
    im = Image.new("RGBA", (W, POP_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    y = (POP_H - lh * len(lines)) / 2 - f.size * 0.1
    if dark:
        pad = 34
        d.rounded_rectangle((W * 0.03, y - pad + f.size * 0.1, W * 0.97, y + lh * len(lines) + pad * 0.6), radius=28,
                            fill=(0, 0, 0, 120))
    sp = f.getlength(" ")
    for ln in lines:
        x = (W - f.getlength(ln)) / 2
        for w in ln.split():
            col = (255, 214, 0) if re.search(r"\d|\$|%|€|£", w) else (255, 255, 255)
            d.text((x + 6, y + 8), w, font=f, fill=(0, 0, 0, 140))
            d.text((x, y), w, font=f, fill=col, stroke_width=10, stroke_fill=(0, 0, 0))
            x += f.getlength(w) + sp
        y += lh
    return im


def find_pops(b, words, t0):
    """Pop words of a beat: its "pop" list (words or phrases as spoken, shown as written in "pop") or, without
    one, words in capitals and numbers. Returns (start, end, text) on the video timeline."""
    wanted = b.get("pop")
    if wanted is None:
        wanted = [w for w, _, _ in words if (w.strip(".,!?;:").isupper() and len(re.sub(r"\W", "", w)) > 1)
                  or NUM.match(w.strip(".,!?;:"))]
    out = []
    for p in wanted if isinstance(wanted, list) else [wanted]:
        shown, say = (p.get("show"), p.get("say")) if isinstance(p, dict) else (p, p)
        toks = [norm(x) for x in str(say).split()]
        for k in range(len(words) - len(toks) + 1):
            if [norm(w) for w, _, _ in words[k:k + len(toks)]] == toks:
                st, en = words[k][1], words[k + len(toks) - 1][2]
                out.append((t0 + st - 0.15, t0 + max(en, st + 0.9), str(shown).strip(".,;: ").upper()))
                break
    return out


def caption_img(words):
    txt = S.strip_audio_tags(" ".join(words)).strip()
    im = Image.new("RGBA", (W, 330), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    sp = FCAP.getlength(" ") + 18  # the thick outline eats into normal word spacing
    lines = S.wrap(d, txt, FCAP, W - 160)
    y = 165 - len(lines) * 55
    for ln in lines:
        ws = ln.split(" ")
        x = (W - sum(FCAP.getlength(w) for w in ws) - sp * (len(ws) - 1)) / 2
        for wd in ws:
            hot = wd.isupper() and len(re.sub(r"\W", "", wd)) > 1  # capitals = spoken emphasis -> yellow
            d.text((x, y), wd, font=FCAP, fill=(255, 214, 0) if hot else (255, 255, 255),
                   stroke_width=8, stroke_fill=(0, 0, 0))
            x += FCAP.getlength(wd) + sp
        y += 110
    return im


def groups(words, t0):
    """Caption groups of up to 3 words: (start, end, words) on the video timeline."""
    out, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) == 3 or re.search(r"[.,!?;:]$", w[0]):
            out.append((t0 + cur[0][1], t0 + cur[-1][2], [x[0] for x in cur]))
            cur = []
    if cur:
        out.append((t0 + cur[0][1], t0 + cur[-1][2], [x[0] for x in cur]))
    for i in range(len(out) - 1):  # keep each group up until the next one starts (no flicker)
        out[i] = (out[i][0], max(out[i][1], out[i + 1][0]), out[i][2])
    return out


def title_card(a, lang):
    """The opening title, big and centred: yellow words plus a red block (story Shorts always use red)."""
    lb = a.get("label") or {}
    t = lb.get(lang) or {}
    st = {"k": "a", "y": "a", "tag": "a", "w": "c", "s": "c"}.get(lb.get("style", "a"), lb.get("style", "a"))
    txt, sub = (t.get("text") or a[lang]["title"]).strip(), t.get("sub", "").strip()
    if st == "r":
        rows = [("block", txt)]
    elif st == "a":
        rows = [("block", sub), ("big", txt)] if sub else [("big", txt)]
    else:  # "c" and "n": the big yellow words on top, the red block below
        rows = [("big", sub or txt), ("block", txt if sub else "")]
    rows = [r for r in rows if r[1]]
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    fonts = []
    for kind, x in rows:
        f = S.font(S.FB, 150 if kind == "big" else 165)  # the red block (often the number) at least as big
        while f.getlength(x) > W - (120 if kind == "big" else 190) and f.size > 60:
            f = S.font(S.FB, f.size - 6)
        fonts.append(f)
    gap = 30
    heights = [f.size * (1.05 if k == "big" else 1.35) for (k, _), f in zip(rows, fonts)]
    y = H * 0.50 - (sum(heights) + gap * (len(rows) - 1)) / 2  # in the exact centre of the frame
    for (kind, x), f, h in zip(rows, fonts, heights):
        w = f.getlength(x)
        if kind == "big":
            d.text(((W - w) / 2 + 8, y + 10), x, font=f, fill=(0, 0, 0, 150))
            d.text(((W - w) / 2, y), x, font=f, fill=(255, 214, 0), stroke_width=12, stroke_fill=(0, 0, 0))
        else:
            pad = f.size * 0.32
            d.rectangle([(W - w) / 2 - pad + 8, y + 10, (W + w) / 2 + pad + 8, y + h + 10], fill=(0, 0, 0, 110))
            d.rectangle([(W - w) / 2 - pad, y, (W + w) / 2 + pad, y + h], fill=(214, 24, 30))
            d.text(((W - w) / 2, y + (h - f.size) / 2 - f.size * 0.08), x, font=f, fill=(255, 255, 255))
        y += h + gap
    return im


SLOGAN = {"en": "Like and subscribe, for the full story go to Trending Tesla dot com. I'll see you there!",
          "nl": "Like en abonneer, voor het hele verhaal ga je naar Trending Tesla punt com. Tot daar!"}
RED = (214, 24, 30)


def brand_img():
    """The small TrendingTesla logo top left, on every frame of the story (the end card has the big one)."""
    im = Image.new("RGBA", (W, 200), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = S.font(S.FX, 50)
    d.text((60, 92), "Trending", font=f, fill="#fff", stroke_width=2, stroke_fill=(30, 30, 34))
    d.text((60 + d.textlength("Trending", font=f), 92), "Tesla", font=f, fill="#ff2d24", stroke_width=2,
           stroke_fill=(30, 30, 34))
    return im


def check_brand(out, logo):
    """Stop when the logo is missing in the finished video (it must never silently disappear again)."""
    fr = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", "3.0", "-i", str(out), "-frames:v", "1", "-f", "rawvideo",
                         "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    img = Image.frombytes("RGB", (W, H), fr[:W * H * 3])
    pts = [(x, y) for x in range(0, W, 2) for y in range(0, 200, 2)
           if (p := logo.getpixel((x, y)))[3] > 200 and p[0] > 240 and p[1] > 240]  # the white "Trending" letters
    if not pts or sum(sum(img.getpixel(q)) / 3 for q in pts) / len(pts) < 200:
        sys.exit("::error::the TrendingTesla logo is missing in the story Short")


def promise_img(lang):
    """Small silent line on the last beat: where the full story is (the Short itself loops, so nothing is spoken)."""
    t = {"en": "FULL STORY: ", "nl": "HELE VERHAAL: "}[lang]
    f = S.font(S.FB, 46)
    im = Image.new("RGBA", (W, 90), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    parts = [(t, (255, 255, 255)), ("Trending", (255, 255, 255)), ("Tesla", RED), (".com", (255, 255, 255))]
    x = (W - sum(f.getlength(p) for p, _ in parts)) / 2
    for p, c in parts:
        d.text((x, 20), p, font=f, fill=c, stroke_width=5, stroke_fill=(0, 0, 0))
        x += f.getlength(p)
    return im


def end_card(lang, bg=None):
    """The closing card: blurred last photo, a dark band, red LIKE & SUBSCRIBE pill, TrendingTesla.com."""
    from PIL import ImageFilter, ImageOps
    if bg is not None:
        im = ImageOps.fit(bg, (W, H)).filter(ImageFilter.GaussianBlur(18))
        im = Image.blend(im, Image.new("RGB", (W, H), (0, 0, 0)), 0.45)
    else:
        im = Image.new("RGB", (W, H), (12, 12, 14))
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    cy = H * 0.50
    d.rectangle((0, cy - 190, W, cy + 170), fill=(0, 0, 0, 150))
    fp = S.font(S.FB, 64)
    t1 = {"en": "LIKE & SUBSCRIBE", "nl": "LIKE & ABONNEER"}[lang]
    pw, ph = fp.getlength(t1) + 80, 104
    d.rounded_rectangle(((W - pw) / 2, cy - 150, (W + pw) / 2, cy - 150 + ph), radius=22, fill=RED + (255,))
    bb = fp.getbbox(t1)
    d.text(((W - fp.getlength(t1)) / 2, cy - 150 + (ph - (bb[3] + bb[1])) / 2), t1, font=fp, fill="white")
    fs = 136
    parts = [("Trending", (255, 255, 255)), ("Tesla", RED), (".com", (255, 255, 255))]
    while True:
        f = S.font(S.FB, fs)
        tw = sum(f.getlength(t) for t, _ in parts)
        if tw < W * 0.92 or fs < 60:
            break
        fs -= 4
    x, y = (W - tw) / 2, cy - 10
    for t, c in parts:
        d.text((x, y), t, font=f, fill=c, stroke_width=3, stroke_fill=(0, 0, 0))
        x += f.getlength(t)
    return Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")


def main():
    slug = sys.argv[1]
    lang = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] in ("en", "nl") else "en"
    # A reviewed file is copied. The story list on the article must not render a second video.
    if S.use_approved_render(slug, lang):
        return
    S.LANG[0] = lang
    a = S.load(slug)
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / f"story-{slug}"
    tmp.mkdir(exist_ok=True)
    beats = beats_from(a, lang)
    if S.free_tts_selected("short"):
        print(f"::notice::Short voice: Kokoro am_fenrir at speed {os.environ.get('FREE_TTS_SPEED', '1.0')}")
    else:
        print("::notice::Short voice: ElevenLabs")
    # the end card speaks the slogan; a script that ends with its own "for the full story..." / "like and
    # subscribe" would say it twice (5 Nov 2026), so such closing sentences are taken out of the last beat
    outro = re.compile(r"\s*(?:[^.!?]*\b(?:full story|like and subscribe|trending ?tesla(?:\.com| dot com)|"
                       r"see you there)\b[^.!?]*[.!?]?)+\s*$", re.I)
    last = beats[-1]
    cut = outro.sub("", last["text"]).strip()
    if cut and cut != last["text"].strip():
        print(f"::notice::closing call to action dropped from the script (the end card says it): {last['text'][len(cut):].strip()}")
        last["text"] = cut
    elif not cut and len(beats) > 1:
        beats.pop()
    # XFADE and SHOT_MAX apply to every format. Overlay beats used to force 0.18 / 2.0; they follow the constants now.
    for b in beats:  # an unknown part name (a script once used "loop" for the last beat) must never stop the video
        if b.get("part") not in SPEED:
            b["part"] = "payoff" if b is not beats[0] else "hook"
    plan_moves(beats)
    assign_images(a, beats)

    # 1. voice, then the timeline. Kokoro speaks the whole Short once and the beats are cut from
    # that recording's word timings. STORY_PREVIEW=1 skips the voice. TTS_ENGINE=elevenlabs still
    # voices each beat on its own and stitches the old gaps.
    preview = os.environ.get("STORY_PREVIEW") == "1"
    caps, pops, voice_file = [], [], None
    if not preview and S.free_tts_selected("short"):
        body_end, voice_file = voice_continuous(beats, lang, tmp, caps, pops)
    else:
        body_end = voice_separate(beats, lang, tmp, caps, pops, preview)
    slog = tmp / "slogan.mp3"
    if ENDCARD:
        tts(SLOGAN[lang], 1.05, slog)
        end_sec = max(END_SEC, S.duration(slog) + 0.8)
    else:
        end_sec = 0.0
    total = body_end + end_sec
    if total > MAX_SEC:
        print(f"::warning::story Short is {total:.1f}s (over {MAX_SEC} s): write a shorter script (15-35 s)")

    # 2. sound: voice on the timeline, plus a beat's own natural sfx when the script names one
    pay = next((b["_t0"] for b in beats if b["part"] == "payoff"), None)
    if voice_file:
        layers = [(voice_file, VOICE_LEAD, 1.0)]
    else:
        layers = [(b["_voice"], b["_t0"] + (0.25 if i == 0 else 0), 1.0) for i, b in enumerate(beats) if b.get("_voice")]
    if ENDCARD:
        layers.append((slog, body_end + 0.2, 1.0))
    try:
        # a beat's own natural sound still plays; the generic impact hit and the drone do not, unless USE_DEFAULT_SFX
        if preview:
            raise RuntimeError("preview")
        hook_sfx = beats[0].get("sfx")
        if hook_sfx or USE_DEFAULT_SFX:
            layers.append((sfx(hook_sfx or DEFAULT_SFX["hook"], 4.0 if hook_sfx else 2.5, tmp), 0.0, SFX_VOL))
        if USE_DEFAULT_SFX:
            if MUSIC_BED:
                bed_len = (pay or body_end) - beats[0]["_dur"]
                if bed_len > 3:
                    layers.append((sfx(DEFAULT_SFX["bed"], min(22.0, bed_len), tmp), beats[0]["_dur"], BED_VOL))
            if pay:
                layers.append((sfx(DEFAULT_SFX["payoff"], 2.5, tmp), pay, SFX_VOL * 0.8))
        for b in beats[1:]:
            if b.get("sfx"):
                layers.append((sfx(b["sfx"], min(6.0, b["_dur"]), tmp), b["_t0"], SFX_VOL))
    except Exception as e:  # sound effects are a bonus: never fail the video on them
        print(f"::warning::sound effects skipped: {e}")
    audio = tmp / "mix.m4a"
    if not layers:  # picture-only preview: silent track, same length as the shots
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                        "-t", f"{total:.2f}", "-c:a", "aac", "-b:a", "128k", str(audio)], check=True)
        cmd = None
    else:
        cmd = ["ffmpeg", "-y", "-loglevel", "error"]
        for f, _, _ in layers:
            cmd += ["-i", str(f)]
        # every layer fades in over 30 ms and the whole mix over 80 ms: no click or crackle where a sound starts
        fl = [f"[{k}:a]aresample=44100,aformat=channel_layouts=stereo,afade=t=in:d=0.03,adelay={int(st * 1000)}|{int(st * 1000)},"
              f"volume={v}[a{k}]" for k, (_, st, v) in enumerate(layers)]
        fl.append("".join(f"[a{k}]" for k in range(len(layers))) +
                  f"amix=inputs={len(layers)}:normalize=0,alimiter=limit=0.95,apad,atrim=0:{total:.2f},afade=t=in:d=0.08,afade=t=out:st={total - 0.3:.2f}:d=0.3[out]")
        subprocess.run(cmd + ["-filter_complex", ";".join(fl), "-map", "[out]", "-c:a", "aac", "-b:a", "192k",
                              "-ar", "44100", str(audio)], check=True)

    # 3. picture: every frame moves; label on the opening shot; captions; end card
    label, ltop = title_card(a, lang), H * 0.60
    capimgs = {}
    out = OUT / (f"{slug}-{lang}-short-preview.mp4" if preview else f"{slug}-{lang}-short.mp4")
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", str(audio), "-map", "0:v", "-map", "1:a",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                            "-c:a", "copy", "-t", f"{total:.2f}", "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    logo = brand_img()
    rnd = random.Random(slug)
    report = []  # what the overlay/timing/loop checks found (video/out/<slug>-en-short-report.txt)
    shots = make_shots(beats, a["_pool"], rnd)
    import clips as CL
    footage = CL.bind_shots(shots, beats, a, W, H, FPS, SHOT_MAX)
    report.append(CL.describe(footage))
    plan, ai_beats = footage_plan(beats)
    report.extend(plan)
    if (a.get("short") or {}).get("hook_clip") is False:
        report.append("own-photo clip not used: switched off for this article (short.hook_clip = false)")
    else:
        own_photo_clips(beats, shots, tmp, slug, report, ai_beats)
    # one paid clip only: the own-photo hook above. Do not also build the older hook clip.
    clip = None if (preview or shots[0].get("footage") or 0 in ai_beats) else hook_clip(a, beats, shots, tmp, slug, report)
    for i, b in enumerate(beats):
        if b["_dur"] > 3.0 and len({x["img"] for x in shots if x["beat"] == i}) < 2:
            report.append(f"beat {i + 1}: {b['_dur']:.1f} s with only 1 photo (rule: switch photo after 3 s)")
    print(f"{len(shots)} shots, {len(set(x['img'] for x in shots))} photos")
    try:
        endimg = end_card(lang, load_src(shots[-1]["img"])) if ENDCARD else None
    except Exception as e:
        print(f"::warning::end card background skipped: {e}")
        endimg = end_card(lang)
    promise = promise_img(lang)
    bright, banded = {}, set()
    last_t0 = beats[-1]["_t0"]
    srcs = {}
    active = {"i": None, "reader": None}

    def real_frame(index, shot):
        info = shot.get("footage")
        if not info:
            if active["reader"]:
                active["reader"].close()
                active["reader"] = None
                active["i"] = None
            return None
        if active["i"] != index:
            if active["reader"]:
                active["reader"].close()
            active["reader"] = CL.Reader(info["path"], info["w"], info["h"], info["fps"], info["start"])
            active["i"] = index
        return active["reader"].next()

    n = int(round(total * FPS))
    si = 0
    hook_end = beats[1]["_t0"] if len(beats) > 1 else body_end
    label_end = min([p[0] for p in pops] + [2.2])
    # key words fill each sentence: the first one shows from the start of its sentence (after the label), each one
    # stays until the next one, and never runs into the next sentence (that is another subject)
    pops.sort()
    held = []
    for k, (p0, p1, txt, bi) in enumerate(pops):
        bstart = max(beats[bi]["_t0"] + 0.1, label_end) if bi else p0
        bend = beats[bi]["_t0"] + beats[bi]["_dur"]
        first = k == 0 or pops[k - 1][3] != bi
        nxt = pops[k + 1][0] if k + 1 < len(pops) and pops[k + 1][3] == bi else bend
        held.append((min(p0, bstart) if first else p0, max(p1, nxt), txt))
    pops = held
    # the hook as big text from the very first frame to the end of the hook beat (8 Nov 2026)
    hook_text = ((a.get("short") or {}).get("hook_text") or "").strip().upper()
    if hook_text:
        pops = [(0.0, hook_end, hook_text)] + [p for p in pops if p[0] >= hook_end - 0.05]
        label_end = 0.0
    if any(b.get("overlay") for b in beats):  # one permanent statement per beat, from frame 1 to the end
        pops = []
        for i, b in enumerate(beats):
            if b.get("overlay"):
                t0 = 0.0 if i == 0 else b["_t0"]
                t1 = beats[i + 1]["_t0"] if i + 1 < len(beats) else body_end
                txt = b["overlay"].strip()
                parts = [txt] if ov_fits(txt) else ov_split(txt)
                if len(parts) == 2:
                    mid = t0 + (t1 - t0) / 2
                    pops += [(t0, mid, OV + parts[0]), (mid, t1, OV + parts[1])]
                    report.append(f"beat {i + 1}: overlay too long for 2 lines, split into \"{parts[0]}\" / \"{parts[1]}\"")
                else:
                    pops.append((t0, t1, OV + txt))
                    if not ov_fits(txt):
                        report.append(f"beat {i + 1}: overlay needs 3 lines even when split: shorten it")
                d = t1 - t0
                if d < 1.2:
                    report.append(f"beat {i + 1}: {d:.1f} s (the line is too short to read)")
                elif d > 8.0:
                    report.append(f"beat {i + 1}: {d:.1f} s (a long line; the picture holds until the next sentence starts)")
        # v4 (9 Nov 2026): a smart loop - the last line must NOT repeat the hook, it must run on into it
        if S.spoken(beats[0]["text"], lang).strip().lower() == S.spoken(beats[-1]["text"], lang).strip().lower() or \
                (beats[0].get("overlay") or "").strip().lower() == (beats[-1].get("overlay") or "").strip().lower():
            report.append("loop: the last beat repeats the hook word for word (rule v4: a different line that runs on into it)")
        else:
            report.append(f"loop: \"{beats[-1]['text'].strip()}\" -> \"{beats[0]['text'].strip()}\"")
        label_end = 0.0
    covered = sum(min(p1, body_end) - max(p0, 0) for p0, p1, _ in pops if p1 > p0) / max(body_end, 0.1)
    print(f"text on screen {covered * 100:.0f}% of the Short")
    if covered < 0.7:
        print(f"::warning::big text only {covered * 100:.0f}% of the time (rule: at least 70%): give every beat key words")
    for k in range(n):
        tt = k / FPS
        if tt >= body_end:
            fr = endimg.copy()
            zz = 1 + 0.03 * (tt - body_end) / end_sec
            if zz > 1:
                cw, ch = W / zz, H / zz
                fr = fr.resize((W, H), Image.BILINEAR, box=((W - cw) / 2, (H - ch) / 2, (W + cw) / 2, (H + ch) / 2))
            enc.stdin.write(fr.tobytes())
            continue
        while si + 1 < len(shots) and tt >= shots[si + 1]["t0"]:
            si += 1
        shot = shots[si]
        if shot["img"] not in srcs:
            srcs[shot["img"]] = load_src_whole(shot["img"]) if shot.get("whole") else load_src(shot["img"])
        src = srcs[shot["img"]]
        st = tt - shot["t0"]
        pg = next((p for p in pops if p[0] <= tt < p[1]), None)
        box = frame(src, shot, st, (tt - pg[0]) if pg else None)
        real = real_frame(si, shot)
        moving = real if real is not None else (clip[0].next() if clip and tt < clip[1] else None)
        fr = moving.copy() if moving is not None else src.resize((W, H), Image.BILINEAR, box=box)
        xf = min(XFADE, 0.6 * shot["dur"], 0.6 * shots[si - 1]["dur"]) if si > 0 else 0
        prev_real = bool(shots[si - 1].get("footage")) if si else False
        if shot.get("footage") or prev_real or (clip and tt < clip[1] + 0.2):
            xf = 0  # hard cut around real footage, and out of the AI hook clip
        if xf > 0.01 and st < xf:  # smooth crossfade from the previous shot, which keeps moving meanwhile
            pv = shots[si - 1]
            if pv["img"] not in srcs:
                srcs[pv["img"]] = load_src_whole(pv["img"]) if pv.get("whole") else load_src(pv["img"])
            pbox = frame(srcs[pv["img"]], {**pv, "dur": pv["dur"] + XFADE}, tt - pv["t0"], None)
            prev = srcs[pv["img"]].resize((W, H), Image.BILINEAR, box=pbox)
            fr = Image.blend(prev, fr, ease(st / xf))
        fr = fr.convert("RGBA")
        bi = 0 if tt < hook_end else 1
        if tt < label_end:  # the label alone for a moment: what the story is about
            fr.alpha_composite(label)
        cg = None if pg else next((c for c in caps if c[0] <= tt < c[1] + 0.15), None)
        if pg and pg[2].startswith(OV):  # the beat's statement: no pop-in, readable from its first frame
            # bright background behind the text (explosion, sunset): add the soft dark band; decided once per shot
            key = (si, pg[2])
            if key not in bright:
                zone = fr.crop((0, int(H * 0.36), W, int(H * 0.58))).convert("L").resize((40, 10))
                bright[key] = sum(zone.getdata()) / 400 > 150
                if bright[key]:
                    banded.add(next(k for k, b in enumerate(beats) if b["_t0"] <= max(tt, beats[0]["_t0"])
                                    and (k + 1 == len(beats) or beats[k + 1]["_t0"] > tt)) + 1)
            ck = pg[2] + ("#dark" if bright[key] else "")
            if ck not in capimgs:
                capimgs[ck] = overlay_img(pg[2][1:], dark=bright[key])
            fr.alpha_composite(capimgs[ck], (0, int(H * 0.30)))
        elif pg:  # a key word pops in big (scale 1.35 -> 1 in 0.15 s) and replaces the caption while it is spoken
            key = "POP " + pg[2]
            if key not in capimgs:
                capimgs[key] = pop_img(pg[2])
            pi = capimgs[key]
            sc = 1 + 0.35 * max(0.0, 1 - (tt - pg[0]) / 0.15) if pg[0] > 0 else 1  # frame 1 readable at once
            if sc > 1.001:
                pi = pi.resize((int(W * sc), int(POP_H * sc)), Image.BILINEAR)
                ox, oy = (pi.width - W) // 2, (pi.height - POP_H) // 2
                pi = pi.crop((ox, oy, ox + W, oy + POP_H))
            fr.alpha_composite(pi, (0, int(H * 0.36)))
        if cg:
            key = " ".join(cg[2])
            if key not in capimgs:
                capimgs[key] = caption_img(cg[2])
            # opening shot: captions above the label; afterwards in the usual place
            fr.alpha_composite(capimgs[key], (0, int(ltop - 300) if bi == 0 else int(H * 0.60)))
        if tt >= 2.0:  # no logo in the first 2 seconds: only the hook (9 Nov 2026)
            fr.alpha_composite(logo, (0, 0))
        enc.stdin.write(fr.convert("RGB").tobytes())
    enc.stdin.close()
    if clip:
        clip[0].p.kill()
    if active["reader"]:
        active["reader"].close()
    CL.close_readers(footage["readers"])
    if enc.wait():
        sys.exit("ffmpeg failed")
    check_brand(out, logo)
    S.PORTRAIT = True
    S.meta(a, lang, out)
    used = [CREDITS[x] for x in dict.fromkeys(sh["img"] for sh in shots) if x in CREDITS]
    lines = CL.credit_lines(footage["clips"])
    t = out.with_suffix(".txt")
    if t.exists():
        extra = ""
        if used:
            lab = {"en": "Photos", "nl": "Foto's"}[lang]
            extra += f"\n\n{lab}: " + "; ".join(dict.fromkeys(used))
        if lines:
            lab = {"en": "Footage", "nl": "Beeld"}[lang]
            extra += f"\n\n{lab}: " + "; ".join(f"{c['credit']} ({c['page']})" for c in lines)
        extra += f"\n\nReal footage: {footage['share'] * 100:.0f}% of screen time."
        if extra:
            t.write_text(t.read_text(encoding="utf-8").replace("\n\nTAGS:", extra + "\n\nTAGS:", 1), encoding="utf-8")
    CL.record(a["slug"], footage, S.ROOT)
    if banded:
        report.append("contrast band added behind the text on bright photos in beat(s) " + ", ".join(map(str, sorted(banded))))
    rep = OUT / f"{slug}-{lang}-short-report.txt"
    rep.write_text("\n".join(report or ["all overlay, timing and loop rules met"]) + "\n", encoding="utf-8")
    for line in report:
        print(f"::warning::{line}" if "rule" in line or "shorten" in line else f"::notice::{line}")
    print(f"::notice::Story Short {out.name} ready ({total:.1f}s, {len(beats)} shots)")


if __name__ == "__main__":
    main()
