import json, sys, os
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
os.environ.setdefault("FREE_TTS_MODEL", "/workspace/tt-short-test/models/kokoro-v1.0.onnx")
os.environ.setdefault("FREE_TTS_VOICES", "/workspace/tt-short-test/models/voices-v1.0.bin")
os.environ["TTS_ENGINE"] = "kokoro"; os.environ["FREE_TTS_SPEED"] = "1.1"; os.environ["FREE_TTS_VOICE"] = "am_fenrir"
import free_tts
script = json.load(open("script.json"))
spoken = " ".join(b["say"] for b in script["beats"])
chars, st, en = free_tts.tts_free(spoken, "render-out/voice.mp3", preset="short")
# word times
words, cur, t0 = [], "", None
for c, a, b in zip(chars, st, en):
    if c == " ":
        if cur: words.append((cur, t0, last)); cur = ""
        continue
    if not cur: t0 = a
    cur += c; last = b
if cur: words.append((cur, t0, last))
json.dump({"spoken": spoken, "words": words, "voice": free_tts.VOICE, "speed": free_tts.SPEED}, open("render-out/words.json", "w"), indent=1)
print(free_tts.VOICE, free_tts.SPEED, len(words), words[-1])
