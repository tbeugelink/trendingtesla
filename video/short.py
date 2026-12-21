"""Make a video for an article: landscape 1920x1080 (default) or a vertical Short 1080x1920 (--portrait).

Usage:  python3 video/short.py <slug> [en|nl] [--voice piper|elevenlabs]

The spoken text is the article's "short" field ({"en": "...", "nl": "..."}): a 45-60 second
script, one sentence per scene. Without it the script is built from the title and description.
Voice: Shorts use Kokoro (video/free_tts.py), am_fenrir at speed 1.0, unless TTS_ENGINE=elevenlabs.
Long videos call tts_elevenlabs without preset="short" and stay on ElevenLabs Noah.
A delivery tag is added before each spoken ElevenLabs sentence and removed again before captions.
Captions are synced with the word timestamps.
Output: video/out/<slug>-<lang>.mp4 and a matching .txt with the YouTube title, description and tags.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build  # noqa: E402

PORTRAIT = "--portrait" in sys.argv or os.environ.get("VIDEO_FORMAT") == "portrait"
W, H, FPS = (1080, 1920, 30) if PORTRAIT else (1920, 1080, 30)
# layout per format: brand y, label y, caption top y, caption line height, caption size, end screen y, label width
LAY = dict(brand=92, label=1080, cap=1250, capl=96, caps=74, end=760, lw=W - 140) if PORTRAIT else \
      dict(brand=44, label=640, cap=880, capl=78, caps=62, end=400, lw=int(W * 0.55))
FB = str(ROOT / "video/fonts/Inter-Black.otf")
FX = str(ROOT / "video/fonts/Inter-ExtraBold.otf")
OUT = ROOT / "video/out"
SITE = "trendingtesla.com"
LANG = ["en"]  # language of the video being made (set in main)
RED, YEL, BLUE = "#d61a1a", "#ffd400", "#1d5cff"



def photo_credits(a, lang):
    """Credit line for real, freely licensed photos (required by their licence)."""
    if not a.get("credits"):
        return ""
    lab = {"en": "Photos", "nl": "Foto's"}[lang]
    return f"{lab}: " + "; ".join(f"{c['credit']} ({c['page']})" for c in a["credits"]) + "\n\n"

def font(f, s):
    return ImageFont.truetype(f, s)


def load(slug):
    f = next((ROOT / "content/articles").glob(f"*-{slug}.json"))
    return json.loads(f.read_text(encoding="utf-8"))


# photos that must never appear in a video (e.g. readable licence plates or brand text on another car)
BLOCKED = {"fsd-czechia.jpg"}
# categories whose topic photos all show the same kind of subject, so any of them fits any article in it
# (not energy/charging: Powerwall vs Megapack vs solar, Supercharger vs Megacharger must not be mixed)
SAFE_TOPIC_POOL = {"fsd", "robotaxi", "software", "optimus", "factories", "earnings", "musk", "news",
                   "spacex", "starlink", "xai", "boring"}


def photos(a):
    """Article photos in order, falling back to the site's own choice."""
    build.ALL_ARTS[:] = build.load_articles()
    out = []
    for c in build.candidates(a):
        p = build.STATIC / "img" / c.split("/img/", 1)[-1] if c.startswith("/img/") else None
        if p and p.exists() and "/v/" not in c and p not in out:
            out.append(p)
    # short on photos? add the gallery of the car the article is about (never a new Roadster before its reveal)
    for m in a.get("models", []):
        if len(out) >= 5:
            break
        if m.startswith("roadster") and a.get("date", "") < "2026-10-15":
            continue
        for g in build.MODELS.get(m, {}).get("gallery", []):
            q = build.STATIC / "img/models" / g
            if q.exists() and g not in {o.name for o in out} and len(out) < 6:
                out.append(q)
    # more variety: the photos the video script names, then (for categories whose topic photos all show the same
    # kind of subject) the category's topic photos, so a long video does not keep cycling through 3 pictures
    extra = []
    for lang in ("en", "nl"):
        for b in (a.get("video") or {}).get(lang) or []:
            for x in b.get("img") or []:
                q = build.STATIC / "img" / (x if "/" in x else f"topics/{x}")
                if q.exists() and q not in out and q not in extra:
                    extra.append(q)
    if a.get("category") in SAFE_TOPIC_POOL and not a.get("models"):
        f = build.TOPIC_PHOTOS.get(a["category"]) or []
        for x in [f] if isinstance(f, str) else f:
            q = build.STATIC / "img" / (x if "/" in x else f"topics/{x}")
            if q.exists() and q not in out and q not in extra:
                extra.append(q)
    out = [q for q in out if q.name not in BLOCKED]
    extra = [q for q in extra if q.name not in BLOCKED]
    recent = sorted((x for x in build.ALL_ARTS if x["slug"] != a["slug"] and x.get("date", "") <= a.get("date", "9")),
                    key=lambda x: (x.get("date", ""), x.get("time", "")))[-8:]
    count = {}
    for x in recent:
        for c in list(build.candidates(x))[:4]:
            count[c.rsplit("/", 1)[-1]] = count.get(c.rsplit("/", 1)[-1], 0) + 1
    if len(out) > 2:  # after the opening photo: photos the latest other videos used least come first
        out = out[:1] + sorted(out[1:], key=lambda q: count.get(q.name, 0))
    out += sorted(extra, key=lambda q: count.get(q.name, 0))
    return out or [build.STATIC / "img/topics/gigafactory.jpg"]


# what the voice talks about -> which photos fit: (spoken pattern, file-name pattern, model gallery)
SUBJECTS = {
    "model-y": (r"\bmodel y\b", r"(^|/)(my[a-z]?-\d|robotaxi-my|model-y)", "model-y"),
    "model-3": (r"\bmodel 3\b", r"(^|/)(m3[a-z]?-\d|model-3)", "model-3"),
    "model-s": (r"\bmodel s\b", r"(^|/)(ms[a-z]?-\d|model-s)", "model-s"),
    "model-x": (r"\bmodel x\b", r"(^|/)(mx[a-z]?-\d|model-x)", "model-x"),
    "cybertruck": (r"\bcybertruck|cyberbeast", r"(^|/)(ct-|cb-|ctf-|cybertruck)", "cybertruck"),
    "cybercab": (r"\bcybercab", r"(^|/)(cc-\d|cybercab)", "cybercab"),
    "roadster": (r"\broadster", r"(^|/)(rd-\d|roadster)", "roadster"),
    "semi": (r"\bsemi\b", r"(^|/)semi", "semi"),
    "optimus": (r"\boptimus", r"optimus", None),
    "powerwall": (r"\bpowerwall", r"powerwall", None),
    "megapack": (r"\bmegapack|megablock", r"megapack|megablock", None),
    "starship": (r"\bstarship|spacex", r"starship|spacex|falcon", None),
    "robotaxi": (r"\brobotaxi", r"robotaxi-(my|app)|ride-", None),
}


