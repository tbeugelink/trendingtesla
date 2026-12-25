"""Free, local text-to-speech for Shorts: a drop-in for short.tts_elevenlabs().

Engine: Kokoro (kokoro-onnx, Apache-2.0, runs on CPU, no account and no API key).
Same return value as short.tts_elevenlabs: (chars, starts, ends) with one timestamp per character,
so short.words_timed() and the caption logic of story.py work unchanged.
Word timing comes from a local Whisper pass (faster-whisper) over the generated audio, matched to the script words.

A Short is one continuous pass. story.py joins the beats and calls tts_free once, so intonation
runs across the sentences. Kokoro's graph holds 510 phonemes (kokoro_onnx.config.MAX_PHONEME_LENGTH).
A normal 25–40s Short fits. A longer script is split on sentence boundaries and the pieces are
joined with no extra silence. sentence_pause and clause_pause are 0: the model's own pauses stay,
and the library's 0.25s / 0.1s toppings are not added.

Kokoro is the Short voice only. Long videos never call this: short.free_tts_selected() is true
only when preset == "short".

Environment (all optional):
  TTS_ENGINE       kokoro (default for Shorts) or elevenlabs (the old Tony Smyles path)
  FREE_TTS_VOICE   Kokoro voice, default am_fenrir (owner approved 10 Dec 2026)
  FREE_TTS_SPEED   speaking speed, default 1.0 (owner: 1.1 was a bit too fast, 21 Dec 2026). A per-beat speed is ignored.
  FREE_TTS_MODEL / FREE_TTS_VOICES   paths of kokoro-v1.0.onnx / voices-v1.0.bin
                   (downloaded to ~/.cache/trendingtesla-tts)
"""
import inspect
import os
import re
import subprocess
import urllib.request
from pathlib import Path

try:
    from spoken_numbers import spoken_groups
except ImportError:  # imported as video.free_tts
    from video.spoken_numbers import spoken_groups

CACHE = Path(os.environ.get("FREE_TTS_CACHE") or Path.home() / ".cache/trendingtesla-tts")
BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
VOICE = os.environ.get("FREE_TTS_VOICE", "am_fenrir")
SPEED = float(os.environ.get("FREE_TTS_SPEED", "1.0"))
# kokoro_onnx.config.MAX_PHONEME_LENGTH. phoneme_limit() reads the installed package when it can.
PHONEME_LIMIT = 510
_SPLITS = (
    re.compile(r"(?<=[.!?])\s+"),
    re.compile(r"(?<=[,;:])\s+"),
    re.compile(r"\s+"),
)
_K, _W = [], []

# Spoken respellings only. Captions and overlays keep the spelling in the script.
# Vlissingen: local Kokoro plus Whisper (the same ffmpeg path as a Short) heard
# "Flissingen" exactly. "Flissing-uh", "Flissinghen" and "Flih-sing-un" came out
# further from Flissingen, so the plain respelling stays.
PRONOUNCE = {
    "vlissingen": "Flissingen",
    "borssele": "Borsayla",
    "tennet": "Tennet",
    "mufasa": "Mufasa",
    # One token "SpaceX" comes out closer to "Base X". Two words stay "Space X".
    "spacex": "Space X",
    # Kokoro says the closed compound with a hard g. The two-word form keeps the soft j.
    "megacharger": "Mega charger",
    "megachargers": "Mega chargers",
    "supercharger": "Super charger",
    "superchargers": "Super chargers",
    # Kokoro clips the closed compound. The two-word form keeps both syllables.
    "cybercab": "Cyber cab",
    "cybercabs": "Cyber cabs",
    # kokoro-onnx phonemizes with espeak, which has no misaki [word](/ipa/) override.
    # Espeak reads "Dacia" as dˈæʃə (DASH-uh). "Dahcha" is dˈɑːtʃə (DAH-chuh).
    "dacia": "Dahcha",
}


