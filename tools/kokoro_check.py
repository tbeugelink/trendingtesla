#!/usr/bin/env python3
"""Speak one sentence with Kokoro and transcribe it. No upload.

Proves the free Short voice on this machine: am_fenrir at speed 1.1, with
Vlissingen spoken as Flissingen. The on-screen spelling is not used here.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "video"))
os.environ.setdefault("TTS_ENGINE", "kokoro")
os.environ.setdefault("FREE_TTS_SPEED", "1.1")
os.environ.setdefault("FREE_TTS_VOICE", "am_fenrir")

import free_tts  # noqa: E402

TEXT = "The site is called Mufasa, in the port of Vlissingen."


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "video/out/kokoro-check.mp3")
    out.parent.mkdir(parents=True, exist_ok=True)
    said = " ".join(free_tts._say(w) for w in TEXT.split())
    print(f"script: {TEXT}")
    print(f"said: {said}")
    if "Vlissingen" in said or "Flissingen" not in said:
        raise SystemExit("pronunciation map did not speak Flissingen")
    free_tts.tts_free(TEXT, out)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
        capture_output=True, text=True, check=True)
    dur = float(probe.stdout.strip() or 0)
    print(f"mp3: {out} ({dur:.2f}s)")
    if dur < 0.8:
        raise SystemExit(f"Kokoro mp3 is too short ({dur:.2f}s)")
    wav = out.with_suffix(".wav")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(out), "-ac", "1", "-ar", "16000", str(wav)],
        check=True)
    import numpy as np
    import soundfile as sf
    from faster_whisper import WhisperModel
    audio, sr = sf.read(wav, dtype="float32")
    if getattr(audio, "ndim", 1) > 1:
        audio = np.mean(audio, axis=1)
    if sr != 16000:
        import librosa
        audio = librosa.resample(audio, orig_sr=sr, target_sr=16000)
    model = WhisperModel("base.en", compute_type="int8")
    # A numpy array skips PyAV's file opener, which newer faster-whisper calls with an argument older av rejects.
    segments, _info = model.transcribe(np.ascontiguousarray(audio), language="en")
    heard = " ".join(s.text.strip() for s in segments).strip()
    wav.unlink(missing_ok=True)
    print(f"transcript: {heard}")
    transcript = out.with_name("kokoro-check-transcript.txt")
    transcript.write_text(f"script: {TEXT}\nsaid: {said}\ntranscript: {heard}\n", encoding="utf-8")
    if not heard:
        raise SystemExit("Whisper returned an empty transcript")
    return 0


if __name__ == "__main__":
    sys.exit(main())