def pool(a, subj):
    """Photos that show a subject: the article's own first, then the model gallery, then the category's photos."""
    _, fpat, gal = SUBJECTS[subj]
    if subj == "roadster" and a.get("date", "") < "2026-10-15":
        fpat = r"(^|/)roadster(?!.*20(25|26))"  # no new-Roadster pictures before its reveal
        gal = None
    names = list(build.candidates(a))
    if gal:
        names += ["/img/models/" + g for g in build.MODELS.get(gal, {}).get("gallery", [])]
    for c in [a["category"]] + a.get("also", []):
        names += ["/img/topics/" + x if "/" not in x else "/img/" + x for x in build.TOPIC_PHOTOS.get(c, [])]
    out = []
    for c in names:
        q = build.STATIC / "img" / c.split("/img/", 1)[-1] if c.startswith("/img/") else None
        if q and q.exists() and re.search(fpat, c.lower()) and q.name not in {o.name for o in out}:
            out.append(q)
    return out


OUTRO = {"en": ("LIKE & SUBSCRIBE", "Like and subscribe for more Tesla news, or go to TrendingTesla.com. I'll see you there!"),
         "nl": ("LIKE & ABONNEER", "Like en abonneer voor meer Tesla-nieuws, of ga naar TrendingTesla.com. Ik zie je daar!")}
OUTRO_SEC = 10.0
KEEP_UPPER = {"AI", "FSD", "EV", "EVS", "USA", "US", "UK", "EU", "NHTSA", "SEC", "CEO", "CFO", "HW3", "HW4", "AI5",
              "V2", "V3", "V4", "Y", "S", "X", "3", "Q1", "Q2", "Q3", "Q4", "XAI", "BYD", "NL", "DMV", "CPUC", "MW", "GW",
              "KWH", "MWH", "GWH", "MPH", "ISO", "V2L"}


NAMES = ("tesla", "elon musk", "musk", "robotaxi", "cybercab", "cybertruck", "optimus", "roadster", "semi",
                 "powerwall", "megapack", "spacex", "starship", "starlink", "twitter", "japan", "australië", "australia",
                 "china", "europa", "europe", "duitsland", "germany", "nederland", "netherlands", "waymo", "uber", "turo", "model", "austin", "texas", "giga", "terafab", "dallas")