def selected(preset=None):
    """True only for a Short that should speak with Kokoro. Long videos stay on ElevenLabs."""
    if preset != "short":
        return False
    engine = os.environ.get("TTS_ENGINE", "kokoro").strip().lower() or "kokoro"
    return engine == "kokoro"


def _file(env, name):
    p = Path(os.environ.get(env) or CACHE / name)
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(BASE + name, p)
    return str(p)


def _kokoro():
    if not _K:
        from kokoro_onnx import Kokoro
        _K.append(Kokoro(_file("FREE_TTS_MODEL", "kokoro-v1.0.onnx"), _file("FREE_TTS_VOICES", "voices-v1.0.bin")))
    return _K[0]


def _whisper():
    if not _W:
        from faster_whisper import WhisperModel
        _W.append(WhisperModel("base.en", compute_type="int8"))
    return _W[0]


def _say(w):
    core = re.sub(r"[^A-Za-z]", "", w)
    return w.replace(core, PRONOUNCE[core.lower()]) if core.lower() in PRONOUNCE else w


def _norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def phoneme_limit():
    """Kokoro's single-pass phoneme limit. 510 when the package cannot be imported."""
    try:
        from kokoro_onnx.config import MAX_PHONEME_LENGTH
        return int(MAX_PHONEME_LENGTH)
    except Exception:
        return PHONEME_LIMIT


def split_for_one_pass(text, length_of, limit):
    """Pieces of `text` that each fit in one Kokoro pass.

    A script already under `limit` comes back as one piece. Longer text is cut on
    sentence boundaries, then clauses, then words. The pieces join back with single
    spaces and no word is dropped.
    """
    text = " ".join((text or "").split())
    if not text:
        return []
    if length_of(text) <= limit:
        return [text]
    return _pack(text, length_of, limit, 0)


def _pack(text, length_of, limit, level):
    if length_of(text) <= limit or level >= len(_SPLITS):
        return [text]
    parts = [p for p in _SPLITS[level].split(text) if p]
    if len(parts) <= 1:
        return _pack(text, length_of, limit, level + 1)
    groups, cur = [], ""
    for part in parts:
        trial = f"{cur} {part}".strip()
        if cur and length_of(trial) > limit:
            groups.extend(_pack(cur, length_of, limit, level + 1))
            cur = part
        else:
            cur = trial
    if cur:
        groups.extend(_pack(cur, length_of, limit, level + 1))
    return groups


def _phoneme_len(kokoro, text, lang):
    phonemes = kokoro.tokenizer.phonemize(text, lang)
    return len(" ".join(str(phonemes).split()))


def _create_audio(kokoro, text, voice, speed, lang):
    """One Kokoro create() call. No library-added sentence or clause silence, and no sliding window."""
    params = inspect.signature(kokoro.create).parameters
    kwargs = {"voice": voice, "speed": speed, "lang": lang, "trim": True}
    # The library defaults (0.25s after a sentence, 0.1s after a clause) are stitched silence.
    # Leave the pause the model already speaks.
    if "sentence_pause" in params:
        kwargs["sentence_pause"] = 0.0
    if "clause_pause" in params:
        kwargs["clause_pause"] = 0.0
    return kokoro.create(text, **kwargs)


def _synthesize(said, voice, speed, lang="en-us"):
    """Audio for the whole narration. One create() unless the phoneme limit is exceeded."""
    import numpy as np
    kokoro = _kokoro()
    limit = phoneme_limit()

    def length_of(piece):
        return _phoneme_len(kokoro, piece, lang)

    pieces = split_for_one_pass(said, length_of, limit)
    n = length_of(said) if said else 0
    if len(pieces) <= 1:
        print(f"::notice::Kokoro one pass: {n} phonemes (limit {limit})")
    else:
        print(f"::notice::Kokoro {len(pieces)} passes: {n} phonemes exceeds the {limit} limit")
    # Isolated brand phrase, after the spoken-respelling map. Logged on every Short.
    brand = " ".join(_say(w) for w in "Dacia Sandero".split())
    brand_phonemes = kokoro.tokenizer.phonemize(brand, lang)
    print(f"::notice::Kokoro phonemes for Dacia Sandero: {brand_phonemes}")
    chunks, sr = [], 24000
    for piece in pieces:
        audio, sr = _create_audio(kokoro, piece, voice, speed, lang)
        chunks.append(np.asarray(audio))
    if not chunks:
        raise SystemExit("Kokoro produced no audio")
    return np.concatenate(chunks), sr


