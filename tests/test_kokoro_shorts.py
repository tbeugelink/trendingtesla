#!/usr/bin/env python3
"""Kokoro is the Short voice. Long videos stay on ElevenLabs. The pause file stays.

A Short is spoken in one Kokoro pass. The ElevenLabs fallback still stitches beats.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "video"))
import free_tts  # noqa: E402
import short  # noqa: E402
import story  # noqa: E402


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

    def test_dacia_is_spoken_dahcha(self):
        self.assertEqual(free_tts._say("Dacia"), "Dahcha")
        self.assertEqual(free_tts._say("Dacia."), "Dahcha.")
        script = "ahead of the Dacia Sandero for the year."
        said = " ".join(free_tts._say(w) for w in script.split())
        self.assertEqual(said, "ahead of the Dahcha Sandero for the year.")
        self.assertIn("Dacia", script)
        self.assertNotIn("Dahcha", script)
        words = script.split()
        spoken = [free_tts._say(w) for w in words]
        self.assertEqual(len(spoken), len(words))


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
        self.assertEqual(free_tts.SPEED, 1.0)


class WorkflowTests(unittest.TestCase):
    def test_shorts_workflow_selects_kokoro_and_keeps_the_pause(self):
        text = (ROOT / ".github/workflows/shorts.yml").read_text(encoding="utf-8")
        self.assertIn("ops/videos-paused", text)
        self.assertIn("paused_override", text)
        self.assertIn("TTS_ENGINE: kokoro", text)
        self.assertIn('FREE_TTS_SPEED: "1.0"', text)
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
            self.assertIn("one pass", text, rel)
            self.assertNotIn("The voice is Tony Smyles", text, rel)
            self.assertNotIn("The Short voice is Tony Smyles", text, rel)


class OnePassTests(unittest.TestCase):
    def test_a_normal_short_is_not_split(self):
        text = (
            "Musk can give his own shares now. Here's why: Goldman waived one lock-up rule. "
            "That means each claimed child gets one share. Starting Friday, the shares come out early."
        )
        parts = free_tts.split_for_one_pass(text, len, free_tts.PHONEME_LIMIT)
        self.assertEqual(parts, [text])

    def test_only_an_over_limit_script_is_split(self):
        text = "Alpha sentence here. Beta sentence here. Gamma sentence here."
        parts = free_tts.split_for_one_pass(text, len, 30)
        self.assertEqual(parts, [
            "Alpha sentence here.",
            "Beta sentence here.",
            "Gamma sentence here.",
        ])
        self.assertEqual(" ".join(parts), text)
        for part in parts:
            self.assertLessEqual(len(part), 30)

    def test_create_does_not_ask_for_stitched_pauses(self):
        seen = {}

        class Kokoro:
            def create(self, text, voice, speed=1.0, lang="en-us", is_phonemes=False, trim=True,
                       sentence_pause=0.25, clause_pause=0.1, continuous=False):
                seen.update(sentence_pause=sentence_pause, clause_pause=clause_pause,
                            continuous=continuous, text=text)
                return "audio", 24000

        audio, sr = free_tts._create_audio(Kokoro(), "Hi there.", "am_fenrir", 1.1, "en-us")
        self.assertEqual(audio, "audio")
        self.assertEqual(sr, 24000)
        self.assertEqual(seen["sentence_pause"], 0.0)
        self.assertEqual(seen["clause_pause"], 0.0)
        self.assertFalse(seen["continuous"])
        self.assertEqual(seen["text"], "Hi there.")

    def test_continuous_bounds_tile_the_timeline(self):
        slices = [
            [("Musk", 0.05, 0.30), ("now.", 0.40, 0.70)],
            [("Here's", 0.85, 1.05), ("why:", 1.05, 1.30)],
            [("Early.", 1.45, 1.80)],
        ]
        bounds = story.continuous_bounds(slices, audio_dur=2.0, lead=0.10, end_hold=0.5)
        self.assertEqual(bounds[0][0], 0.0)
        self.assertAlmostEqual(bounds[0][0] + bounds[0][1], bounds[1][0])
        self.assertAlmostEqual(bounds[1][0] + bounds[1][1], bounds[2][0])
        self.assertAlmostEqual(bounds[2][0] + bounds[2][1], 0.10 + 2.0 + 0.5)
        self.assertAlmostEqual(bounds[1][0], 0.10 + 0.85)
        self.assertAlmostEqual(bounds[2][0], 0.10 + 1.45)

    def test_story_speaks_a_short_in_one_call(self):
        beats = [
            {"text": "Musk can give his own shares now.", "part": "hook", "move": "punch", "_img": Path("a.jpg")},
            {"text": "Here's why: Goldman waived one rule.", "part": "tension", "move": "push", "_img": Path("b.jpg")},
            {"text": "That means the shares come out early.", "part": "payoff", "move": "zoom", "_img": Path("c.jpg")},
        ]
        calls = []

        def fake(text, out, speed=None, voice=None, preset=None):
            calls.append((text, preset))
            chars, starts, ends = [], [], []
            t = 0.04
            for i, word in enumerate(text.split()):
                for _c in word:
                    chars.append("x")
                    starts.append(t)
                    ends.append(t + 0.02)
                    t += 0.02
                if i < len(text.split()) - 1:
                    chars.append(" ")
                    starts.append(t)
                    ends.append(t)
                t += 0.06
            return chars, starts, ends

        old_tts, old_dur = story.S.tts_elevenlabs, story.S.duration
        story.S.tts_elevenlabs = fake
        story.S.duration = lambda _path: 4.0
        try:
            with tempfile.TemporaryDirectory() as tmp:
                caps, pops = [], []
                _body, path = story.voice_continuous(beats, "en", Path(tmp), caps, pops)
        finally:
            story.S.tts_elevenlabs = old_tts
            story.S.duration = old_dur
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "short")
        spoken = calls[0][0]
        self.assertIn("Musk can give his own shares now.", spoken)
        self.assertIn("Here's why: Goldman waived one rule.", spoken)
        self.assertTrue(spoken.index("Musk") < spoken.index("Here's why") < spoken.index("That means"))
        self.assertEqual(beats[0]["_t0"], 0.0)
        self.assertAlmostEqual(beats[0]["_t0"] + beats[0]["_dur"], beats[1]["_t0"])
        self.assertAlmostEqual(beats[1]["_t0"] + beats[1]["_dur"], beats[2]["_t0"])
        self.assertAlmostEqual(beats[1]["_t0"], beats[1]["_words"][0][1])
        self.assertAlmostEqual(beats[2]["_t0"], beats[2]["_words"][0][1])
        self.assertEqual(path.name, "voice.mp3")
        # The stitched hook gap (0.35s) is not added on top of the word timings.
        gap = beats[1]["_words"][0][1] - beats[0]["_words"][-1][1]
        self.assertLess(gap, story.GAP["hook"])

    def test_elevenlabs_fallback_still_inserts_the_gaps(self):
        beats = [
            {"text": "Hook line here now.", "part": "hook", "move": "punch", "_img": Path("a.jpg")},
            {"text": "Next line of the story.", "part": "tension", "move": "push", "_img": Path("b.jpg")},
        ]

        def fake(text, out, speed=None, voice=None, preset=None):
            return list("Hi"), [0.0, 0.5], [0.5, 1.0]

        old_tts, old_dur = story.S.tts_elevenlabs, story.S.duration
        story.S.tts_elevenlabs = fake
        story.S.duration = lambda _path: 1.0
        try:
            with tempfile.TemporaryDirectory() as tmp:
                body = story.voice_separate(beats, "en", Path(tmp), [], [], False)
        finally:
            story.S.tts_elevenlabs = old_tts
            story.S.duration = old_dur
        self.assertAlmostEqual(beats[0]["_dur"], 1.0 + story.GAP["hook"] + 0.25)
        self.assertAlmostEqual(beats[1]["_t0"], beats[0]["_t0"] + beats[0]["_dur"])
        self.assertGreater(body, 2.0)


if __name__ == "__main__":
    unittest.main()