def say_case(t):
    """Label text is in capitals; turn it into normal case so the voice does not spell words out."""
    out = []
    for w in t.replace(" - ", ", ").split():
        core = re.sub(r"[^A-Z0-9]", "", w.upper())
        out.append(w if core in KEEP_UPPER or re.search(r"\d", core) else w.lower())
    x = " ".join(out)
    x = re.sub(r"(^|[.?!]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), x)
    for name in NAMES:
        x = re.sub(rf"\b{name}\b", name.title(), x)
    for k, v in {"Spacex": "SpaceX", "Xai": "xAI", "Starship": "Starship"}.items():
        x = re.sub(rf"\b{k}\b", v, x)
    return x


def low1(t):
    """Lower-case the first letter unless the word is an acronym."""
    w = re.split(r"[\s,-]", t, 1)[0].lower()
    return t[0].lower() + t[1:] if len(t) > 1 and t[1].islower() and w not in NAMES else t


def title_say(a, lang):
    """The opening line the voice reads: the photo label, in the order it is shown."""
    sh = a.get("short") or {}
    if sh.get(f"title_{lang}"):
        return sh[f"title_{lang}"]
    lb = a.get("label") or {}
    t = lb.get(lang) or {}
    st = lb.get("style", "a")
    txt, sub = t.get("text", ""), t.get("sub", "")
    if not txt:
        return a[lang]["title"]
    parts = [txt, sub] if st == "n" else [txt] if st == "r" else [sub, txt]
    parts = [say_case(x).rstrip(".") for x in parts if x]
    if len(parts) == 1:
        x = parts[0]
    else:
        p0, p1 = parts
        q = r"^(what|why|how|who|when|which|is|are|does|do|can|will|wat|waarom|hoe|wie|wanneer|welke|is|zijn|kan|komt|gaat)\b"
        last = p0.split()[-1].lower()
        if last in {"de", "het", "een", "the", "a", "an", "van", "of", "met", "with", "to", "op", "in", "voor", "for", "en", "and"} \
                or re.match(r"^[\d€$+\-]", p0) or (re.match(q, p0, re.I) and not re.match(q, p1, re.I)):
            x = p0 + " " + low1(p1) if not re.match(r"^[A-Z][a-z]+[A-Z]|^(Tesla|Musk|Model|Powerwall|Roadster|Cybercab|Optimus)", p1) else p0 + " " + p1
        elif re.match(q, p1, re.I):
            x = p0 + ". " + p1
        else:
            x = p0 + ", " + low1(p1) if not re.match(r"^(Tesla|Musk|Model|Powerwall|Roadster|Cybercab|Optimus|Spacex|Starlink|FSD|AI)", p1) else p0 + ", " + p1
    x = x.replace(" + ", " and " if lang == "en" else " en ")
    return x if x.endswith(("?", "!", ".")) else x + "."


def script(a, lang):
    """The body text, without any closing line about the site (the outro adds that)."""
    s = (a.get("short") or {}).get(lang)
    if not s:
        s = a[lang]["title"] + ". " + a[lang]["description"]
    s = re.sub(r"\s*(More (information )?on|Meer (informatie )?op|Lees meer op|Read more on)\s+trendingtesla\.com\.?\s*$", "",
               s.strip(), flags=re.I)
    return s


def spoken(text, lang):
    """Make numbers and symbols easier to pronounce."""
    t = re.sub(r"trendingtesla\.com", "Trending Tesla dot com" if lang == "en" else "Trending Tesla punt com", text, flags=re.I)
    t = t.replace("TrendingTesla", "Trending Tesla")
    return t


# Noah, the long-form narrator. Shorts do not use this voice.
NOAH_VOICE_ID = "9hb1f7xQcMLB90qbYSY3"
# Tony Smyles, the ElevenLabs Short voice from before Kokoro. Used only when TTS_ENGINE=elevenlabs.
TONY_VOICE_ID = "q1OMOTZNtqpS50TIQtu4"
# Long videos: Eleven v4, stability 0%, similarity 0%, clone strength 0%, English.
# [enthousiast] is a delivery tag. Speech-to-text on the N1 sample did not speak it.
NARRATION_MODEL = "eleven_v4"
NARRATION_TAG = "[enthousiast]"
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
AUDIO_TAG_WORD = re.compile(r"\[[^\[\]]+\]")


def narration_voice():
    """The voice for a long video. A GitHub variable wins; otherwise Noah."""
    return (os.environ.get("ELEVENLABS_VOICE_ID") or "").strip() or NOAH_VOICE_ID


def short_voice():
    """ElevenLabs fallback for a Short when TTS_ENGINE=elevenlabs. Tony Smyles. A stored Noah id does not override it."""
    raw = (os.environ.get("ELEVENLABS_VOICE_ID") or "").strip()
    if not raw or raw == NOAH_VOICE_ID:
        return TONY_VOICE_ID
    return raw


def short_narration_body(text):
    """Tony Smyles on eleven_multilingual_v2. No delivery tag and no music settings."""
    return {
        "text": (text or "").strip(),
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {
            "stability": 0.45,
            "similarity_boost": 0.8,
            "style": 0.3,
            "use_speaker_boost": True,
            "speed": 1.07,
        },
    }


def narration_tag():
    """The delivery tag inserted before each spoken sentence. Empty, 0, or off disables it."""
    raw = os.environ.get("ELEVENLABS_AUDIO_TAG")
    if raw is None:
        return NARRATION_TAG
    raw = raw.strip()
    if raw.lower() in ("", "0", "off", "none"):
        return ""
    if not (raw.startswith("[") and raw.endswith("]")):
        raw = f"[{raw.strip('[]')}]"
    return raw


def tag_sentences(text, tag=None):
    """Put the delivery tag in front of every sentence. The script itself is left unchanged."""
    tag = NARRATION_TAG if tag is None else tag
    text = (text or "").strip()
    if not tag or not text:
        return text
    parts = [p.strip() for p in SENTENCE_BREAK.split(text) if p.strip()]
    return " ".join(p if p.startswith(tag) else f"{tag} {p}" for p in parts)


def strip_audio_tags(text):
    """Remove delivery tags so they cannot reach captions, titles, or descriptions."""
    cleaned = AUDIO_TAG_WORD.sub(" ", text or "")
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip()


def alignment_without_tags(chars, starts, ends, tag):
    """Drop the tag characters so timestamps still line up with the untagged script."""
    if not tag or not chars:
        return chars, starts, ends
    text = "".join(chars)
    drop = [False] * len(text)
    for match in re.finditer(re.escape(tag) + r"\s*", text):
        for i in range(match.start(), match.end()):
            drop[i] = True
    kept = [(c, s, e) for c, s, e, gone in zip(chars, starts, ends, drop) if not gone]
    if not kept:
        return chars, starts, ends
    return [c for c, _, _ in kept], [s for _, s, _ in kept], [e for _, _, e in kept]


def narration_body(text, speed=None):
    """The request body for one narration. v4 has no style or speed slider."""
    model = (os.environ.get("ELEVENLABS_MODEL") or NARRATION_MODEL).strip() or NARRATION_MODEL
    settings = {
        "stability": float(os.environ.get("ELEVENLABS_STABILITY", "0")),
        "similarity_boost": float(os.environ.get("ELEVENLABS_SIMILARITY", "0")),
    }
    if "v4" in model:
        settings["clone_strength"] = float(os.environ.get("ELEVENLABS_CLONE_STRENGTH", "0"))
    else:
        if os.environ.get("ELEVENLABS_STYLE") not in (None, ""):
            settings["style"] = float(os.environ["ELEVENLABS_STYLE"])
        settings["use_speaker_boost"] = True
        pace = speed if speed is not None else os.environ.get("ELEVENLABS_SPEED")
        if pace not in (None, ""):
            settings["speed"] = float(pace)
    return {
        "text": tag_sentences(text, narration_tag()),
        "model_id": model,
        "language_code": (os.environ.get("ELEVENLABS_LANGUAGE") or "en").strip() or "en",
        "voice_settings": settings,
    }


# Eleven v4 rejects a request above 10,000 characters. Stay under that after the sentence tags.
TTS_CHAR_LIMIT = 9500


def narration_chunks(text, limit=TTS_CHAR_LIMIT):
    """Split on sentence boundaries so each tagged request fits the model limit.

    The pieces join back to the original text, including the spaces between sentences.
    """
    raw = text or ""
    tag = narration_tag()
    if len(tag_sentences(raw, tag)) <= limit:
        return [raw]
    sentences, start = [], 0
    for match in SENTENCE_BREAK.finditer(raw):
        sentences.append(raw[start:match.end()])
        start = match.end()
    if start < len(raw):
        sentences.append(raw[start:])
    groups, cur = [], ""
    for sentence in sentences:
        trial = cur + sentence
        if cur and len(tag_sentences(trial, tag)) > limit:
            groups.append(cur)
            cur = sentence
        else:
            cur = trial
    if cur:
        groups.append(cur)
    if any(len(tag_sentences(part, tag)) > 10000 for part in groups):
        raise SystemExit("one narration sentence is longer than the ElevenLabs request limit")
    return groups


def pad_alignment(source, chars, starts, ends):
    """Put back the spaces tag insertion trims, so timestamps still match the script."""
    spoken = "".join(chars)
    if spoken == source:
        return list(chars), list(starts), list(ends)
    stripped = source.strip()
    if spoken != stripped:
        return list(chars), list(starts), list(ends)
    lead = len(source) - len(source.lstrip())
    trail = len(source) - len(source.rstrip())
    t0 = starts[0] if starts else 0.0
    t1 = ends[-1] if ends else t0
    return (
        [" "] * lead + list(chars) + [" "] * trail,
        [t0] * lead + list(starts) + [t1] * trail,
        [t0] * lead + list(ends) + [t1] * trail,
    )


def tts_request(text, out_mp3, speed, voice, preset=None):
    body = short_narration_body(text) if preset == "short" else narration_body(text, speed)
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_192",
        data=json.dumps(body).encode(),
        headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"], "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        d = json.load(r)
    out_mp3.write_bytes(base64.b64decode(d["audio_base64"]))
    al = d.get("alignment") or d["normalized_alignment"]  # original characters, so text positions line up
    tag = "" if preset == "short" else narration_tag()
    chars, starts, ends = alignment_without_tags(
        al["characters"], al["character_start_times_seconds"], al["character_end_times_seconds"], tag)
    return pad_alignment(text, chars, starts, ends)


def concat_audio(parts, dest):
    listing = dest.with_suffix(".concat.txt")
    listing.write_text("".join(f"file '{Path(p).resolve()}'\n" for p in parts), encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
         "-c:a", "libmp3lame", "-b:a", "192k", str(dest)],
        check=True)
    listing.unlink(missing_ok=True)