def _word_times(audio, sr, script_words):
    """(start, end) per script word, from Whisper word timestamps matched to the script; gaps are interpolated."""
    import librosa
    import numpy as np
    y = librosa.resample(audio.astype(np.float32), orig_sr=sr, target_sr=16000)
    segs, _ = _whisper().transcribe(y, language="en", word_timestamps=True)
    heard = [(w.word, w.start, w.end) for s in segs for w in s.words]
    a = [_norm(w) for w in script_words]
    b = [_norm(w[0]) for w in heard]
    t = [None] * len(a)
    import difflib
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            for k in range(i2 - i1):
                t[i1 + k] = (heard[j1 + k][1], heard[j1 + k][2])
    dur = len(audio) / sr
    i = 0
    while i < len(t):
        if t[i] is None:
            j = i
            while j < len(t) and t[j] is None:
                j += 1
            lo = t[i - 1][1] if i else 0.0
            hi = t[j][0] if j < len(t) else dur
            n = j - i
            for k in range(n):
                t[i + k] = (lo + (hi - lo) * k / n, lo + (hi - lo) * (k + 1) / n)
            i = j
        else:
            i += 1
    return t


def tts_free(text, out_mp3, speed=None, voice=None, preset=None):
    """Kokoro speech for `text` -> out_mp3. Returns (chars, starts, ends) like short.tts_elevenlabs.

    `speed` from a story beat is the picture pace, not the voice. FREE_TTS_SPEED (default 1.0) is what is spoken.
    Comma-grouped numbers and simple decimals are spoken as words (spoken_numbers); the captions keep the digits.
    A currency amount and the scale word after it can share one spoken phrase, and each script word still keeps its own time span.
    """
    import numpy as np
    import soundfile as sf
    text = (text or "").strip()
    out_mp3 = Path(out_mp3)
    words = text.split()
    # Each script word may become several spoken words (600,000 -> six hundred thousand).
    # spoken_groups keeps one group per script word when a unit moves onto the next token.
    groups = [[p for x in g for p in _say(x).split()] or [w] for w, g in zip(words, spoken_groups(text))]
    said = " ".join(x for g in groups for x in g)
    kokoro_voice = voice if (voice and voice.startswith(("am_", "af_", "bm_", "bf_"))) else VOICE
    audio, sr = _synthesize(said, kokoro_voice, SPEED)
    audio = np.concatenate([
        np.zeros(int(0.04 * sr), dtype=audio.dtype), audio, np.zeros(int(0.12 * sr), dtype=audio.dtype)])
    wav = out_mp3.with_suffix(".raw.wav")
    wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(wav, audio, sr)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-af",
         "highpass=f=70,equalizer=f=3200:t=q:w=1.2:g=2,acompressor=threshold=-20dB:ratio=2.5:attack=8:release=120,"
         "loudnorm=I=-16:TP=-1.5:LRA=7", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3)],
        check=True)
    wav.unlink(missing_ok=True)
    flat = _word_times(audio, sr, said.split())
    times, k = [], 0
    for g in groups:
        times.append((flat[k][0], flat[k + len(g) - 1][1]))
        k += len(g)
    chars, starts, ends = [], [], []
    for wi, (w, (t0, t1)) in enumerate(zip(words, times)):
        n = len(w)
        for k, c in enumerate(w):
            chars.append(c)
            starts.append(t0 + (t1 - t0) * k / n)
            ends.append(t0 + (t1 - t0) * (k + 1) / n)
        if wi < len(words) - 1:
            chars.append(" ")
            starts.append(t1)
            ends.append(t1)
    return chars, starts, ends
