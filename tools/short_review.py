#!/usr/bin/env python3
"""Stills and a transcript of a rendered Short, for a look before upload. No upload."""
import subprocess
import sys
from pathlib import Path


def duration(path):
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True)
    return float(probe.stdout.strip() or 0)


def frames(path, dest, dur):
    dest.mkdir(parents=True, exist_ok=True)
    marks = [0.0]
    step = max(dur / 6, 0.5)
    t = step
    while t < dur - 0.25:
        marks.append(t)
        t += step
    if dur > 0.4:
        marks.append(max(0.0, dur - 0.15))
    written = []
    for i, mark in enumerate(marks):
        jpg = dest / f"review-{i:02d}.jpg"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{mark:.3f}", "-i", str(path),
             "-frames:v", "1", "-q:v", "3", str(jpg)],
            check=True)
        written.append(jpg)
        print(f"frame {jpg.name} at {mark:.2f}s")
    return written


def transcript(path, dest):
    wav = dest / "review-audio.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", str(wav)],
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
    segments, _info = model.transcribe(np.ascontiguousarray(audio), language="en", word_timestamps=True)
    lines = []
    for seg in segments:
        lines.append(seg.text.strip())
    wav.unlink(missing_ok=True)
    text = "\n".join(line for line in lines if line)
    out = dest / "review-transcript.txt"
    out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return out


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: python3 tools/short_review.py video/out/<slug>-en-short.mp4")
    path = Path(sys.argv[1])
    if not path.is_file():
        raise SystemExit(f"missing video: {path}")
    dest = path.parent
    dur = duration(path)
    print(f"duration {dur:.2f}s")
    frames(path, dest, dur)
    transcript(path, dest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