def free_tts_selected(preset=None):
    """Kokoro speaks Shorts only. Long videos (any other preset, including none) stay on ElevenLabs Noah."""
    video_dir = str(Path(__file__).resolve().parent)
    if video_dir not in sys.path:
        sys.path.insert(0, video_dir)
    import free_tts
    return free_tts.selected(preset)


def tts_elevenlabs(text, out_mp3, speed=None, voice=None, preset=None):
    if free_tts_selected(preset):
        video_dir = str(Path(__file__).resolve().parent)
        if video_dir not in sys.path:
            sys.path.insert(0, video_dir)
        import free_tts  # free local voice (Kokoro): same return value, no API key, no cost
        return free_tts.tts_free(text, out_mp3, speed=speed, voice=voice, preset=preset)
    if voice is None:
        voice = short_voice() if preset == "short" else narration_voice()
        if LANG[0] == "nl" and os.environ.get("USE_NL_VOICE") == "1" and os.environ.get("ELEVENLABS_VOICE_ID_NL"):  # off: English voice for Dutch too
            voice = os.environ["ELEVENLABS_VOICE_ID_NL"]
    parts = narration_chunks(text)
    if len(parts) == 1:
        return tts_request(parts[0], out_mp3, speed, voice, preset)
    chars, starts, ends = [], [], []
    files, offset = [], 0.0
    for i, part in enumerate(parts):
        dest = out_mp3.with_name(f"{out_mp3.stem}-part{i}.mp3")
        c, s, e = tts_request(part, dest, speed, voice, preset)
        span = duration(dest)
        if e and e[-1] > span:
            s = [min(t, span) for t in s]
            e = [min(max(t, s[i] if i < len(s) else t), span) for i, t in enumerate(e)]
        chars += c
        starts += [t + offset for t in s]
        ends += [t + offset for t in e]
        offset += span
        files.append(dest)
        print(f"::notice::ElevenLabs part {i + 1}/{len(parts)} ({len(tag_sentences(part))} chars)")
    concat_audio(files, out_mp3)
    for dest in files:
        dest.unlink(missing_ok=True)
    return chars, starts, ends


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def is_tag_token(word):
    """True when a timestamp word is the delivery tag rather than a script word."""
    bare = word.strip(".,!?;:\"'“”")
    if AUDIO_TAG_WORD.fullmatch(bare):
        return True
    inner = narration_tag().strip("[]")
    return bool(inner) and bare.lower() == inner.lower()


def words_timed(chars, starts, ends):
    """Group character timestamps into words with start/end times."""
    words, cur, t0 = [], "", None
    for c, s, e in zip(chars, starts, ends):
        if c.isspace():
            if cur and not is_tag_token(cur):
                words.append((cur, t0, e))
            cur, t0 = "", None
            continue
        if t0 is None:
            t0 = s
        cur += c
        last = e
    if cur and not is_tag_token(cur):
        words.append((cur, t0, last))
    return words


def wrap(d, txt, f, maxw):
    out, cur = [], ""
    for w in txt.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= maxw or not cur:
            cur = t
        else:
            out.append(cur)
            cur = w
    out.append(cur)
    return out


def block(d, x, y, t, f, bg, fg):
    bb = f.getbbox("H")
    ch = bb[3] - bb[1]
    pad = int(ch * 0.32)
    w = d.textlength(t, font=f)
    d.rectangle([x, y, x + w + 2 * pad, y + ch + 2 * pad], fill=bg)
    d.text((x + pad, y + pad - bb[1]), t, font=f, fill=fg)
    return y + ch + 2 * pad


