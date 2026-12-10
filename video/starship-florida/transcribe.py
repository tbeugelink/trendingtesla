import sys, soundfile as sf, numpy as np
from faster_whisper import WhisperModel
y, sr = sf.read(sys.argv[1], dtype="float32")
if y.ndim > 1: y = y.mean(1)
assert sr == 16000
m = WhisperModel("small.en", compute_type="int8")
segs, _ = m.transcribe(y, word_timestamps=True)
for s in segs:
    print(f"{s.start:5.2f}-{s.end:5.2f} {s.text}")
    print("    ", " ".join(f"{w.word.strip()}@{w.start:.2f}" for w in s.words))
