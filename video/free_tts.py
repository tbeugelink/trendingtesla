"""Free, local text-to-speech for Shorts: a drop-in for short.tts_elevenlabs().

Engine: Kokoro (kokoro-onnx, Apache-2.0, runs on CPU, no account and no API key).
Same return value as short.tts_elevenlabs: (chars, starts, ends) with one timestamp per character,
so short.words_timed() and the caption logic of story.py work unchanged.
Word timing comes from a local Whisper pass (faster-whisper) over the generated audio, matched to the script words.

Kokoro is the Short voice only. Long videos never call this: short.free_tts_selected() is true
only when preset == "short".

Environment (all optional):
  TTS_ENGINE       kokoro (default for Shorts) or elevenlabs (the old Tony Smyles path)
  FREE_TTS_VOICE   Kokoro voice, default am_fenrir (owner approved 10 Dec 2026)
  FREE_TTS_SPEED   speaking speed, default 1.1 (owner approved 10 Dec 2026). A per-beat speed is ignored.
  FREE_TTS_MODEL / FREE_TTS_VOICES   paths of kokoro-v1.0.onnx / voices-v1.0.bin
                   (downloaded to ~/.cache/trendingtesla-tts)
"""
import os
import re
import subprocess
import urllib.request
from pathlib import Path

CACHE = Path(os.environ.get("FREE_TTS_CACHE") or Path.home() / ".cache/trendingtesla-tts")
BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
VOICE = os.environ.get("FREE_TTS_VOICE", "am_fenrir")
SPEED = float(os.environ.get("FREE_TTS_SPEED", "1.1"))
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

    `speed` from a story beat is the picture pace, not the voice. FREE_TTS_SPEED (default 1.1) is what is spoken.
    """
    import numpy as np
    import soundfile as sf
    text = (text or "").strip()
    out_mp3 = Path(out_mp3)
    said = " ".join(_say(w) for w in text.split())
    kokoro_voice = voice if (voice and voice.startswith(("am_", "af_", "bm_", "bf_"))) else VOICE
    audio, sr = _kokoro().create(said, voice=kokoro_voice, speed=SPEED, lang="en-us")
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
    words = text.split()
    times = _word_times(audio, sr, said.split())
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