def outlined(d, x, y, t, f, fill, stroke):
    d.text((x, y), t, font=f, fill=fill, stroke_width=max(3, f.size // 22), stroke_fill=stroke)
    bb = f.getbbox("H")
    return y + (bb[3] - bb[1]) + int(f.size * 0.3)


def fit(d, t, f, s, maxw):
    while s > 30 and d.textlength(t, font=font(f, s)) > maxw:
        s -= 4
    return font(f, s)


PAL = {  # same colour sets as the site labels: (block bg, block text, big text, big text outline); no black
    "yr": (RED, "#fff", YEL, "#666666"), "bw": (BLUE, "#fff", "#fff", "#0b2f8f"),
    "wb": ("#fff", BLUE, "#3d7bff", "#fff"), "by": (BLUE, "#fff", YEL, "#666666"),
    "gy": ("#0c8a40", "#fff", YEL, "#666666"),
    "yk": (YEL, "#111", YEL, "#666666"),
}
SIZES = {"a": [6.6, 10.5], "c": [8, 6.2], "n": [10, 5.8], "r": [7.4, 7.4]}  # % of width, as on the site


def site_palette(slug):
    """Run the site's own photo and palette choice so the video label has the same colours."""
    arts = build.load_articles()
    build.ALL_ARTS[:] = arts
    seen = {}
    for x in sorted(arts, key=build.published):
        build.PHOTO_ORDER[x["slug"]] = seen.get(x["category"], 0)
        seen[x["category"]] = build.PHOTO_ORDER[x["slug"]] + 1
        if x.get("models"):
            gk = "g:" + (build.MODELS[x["models"][0]].get("parent") or x["models"][0])
            build.GALLERY_ORDER[x["slug"]] = seen.get(gk, 0)
            seen[gk] = build.GALLERY_ORDER[x["slug"]] + 1
    build.assign_photos(arts)
    build.assign_palettes(arts)
    return build.PALETTE.get(slug, "yr")


def label_overlay(a, lang):
    """The photo label exactly as the site draws it: bottom-left, 2.6% margin, same type sizes and colours.
    Returns the RGBA overlay and the y of its top edge."""
    lb = a.get("label") or {}
    t = lb.get(lang) or {}
    st = {"k": "a", "y": "a", "tag": "a", "w": "c", "s": "c"}.get(lb.get("style", "a"), lb.get("style", "a"))
    txt, sub = t.get("text") or a[lang]["title"], t.get("sub", "")
    if st == "n":
        lines = [("yo", txt, False), ("bk", sub, False)]
    elif st == "r":
        lines = [("bk", txt, True)]
    else:
        if not sub:
            sub, txt = build.split2(txt)
        lines = [("bk", sub, True), ("yo", txt, True)] if st == "a" else [("yo", sub, True), ("bk", txt, True)]
    lines = [(c, x.upper(), nb) for c, x, nb in lines if x]
    bg, fg, yc, yo_line = PAL.get(site_palette(a["slug"]), PAL["yr"])
    cq = W / 100
    left = 2.6 * cq
    avail = 0.85 * W  # the site leaves room for the reading-time badge on the right
    m = SIZES.get(st, SIZES["a"])

    def parts(x, use_nb, cls):
        """Split a leading number with its unit off, shown bigger (like the site's numbig)."""
        mm = build.NUMRE.match(x) if use_nb else None
        if mm and mm.group(2).strip():
            tok = mm.group(1)
            if sum(ch.isdigit() for ch in tok) >= 2 or re.search(r"[€$%+\-–−]|[A-Z]", tok):
                return [(tok, 1.32 if cls == "yo" else 1.22), (mm.group(2), 1.0)]
        return [(x, 1.0)]

    def width(segs, f, cls):
        w = sum(font(FB, max(8, int(f * k))).getlength(s) for s, k in segs)
        return w + (0.48 * f if cls == "bk" else 0)

    segs = [parts(x, nb, c) for c, x, nb in lines]
    fs = []
    for i, (c, x, nb) in enumerate(lines):
        f = (m[1] if len(lines) == 1 else m[i]) * cq
        for _ in range(3):
            w = width(segs[i], f, c)
            if w > avail:
                f *= avail / w * 0.995
        fs.append(f)
    if len(fs) == 2:
        if st == "a":
            w0, w1 = width(segs[0], fs[0], "bk"), width(segs[1], fs[1], "yo")
            if w1 > w0 * 1.04:
                g = max(fs[1] * w0 / w1, fs[0] * 1.18)
                fs[1] = min(fs[1], g)
            fs[0] = min(fs[0], fs[1] * 0.85)
        if st == "c":
            fs[1] = min(fs[1], fs[0] * 0.9)
        if st == "n":
            fs[1] = min(fs[1], fs[0] * 0.62)
    # line boxes (CSS line-height 1 with Inter: baseline at 0.864em, 0.136em below)
    boxes = []
    for i, (c, x, nb) in enumerate(lines):
        f = fs[i]
        up = max(0.864 * f * k for _, k in segs[i] + [("", 1.0)])
        dn = max(0.136 * f * k for _, k in segs[i] + [("", 1.0)])
        if c == "bk":
            up, dn = up + 0.13 * f, dn + 0.12 * f
        gap = 0.1 * f if i else 0
        boxes.append((gap, up, dn))
    height = sum(g + u + d for g, u, d in boxes)
    # vertical Shorts: keep the label out of the bottom area that YouTube covers with title and buttons
    y = (H * 0.70 if PORTRAIT else H - 2.6 * cq) - height
    top = y
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d, ds = ImageDraw.Draw(im), ImageDraw.Draw(sh)
    for i, (c, x, nb) in enumerate(lines):
        g, up, dn = boxes[i]
        y += g
        f, base = fs[i], y + up
        if c == "bk":
            w = width(segs[i], f, c)
            ds.rectangle([left, y + 0.4 * cq, left + w, y + up + dn + 0.4 * cq], fill=(0, 0, 0, 90))
            d.rectangle([left, y, left + w, y + up + dn], fill=bg)
            xx = left + 0.24 * f
        else:
            xx = left
        for sgm, k in segs[i]:
            fo = font(FB, max(8, int(f * k)))
            if c == "bk":
                d.text((xx, base), sgm, font=fo, fill=fg, anchor="ls")
            else:
                ds.text((xx, base + 0.5 * cq), sgm, font=fo, fill=(0, 0, 0, 110), anchor="ls")
                d.text((xx, base), sgm, font=fo, fill=yc, anchor="ls", stroke_width=max(2, round(0.2 * cq)), stroke_fill=yo_line)
            xx += fo.getlength(sgm)
        y += up + dn
    sh = sh.filter(ImageFilter.GaussianBlur(cq * 0.6))
    sh.alpha_composite(im)
    return sh, top


def overlay(draw_fn):
    """Pre-render an RGBA overlay once; pasting it per frame is far cheaper than drawing text."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(im))
    return im


# Opening (viewers decide in the first 1-2 s whether to swipe away): by default the voice starts straight with
# the first sentence of the script, the label is only shown (LABEL_SEC), and the first photo starts with a quick
# punch-in. SPOKEN_TITLE=1 brings back the old opening where the voice reads the label first.
SPOKEN_TITLE = os.environ.get("SPOKEN_TITLE") == "1"
LABEL_SEC, PUNCH_SEC, PUNCH = 2.2, 1.2, 0.10
ZOOM, TR, SCENE = 1.35, 2.0, 6.0  # image headroom for zoom/pan, crossfade length, seconds per photo


def ease(x):
    return x * x * (3 - 2 * x)


def plan(a, words, total, label_end):
    """List of (start, photo). The opening photo stays for the title; after that a named car or product
    comes in about 1 s before the voice says it (the 2 s fade is then half way), other scenes last ~6 s."""
    general = photos(a)
    pools = {k: pool(a, k) for k in SUBJECTS}
    used, shown = {}, {general[0]}

    def take(subj, avoid):
        """Next photo for a subject, preferring ones not shown yet in this video."""
        lst = pools.get(subj) or general
        fresh = [ph for ph in lst if ph not in shown and ph != avoid]
        if fresh:
            ph = fresh[0]
        else:
            n = used.get(subj, 0)
            ph = next((lst[(n + j) % len(lst)] for j in range(len(lst)) if lst[(n + j) % len(lst)] != avoid), lst[0])
            used[subj] = lst.index(ph) + 1
        shown.add(ph)
        return ph

    # cues: when a subject is named (first word of the mention), from the voice timings
    toks = [(w[0].lower().strip(".,!?:;\"'()"), w[1]) for w in words]
    cues = []
    for i, (tok, t0) in enumerate(toks):
        two = tok + " " + (toks[i + 1][0] if i + 1 < len(toks) else "")
        for k, (spat, _, _) in SUBJECTS.items():
            if pools[k] and (re.match(spat, two) or re.match(spat, tok)):
                cues.append((t0, k))
                break
    scenes = [(0.0, general[0], None)]
    MIN = 3.5

    def fill_until(t_end):
        while t_end - scenes[-1][0] > SCENE + MIN:
            st, ph, sj = scenes[-1]
            scenes.append((st + SCENE, take(sj, ph), sj))

    first_free = max(label_end, 0.0)
    for t0, k in cues:
        if k == scenes[-1][2]:
            continue
        start = max(t0 - 1.0, scenes[-1][0] + MIN, first_free if len(scenes) == 1 else 0)
        if start > t0 + 2.0:
            continue
        fill_until(start)
        scenes.append((start, take(k, scenes[-1][1]), k))
    while total - scenes[-1][0] > SCENE + 2.5:
        st, ph, sj = scenes[-1]
        scenes.append((st + SCENE, take(sj if sj else None, ph), sj))
    return [(st, ph) for st, ph, _ in scenes]


def render(a, lang, audio, words, total, label_end, end_start):
    imgs = photos(a)
    shade = Image.new("L", (1, H))
    for y in range(H):
        shade.putpixel((0, y), int(185 * max(0, (y - H * 0.5) / (H * 0.5)) ** 1.25 + 120 * max(0, (H * 0.16 - y) / (H * 0.16))))
    shade = shade.resize((W, H))
    fbrand, fcap = font(FX, 50), font(FB, LAY["caps"])

    def brand(d):
        # 1px dark edge + slightly lighter red: stays sharp after video compression (red loses detail first)
        d.text((60, LAY["brand"]), "Trending", font=fbrand, fill="#fff", stroke_width=1, stroke_fill=(55, 55, 60))
        d.text((60 + d.textlength("Trending", font=fbrand), LAY["brand"]), "Tesla", font=fbrand, fill="#ff2d24",
               stroke_width=1, stroke_fill=(55, 55, 60))

    def ending(d):
        """Closing card (same as the long videos): LIKE & SUBSCRIBE in a red block above TrendingTesla.com."""
        k = 0.66 if PORTRAIT else 1.0
        f1, f2 = font(FB, int(60 * k)), font(FB, int(132 * k))
        l1 = OUTRO[lang][0]
        parts = [("Trending", "#fff"), ("Tesla", "#e8231c"), (".com", "#fff")]
        w2 = sum(d.textlength(x, font=f2) for x, _ in parts)
        w = max(d.textlength(l1, font=f1) + 60 * k, w2) + 140 * k
        h = 360 * k
        x0, y0 = (W - w) / 2, (H - h) / 2
        d.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=36, fill=(0, 0, 0, 175))
        bw = d.textlength(l1, font=f1) + 60 * k
        bx = (W - bw) / 2
        d.rounded_rectangle([bx, y0 + 44 * k, bx + bw, y0 + 136 * k], radius=14, fill="#e8231c")
        d.text((W / 2, y0 + 90 * k), l1, font=f1, fill="#fff", anchor="mm")
        x = (W - w2) / 2
        for txt, col in parts:
            d.text((x, y0 + 172 * k), txt, font=f2, fill=col)
            x += d.textlength(txt, font=f2)

    o_brand, o_end = overlay(brand), overlay(ending)
    o_label, label_top = label_overlay(a, lang)
    # captions: chunks of max ~4 words, timed from the voice
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= 4 or w[0].endswith((".", "!", "?", ",")):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    caps = {}

    def cap(txt, above=None):
        """Caption overlay; while the label shows, captions sit just above it."""
        key = (txt, above)
        if key not in caps:
            def dr(d):
                lines = wrap(d, txt, fcap, W - 140 if PORTRAIT else W - 360)
                bottom = above if above is not None else (LAY["cap"] + len(lines) * LAY["capl"] if PORTRAIT else H - 70)
                y = bottom - len(lines) * LAY["capl"]
                for ln in lines:
                    w = d.textlength(ln, font=fcap)
                    d.text(((W - w) / 2, y), ln, font=fcap, fill="#fff", stroke_width=7, stroke_fill="#000")
                    y += LAY["capl"]
            caps[key] = overlay(dr)
        return caps[key]

    # scenes: ~6 s each, but a car (or product) appears when the voice names it
    scenes = plan(a, words, total, label_end)
    starts = [st for st, _ in scenes]
    cache = {}

    def pic(path):
        if path not in cache:
            im = Image.open(path).convert("RGB")
            sc = max(H * ZOOM / im.height, W * ZOOM / im.width)
            cache[path] = im.resize((int(im.width * sc) + 1, int(im.height * sc) + 1), Image.LANCZOS)
            if len(cache) > 4:
                cache.pop(next(iter(cache)))
        return cache[path]
    out = OUT / f"{a['slug']}-{lang}{'-short' if PORTRAIT else ''}.mp4"
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
    if audio:  # pad the voice with silence so it never ends before the picture
        cmd += ["-i", str(audio), "-af", "apad", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-t", f"{total:.2f}", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "18",
            "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    black, white = Image.new("RGB", (W, H)), Image.new("RGB", (W, H), "#fff")
    nsc = len(starts)

    FOCUS = [(0.5, 0.45), (0.42, 0.5), (0.58, 0.5), (0.5, 0.55)]

    def shot(k, t):
        """Scene k at time t: a calm zoom straight in on a fixed point (no panning)."""
        im = pic(scenes[k][1])
        span = (starts[k + 1] if k + 1 < nsc else total) - starts[k] + TR
        p = ease(max(0.0, min(1.0, (t - starts[k]) / span)))
        cx, cy = FOCUS[k % len(FOCUS)]
        z = 1.0 + 0.30 * p
        if k == 0 and t < PUNCH_SEC:  # quick punch-in on the first photo, so the first frame already moves
            z *= 1.0 + PUNCH * (1 - ease(t / PUNCH_SEC))
        cw, chh = min(W * ZOOM / z, im.width), min(H * ZOOM / z, im.height)  # z=ZOOM: native pixels
        x0, y0 = (im.width - cw) * cx, (im.height - chh) * cy
        return im.resize((W, H), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + chh))

    def picture(t):
        k = max(i for i, s0 in enumerate(starts) if s0 <= t)
        fr = shot(k, t)
        if k > 0 and t - starts[k] < TR:  # crossfade from the previous photo
            fr = Image.blend(shot(k - 1, t), fr, ease((t - starts[k]) / TR))
        return Image.composite(black, fr, shade)

    n = int(total * FPS) + 1
    for fr in range(n):
        t = fr / FPS
        frame = picture(t)
        frame.paste(o_brand, (0, 0), o_brand)
        last = t >= end_start
        if t < label_end:  # opening: the article label, like the thumbnail, while the voice reads it
            frame.paste(o_label, (0, 0), o_label)
        if last:
            frame.paste(o_end, (0, 0), o_end)
        ch = next((c for c in chunks if c[0][1] <= t <= c[-1][2] + 0.25), None)
        if ch and not last and t >= label_end:
            o = cap(" ".join(w[0] for w in ch))
            frame.paste(o, (0, 0), o)
        ImageDraw.Draw(frame).rectangle([0, H - 12, int(W * t / total), H], fill="#e8231c")
        try:
            proc.stdin.write(frame.tobytes())
        except BrokenPipeError:
            break
    try:
        proc.stdin.close()
    except BrokenPipeError:
        pass
    if proc.wait() != 0:
        raise SystemExit(f"ffmpeg failed with code {proc.returncode}")
    return out


def meta(a, lang, out):
    t = a[lang]
    url = f"https://{SITE}/{'nl/' if lang == 'nl' else ''}{a['slug']}/"
    tags = ["Tesla", "TrendingTesla"] + [build.CATEGORIES[a["category"]][lang]] + \
           [build.MODELS[m]["name"] for m in a.get("models", []) if m in build.MODELS]
    read = {"en": "Read the full article", "nl": "Lees het hele artikel"}[lang]
    note = {"en": "Voice-over generated with AI (ElevenLabs); script written and checked by TrendingTesla.",
            "nl": "Voice-over gemaakt met AI (ElevenLabs); tekst geschreven en gecontroleerd door TrendingTesla."}[lang]
    if free_tts_selected("short"):
        note = note.replace("ElevenLabs", "Kokoro")
    # One claim from short.yt_title_*. The article headline stays on the site and is never cut into a lede.
    import tools.check_article as titles
    if PORTRAIT:
        raw = (a.get("short") or {}).get(f"yt_title_{lang}")
        if not raw:
            raise SystemExit(f"short.yt_title_{lang} is missing. The article headline is not the YouTube title.")
        try:
            ttl = titles.youtube_line(raw, "short")
        except ValueError as e:
            raise SystemExit(f"YouTube Short title rejected: {e}") from e
    else:
        ttl = titles.claim_text(t["title"])
        if len(ttl) > 100 or titles.ELLIPSIS.search(ttl):
            raise SystemExit("YouTube title is not cut off. Give short.yt_title a claim of at most 50 characters.")
    txt = (f"TITLE:\n{ttl}\n\nDESCRIPTION:\n{t['description']}\n\n{read}: {url}\n\n{photo_credits(a, lang)}{note}\n\n"
           f"TAGS:\n{', '.join(dict.fromkeys(tags))}\n")
    out.with_suffix(".txt").write_text(txt, encoding="utf-8")


# Reviewed renders. short.py copies the file and does not pick stock or speak a new take.
# A lock in ops/publish-once/<slug> or ops/approved-renders/<slug>.json is copied the same way.
APPROVED_RENDERS = {
    "spacex-ships-the-first-starship-booster-to-florida": {
        "file": "starship-florida/render-out/starship-booster-days-from-florida-short.mp4",
        "title": "Starship's Booster Is Days Away From Florida",
        "seconds": 29.3,
    },
    "cybercab-rides-start-in-miami-today": {
        "file": "cybercab-miami/render-out/cybercab-rides-start-in-miami-today-short.mp4",
        "title": "Cybercab Rides Start in Miami Today",
        "seconds": 29.67,
        "credit": "Footage and map: official @robotaxi posts (Miami teaser of 2 Dec 2026, Miami service-area map of 7 Dec 2026, Austin fleet and Giga Texas films).",
        "tags": ["Tesla", "TrendingTesla", "Cybercab", "Robotaxi", "Miami"],
    },
    "eu-approves-tesla-assisted-driving-for-all-members": {
        "file": "eu-assisted-driving/render-out/eu-approves-tesla-assisted-driving-for-all-members-short.mp4",
        "title": "The EU Approved Tesla Assisted Driving",
        "seconds": 29.5,
        "credit": "Photos: TrendingTesla library images of a Model Y by the European Commission in Brussels, of an Amsterdam canal street, and of the driving screen. Not photographs of the 15 December vote.",
        "tags": ["Tesla", "TrendingTesla", "FSD", "Assisted Driving", "Europe"],
    },
    "spacex-will-try-to-catch-both-starship-stages": {
        "file": "starship-double-catch/render-out/spacex-will-try-to-catch-both-starship-stages-short.mp4",
        "title": "SpaceX Will Try a Double Catch",
        "seconds": 24.7,
        "credit": (
            "Photos: Wikimedia Commons stills of earlier flights, not Flight 16. "
            "Super Heavy of flight 5 beside the tower during the catch, 13 October 2024 "
            "(Bech, Prospectprospekt and Steve Jurvetson, CC BY 2.0), an earlier booster catch. "
            "Ship 42 of flight 15 beside the tower during the catch, 14 November 2026 "
            "(SpaceX, CC BY 4.0), the ship, not the booster. "
            "The full Starship stack climbing on flight 5, 13 October 2024 (Steve Jurvetson, CC BY 2.0)."
        ),
        "tags": ["Tesla", "TrendingTesla", "SpaceX", "Starship"],
    },
    "grok-image-lawsuits-move-to-one-arkansas-judge": {
        "file": "grok-arkansas/render-out/grok-image-lawsuits-move-to-one-arkansas-judge-short.mp4",
        "title": "A Panel Sent Grok Cases to One Judge",
        "seconds": 23.61,
        "credit": (
            "Photos: Carol M. Highsmith, public domain, Library of Congress, via Wikimedia Commons. "
            "An empty courtroom and the front of the Isaac C. Parker Federal Building and U.S. Courthouse "
            "in Fort Smith, Arkansas. A federal courthouse in Arkansas, not a photograph of this proceeding "
            "or of any hearing. SpaceX headquarters in Hawthorne (SpaceX, CC0), not a photograph of any "
            "image described in the lawsuits. Chat pictures are illustrations."
        ),
        "tags": ["Tesla", "TrendingTesla", "xAI", "Grok"],
    },
}


def reviewed_source(slug):
    """(spec, source path, expected sha256 or None) for a reviewed file.

    (None, None, None) when this slug still renders. SystemExit when a lock is
    present but the bytes are not the reviewed file: a publish must not render.
    """
    if slug in APPROVED_RENDERS:
        spec = APPROVED_RENDERS[slug]
        return spec, Path(__file__).resolve().parent / spec["file"], spec.get("sha256")
    sys.path.insert(0, str(ROOT / "tools"))
    import once_video  # noqa: E402
    if not once_video.lock_files_present(slug):
        return None, None, None
    spec = once_video.matching_lock(slug)
    if not spec:
        problem = once_video.lock_problem(slug) or "reviewed render is not locked"
        raise SystemExit(f"::error::{slug}: {problem}. Nothing is rendered, uploaded or posted.")
    return spec, ROOT / spec["file"], spec["sha256"]


def use_approved_render(slug, lang):
    """Copy one reviewed MP4 into the upload path. Any other slug renders as usual."""
    if lang != "en":
        return False
    spec, src, expect = reviewed_source(slug)
    if spec is None:
        return False
    if not src.is_file():
        raise SystemExit(f"::error::approved render missing for {slug}")
    if expect and hashlib.sha256(src.read_bytes()).hexdigest() != expect:
        raise SystemExit(f"::error::approved render for {slug} does not match the locked bytes")
    probe = subprocess.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-show_entries", "format=duration",
         "-of", "json", str(src)], text=True)
    info = json.loads(probe)
    stream = (info.get("streams") or [{}])[0]
    duration = float((info.get("format") or {}).get("duration") or 0)
    if int(stream.get("width") or 0) != 1080 or int(stream.get("height") or 0) != 1920:
        raise SystemExit(f"::error::approved render for {slug} is not 1080x1920")
    if abs(duration - float(spec["seconds"])) > 0.2:
        raise SystemExit(f"::error::approved render for {slug} is {duration:.2f}s, not {spec['seconds']}s")
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / f"{slug}-{lang}-short.mp4"
    shutil.copyfile(src, dest)
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    if digest != hashlib.sha256(src.read_bytes()).hexdigest() or (expect and digest != expect):
        dest.unlink(missing_ok=True)
        raise SystemExit(f"::error::approved render copy for {slug} does not match the source file")
    import tools.check_article as titles
    claim = titles.youtube_line(spec["title"], "short")
    article = load(slug)
    url = f"https://{SITE}/{article['slug']}/"
    note = "Voice-over generated with AI (Kokoro); script written and checked by TrendingTesla."
    credit = spec.get("credit", "Photos: official SpaceX photos from @SpaceX posts of 5 and 7 Dec 2026.")
    tags = spec.get("tags", ["Tesla", "TrendingTesla", "SpaceX", "Starship"])
    dest.with_suffix(".txt").write_text(
        f"TITLE:\n{claim}\n\nDESCRIPTION:\n{article['en']['description']}\n\n"
        f"Read the full article: {url}\n\n{credit}\n\n{note}\n\nTAGS:\n{', '.join(tags)}\n",
        encoding="utf-8")
    (OUT / f"{slug}-{lang}-short-report.txt").write_text(
        f"Approved render copied unchanged ({duration:.2f}s, 1080x1920). No re-render and no stock.\n"
        f"title: {spec['title']}\n", encoding="utf-8")
    # The publish step may already have marked this as a story Short. That marker would
    # upload a re-render and skip Buffer. This file is the approved copy.
    (OUT / f"{slug}-{lang}-short.story").unlink(missing_ok=True)
    print(f"::notice::Using the approved render for {slug}. Nothing was re-rendered.")
    print(dest, f"{duration:.1f}s", "approved")
    return True


def main():
    import time
    T0 = time.time()
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    slug, lang = args[0], (args[1] if len(args) > 1 else "en")
    if use_approved_render(slug, lang):
        print(f"::notice::Video ready after {time.time() - T0:.0f}s")
        return
    LANG[0] = lang
    a = load(slug)
    OUT.mkdir(parents=True, exist_ok=True)
    title, text, outro = title_say(a, lang), script(a, lang), OUTRO[lang][1]
    o1, _, o2 = outro.rpartition(". ")  # last sentence gets its own pause, so it is not swallowed after ".com"
    pieces = [spoken(x, lang) for x in (title, text, o1 + ".", o2)]
    audio = None
    have_voice = free_tts_selected("short") or bool(os.environ.get("ELEVENLABS_API_KEY"))
    if have_voice:
        # one request for everything, so the title has the same pace and tone as the rest; then cut it in three
        mp3 = OUT / f"{slug}-{lang}-all.mp3"
        try:
            chars, cs, ce = tts_elevenlabs(" ".join(pieces), mp3, preset="short")
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8", "replace")[:300]
            print(f"::error::ElevenLabs HTTP {err.code}: {body}")
            raise SystemExit(1)
        engine = "Kokoro" if free_tts_selected("short") else "ElevenLabs"
        print(f"::notice::{engine} ok for {slug}-{lang} after {time.time() - T0:.0f}s")
        full = duration(mp3)
        joined = " ".join(pieces)
        if len(chars) != len(joined):  # should not happen; map positions proportionally
            print(f"::warning::alignment has {len(chars)} chars, text {len(joined)}")
            r = len(chars) / len(joined)
            cs = [cs[min(len(cs) - 1, int(i * r))] for i in range(len(joined))]
            ce = [ce[min(len(ce) - 1, int(i * r))] for i in range(len(joined))]
            chars = list(joined)
        segs, pos = [], 0
        for i, pc in enumerate(pieces):
            i0, i1 = pos, pos + len(pc) - 1
            while i0 < i1 and chars[i0].isspace():
                i0 += 1
            a0 = max(0.0, cs[i0] - 0.05)
            a1 = min(full, ce[i1] + 0.12) if i < len(pieces) - 1 else full
            segs.append((a0, a1))
            pos += len(pc) + 1
        body_words = [(w, s0 - segs[1][0], e0 - segs[1][0]) for w, s0, e0 in
                      words_timed(chars, cs, ce) if segs[1][0] <= s0 < segs[1][1]]
        durs = [b1 - b0 for b0, b1 in segs]
    else:  # silent preview: ~2.6 words per second
        durs = [len(x.split()) / 2.6 for x in pieces]
        body_words = [(w, i / 2.6, (i + 1) / 2.6) for i, w in enumerate(text.split())]
    # timeline: title (label on screen, no captions) -> 0.7 s -> body with captions -> outro card for 5 s
    if SPOKEN_TITLE:
        t_title = 0.3
        label_end = t_title + durs[0] + 0.25
        t_body = t_title + durs[0] + 0.7
    else:  # no spoken title: the striking first sentence starts right away, the label is only shown
        t_title, t_body = -1.0, 0.1
        label_end = LABEL_SEC
    end_start = t_body + durs[1] + 0.4
    t_out2 = end_start + durs[2] + 0.45
    total = end_start + max(OUTRO_SEC, durs[2] + 0.45 + durs[3] + 0.8)
    words = [(w, s0 + t_body, e0 + t_body) for w, s0, e0 in body_words]
    if have_voice:
        audio = OUT / f"{slug}-{lang}.m4a"
        fl = []
        for i, ((a0, a1), t0) in enumerate(zip(segs, (t_title, t_body, end_start, t_out2))):
            if t0 < 0:  # the title is not spoken
                fl.append(f"[0]atrim=0:0.01,volume=0[a{i}]")
                continue
            ms = int(t0 * 1000)
            fl.append(f"[0]atrim={a0:.3f}:{a1:.3f},asetpts=PTS-STARTPTS,afade=t=out:st={max(0, a1 - a0 - 0.04):.3f}:d=0.04,"
                      f"adelay={ms}|{ms}[a{i}]")
        fl.append("[a0][a1][a2][a3]amix=inputs=4:normalize=0:duration=longest[out]")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(mp3), "-filter_complex", ";".join(fl), "-map", "[out]",
                        "-c:a", "aac", "-b:a", "192k", str(audio)], check=True)
    out = render(a, lang, audio, words, total, label_end, end_start)
    print(f"::notice::Video {out.name} ready after {time.time() - T0:.0f}s ({total:.0f}s long)")
    meta(a, lang, out)
    print(out, f"{total:.1f}s", "audio" if audio else "silent")


if __name__ == "__main__":
    main()
