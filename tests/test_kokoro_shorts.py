#!/usr/bin/env python3
"""Kokoro is the Short voice. Long videos stay on ElevenLabs. The pause file stays."""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "video"))
import free_tts  # noqa: E402
import short  # noqa: E402


class PronunciationTests(unittest.TestCase):
    def test_vlissingen_is_spoken_flissingen(self):
        self.assertEqual(free_tts._say("Vlissingen"), "Flissingen")
        self.assertEqual(free_tts._say("Vlissingen."), "Flissingen.")
        said = " ".join(free_tts._say(w) for w in "The port of Vlissingen.".split())
        self.assertEqual(said, "The port of Flissingen.")
        self.assertIn("Vlissingen", "The port of Vlissingen.")

    def test_other_dutch_names(self):
        self.assertEqual(free_tts._say("Borssele"), "Borsayla")
        self.assertEqual(free_tts._say("TenneT"), "Tennet")
        self.assertEqual(free_tts._say("Megapack"), "Megapack")

    def test_token_count_stays_the_same(self):
        words = "Mufasa, in the port of Vlissingen.".split()
        said = [free_tts._say(w) for w in words]
        self.assertEqual(len(said), len(words))


class GateTests(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.copy()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_default_short_uses_kokoro(self):
        os.environ.pop("TTS_ENGINE", None)
        self.assertTrue(free_tts.selected("short"))
        self.assertTrue(short.free_tts_selected("short"))

    def test_long_video_never_uses_kokoro(self):
        os.environ["TTS_ENGINE"] = "kokoro"
        os.environ.pop("ELEVENLABS_API_KEY", None)
        self.assertFalse(free_tts.selected(None))
        self.assertFalse(free_tts.selected("full"))
        self.assertFalse(short.free_tts_selected(None))

    def test_elevenlabs_override_is_shorts_only(self):
        os.environ["TTS_ENGINE"] = "elevenlabs"
        self.assertFalse(free_tts.selected("short"))
        self.assertFalse(free_tts.selected(None))

    def test_router_sends_only_shorts_to_kokoro(self):
        os.environ["TTS_ENGINE"] = "kokoro"
        os.environ["ELEVENLABS_API_KEY"] = "present"
        calls = []

        def fake(text, out, speed=None, voice=None, preset=None):
            calls.append((text, preset))
            return list("Hi"), [0.0, 0.1], [0.1, 0.2]

        def boom(*_a, **_k):
            raise AssertionError("ElevenLabs was called for a Short")

        old_free, old_req = free_tts.tts_free, short.tts_request
        free_tts.tts_free = fake
        short.tts_request = boom
        try:
            chars, _starts, _ends = short.tts_elevenlabs("Hi", Path("/tmp/short.mp3"), preset="short")
            self.assertEqual(calls, [("Hi", "short")])
            self.assertEqual(chars, ["H", "i"])
            with self.assertRaises(AssertionError):
                short.tts_elevenlabs("Hi", Path("/tmp/long.mp3"))
            self.assertEqual(len(calls), 1)
        finally:
            free_tts.tts_free = old_free
            short.tts_request = old_req

    def test_approved_speed_and_voice(self):
        self.assertEqual(free_tts.VOICE, "am_fenrir")
        self.assertEqual(free_tts.SPEED, 1.1)


class WorkflowTests(unittest.TestCase):
    def test_shorts_workflow_selects_kokoro_and_keeps_the_pause(self):
        text = (ROOT / ".github/workflows/shorts.yml").read_text(encoding="utf-8")
        self.assertIn("ops/videos-paused", text)
        self.assertIn("paused_override", text)
        self.assertIn("TTS_ENGINE: kokoro", text)
        self.assertIn('FREE_TTS_SPEED: "1.1"', text)
        self.assertIn("am_fenrir", text)
        self.assertIn("actions/cache@v4", text)
        self.assertIn("kokoro-v1.0", text)
        self.assertIn("voice_check", text)
        long = text.split("Make and upload long videos", 1)[1].split("Upload requested queue", 1)[0]
        self.assertNotIn("TTS_ENGINE", long)
        self.assertIn("9hb1f7xQcMLB90qbYSY3", long)
        pause = (ROOT / "ops/videos-paused").read_text(encoding="utf-8")
        self.assertIn("paused", pause.lower())
        self.assertIn("paused_override", pause)

    def test_docs_no_longer_call_tony_the_short_voice(self):
        for rel in ("README.md", "docs/production.md", "ops/tasks/article.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("am_fenrir", text, rel)
            self.assertIn("Kokoro", text, rel)
            self.assertNotIn("The voice is Tony Smyles", text, rel)
            self.assertNotIn("The Short voice is Tony Smyles", text, rel)


if __name__ == "__main__":
    unittest.main()
