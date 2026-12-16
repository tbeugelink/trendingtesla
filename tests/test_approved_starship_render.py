#!/usr/bin/env python3
"""The approved Starship Florida Short is copied. It is not rendered again."""
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "video"))
import short  # noqa: E402

SLUG = "spacex-ships-the-first-starship-booster-to-florida"
SRC = ROOT / "video/starship-florida/render-out/starship-booster-days-from-florida-short.mp4"


class ApprovedRenderTests(unittest.TestCase):
    def tearDown(self):
        out = ROOT / "video/out"
        for name in (
            f"{SLUG}-en-short.mp4",
            f"{SLUG}-en-short.txt",
            f"{SLUG}-en-short-report.txt",
            f"{SLUG}-en-short.story",
        ):
            (out / name).unlink(missing_ok=True)

    def test_other_slugs_still_render(self):
        self.assertFalse(short.use_approved_render("tesla-builds-the-netherlands-biggest-grid-battery", "en"))

    def test_the_approved_file_is_copied_unchanged(self):
        self.assertTrue(SRC.is_file())
        self.assertTrue(short.use_approved_render(SLUG, "en"))
        dest = ROOT / "video/out" / f"{SLUG}-en-short.mp4"
        self.assertEqual(hashlib.sha256(dest.read_bytes()).digest(), hashlib.sha256(SRC.read_bytes()).digest())
        text = dest.with_suffix(".txt").read_text(encoding="utf-8")
        self.assertIn("TITLE:\nStarship's Booster Is Days Away From Florida #Shorts\n", text)
        self.assertIn("official SpaceX photos", text)
        self.assertIn("Kokoro", text)
        self.assertFalse((ROOT / "video/out" / f"{SLUG}-en-short.story").exists())
        report = (ROOT / "video/out" / f"{SLUG}-en-short-report.txt").read_text(encoding="utf-8")
        self.assertIn("No re-render", report)




class ApprovedCybercabRenderTests(unittest.TestCase):
    SLUG = "cybercab-rides-start-in-miami-today"

    def tearDown(self):
        out = ROOT / "video/out"
        for name in (f"{self.SLUG}-en-short.mp4", f"{self.SLUG}-en-short.txt", f"{self.SLUG}-en-short-report.txt"):
            (out / name).unlink(missing_ok=True)

    def test_the_approved_cybercab_file_is_copied_unchanged(self):
        src = ROOT / "video/cybercab-miami/render-out/cybercab-rides-start-in-miami-today-short.mp4"
        self.assertTrue(src.is_file())
        self.assertTrue(short.use_approved_render(self.SLUG, "en"))
        dest = ROOT / "video/out" / f"{self.SLUG}-en-short.mp4"
        self.assertEqual(hashlib.sha256(dest.read_bytes()).digest(), hashlib.sha256(src.read_bytes()).digest())
        text = dest.with_suffix(".txt").read_text(encoding="utf-8")
        self.assertIn("TITLE:\nCybercab Rides Start in Miami Today #Shorts\n", text)
        self.assertIn("@robotaxi", text)
        self.assertNotIn("SpaceX", text)


class ApprovedEuAssistedDrivingRenderTests(unittest.TestCase):
    SLUG = "eu-approves-tesla-assisted-driving-for-all-members"
    SHA = "0e98bf20210f3e537f794a217c9f4340fb56aa75b7671549b61bcdc88c068003"

    def tearDown(self):
        out = ROOT / "video/out"
        for name in (
            f"{self.SLUG}-en-short.mp4",
            f"{self.SLUG}-en-short.txt",
            f"{self.SLUG}-en-short-report.txt",
            f"{self.SLUG}-en-short.story",
        ):
            (out / name).unlink(missing_ok=True)

    def test_the_approved_eu_file_is_copied_unchanged(self):
        src = ROOT / "video/eu-assisted-driving/render-out/eu-approves-tesla-assisted-driving-for-all-members-short.mp4"
        self.assertTrue(src.is_file())
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), self.SHA)
        self.assertFalse(short.use_approved_render(self.SLUG, "nl"))
        self.assertTrue(short.use_approved_render(self.SLUG, "en"))
        dest = ROOT / "video/out" / f"{self.SLUG}-en-short.mp4"
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), self.SHA)
        text = dest.with_suffix(".txt").read_text(encoding="utf-8")
        self.assertIn("TITLE:\nThe EU Approved Tesla Assisted Driving #Shorts\n", text)
        self.assertIn("European Commission in Brussels", text)
        self.assertIn("Not photographs of the 15 December vote", text)
        self.assertIn("Kokoro", text)
        self.assertNotIn("SpaceX", text)
        self.assertNotIn("robotaxi", text.lower())
        self.assertFalse((ROOT / "video/out" / f"{self.SLUG}-en-short.story").exists())
        report = (ROOT / "video/out" / f"{self.SLUG}-en-short-report.txt").read_text(encoding="utf-8")
        self.assertIn("No re-render", report)

    def test_story_py_copies_the_approved_file(self):
        sys.path.insert(0, str(ROOT / "video"))
        import story
        out = ROOT / "video/out"
        out.mkdir(exist_ok=True)
        marker = out / f"{self.SLUG}-en-short.story"
        marker.write_text("story\n", encoding="utf-8")
        old = sys.argv
        sys.argv = ["story.py", self.SLUG, "en"]
        try:
            story.main()
        finally:
            sys.argv = old
        dest = out / f"{self.SLUG}-en-short.mp4"
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), self.SHA)
        self.assertFalse(marker.exists())
        text = dest.with_suffix(".txt").read_text(encoding="utf-8")
        self.assertIn("TITLE:\nThe EU Approved Tesla Assisted Driving #Shorts\n", text)
        self.assertNotIn("SpaceX", text)
        self.assertNotIn("robotaxi", text.lower())


class ApprovedStarshipDoubleCatchRenderTests(unittest.TestCase):
    SLUG = "spacex-will-try-to-catch-both-starship-stages"
    SHA = "89e306414f53919f4d160de1aa8d7bc3b7e2f54a62c083157011d6aaef21cbad"

    def tearDown(self):
        out = ROOT / "video/out"
        for name in (
            f"{self.SLUG}-en-short.mp4",
            f"{self.SLUG}-en-short.txt",
            f"{self.SLUG}-en-short-report.txt",
            f"{self.SLUG}-en-short.story",
        ):
            (out / name).unlink(missing_ok=True)

    def test_the_approved_double_catch_file_is_copied_unchanged(self):
        src = ROOT / "video/starship-double-catch/render-out/spacex-will-try-to-catch-both-starship-stages-short.mp4"
        self.assertTrue(src.is_file())
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), self.SHA)
        self.assertFalse(short.use_approved_render(self.SLUG, "nl"))
        self.assertTrue(short.use_approved_render(self.SLUG, "en"))
        dest = ROOT / "video/out" / f"{self.SLUG}-en-short.mp4"
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), self.SHA)
        text = dest.with_suffix(".txt").read_text(encoding="utf-8")
        self.assertIn("TITLE:\nSpaceX Will Try a Double Catch #Shorts\n", text)
        self.assertIn("not Flight 16", text)
        self.assertIn("Wikimedia Commons", text)
        self.assertIn("Kokoro", text)
        self.assertIn("SpaceX", text)
        self.assertIn("Starship", text)
        self.assertNotIn("5 and 7 Dec 2026", text)
        self.assertNotIn("robotaxi", text.lower())
        self.assertFalse((ROOT / "video/out" / f"{self.SLUG}-en-short.story").exists())
        report = (ROOT / "video/out" / f"{self.SLUG}-en-short-report.txt").read_text(encoding="utf-8")
        self.assertIn("No re-render", report)

    def test_story_py_copies_the_approved_file(self):
        sys.path.insert(0, str(ROOT / "video"))
        import story
        out = ROOT / "video/out"
        out.mkdir(exist_ok=True)
        marker = out / f"{self.SLUG}-en-short.story"
        marker.write_text("story\n", encoding="utf-8")
        old = sys.argv
        sys.argv = ["story.py", self.SLUG, "en"]
        try:
            story.main()
        finally:
            sys.argv = old
        dest = out / f"{self.SLUG}-en-short.mp4"
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), self.SHA)
        self.assertFalse(marker.exists())
        text = dest.with_suffix(".txt").read_text(encoding="utf-8")
        self.assertIn("TITLE:\nSpaceX Will Try a Double Catch #Shorts\n", text)
        self.assertIn("not Flight 16", text)
        self.assertNotIn("5 and 7 Dec 2026", text)
        self.assertNotIn("robotaxi", text.lower())


class ApprovedGrokArkansasRenderTests(unittest.TestCase):
    SLUG = "grok-image-lawsuits-move-to-one-arkansas-judge"
    SHA = "88be9f017a4ae477f5b0cf40451121f39c9f3005547bebbc475f5164ec63ca11"

    def tearDown(self):
        out = ROOT / "video/out"
        for name in (
            f"{self.SLUG}-en-short.mp4",
            f"{self.SLUG}-en-short.txt",
            f"{self.SLUG}-en-short-report.txt",
            f"{self.SLUG}-en-short.story",
        ):
            (out / name).unlink(missing_ok=True)

    def test_the_approved_grok_file_is_copied_unchanged(self):
        src = ROOT / "video/grok-arkansas/render-out/grok-image-lawsuits-move-to-one-arkansas-judge-short.mp4"
        self.assertTrue(src.is_file())
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), self.SHA)
        self.assertFalse(short.use_approved_render(self.SLUG, "nl"))
        self.assertTrue(short.use_approved_render(self.SLUG, "en"))
        dest = ROOT / "video/out" / f"{self.SLUG}-en-short.mp4"
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), self.SHA)
        text = dest.with_suffix(".txt").read_text(encoding="utf-8")
        self.assertIn("TITLE:\nA Panel Sent Grok Cases to One Judge #Shorts\n", text)
        self.assertIn("Fort Smith, Arkansas", text)
        self.assertIn("not a photograph of this proceeding", text)
        self.assertIn("Chat pictures are illustrations", text)
        self.assertIn("Kokoro", text)
        self.assertIn("xAI", text)
        self.assertIn("Grok", text)
        self.assertNotIn("5 and 7 Dec 2026", text)
        self.assertNotIn("robotaxi", text.lower())
        self.assertFalse((ROOT / "video/out" / f"{self.SLUG}-en-short.story").exists())
        report = (ROOT / "video/out" / f"{self.SLUG}-en-short-report.txt").read_text(encoding="utf-8")
        self.assertIn("No re-render", report)

    def test_story_py_copies_the_approved_file(self):
        sys.path.insert(0, str(ROOT / "video"))
        import story
        out = ROOT / "video/out"
        out.mkdir(exist_ok=True)
        marker = out / f"{self.SLUG}-en-short.story"
        marker.write_text("story\n", encoding="utf-8")
        old = sys.argv
        sys.argv = ["story.py", self.SLUG, "en"]
        try:
            story.main()
        finally:
            sys.argv = old
        dest = out / f"{self.SLUG}-en-short.mp4"
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), self.SHA)
        self.assertFalse(marker.exists())
        text = dest.with_suffix(".txt").read_text(encoding="utf-8")
        self.assertIn("TITLE:\nA Panel Sent Grok Cases to One Judge #Shorts\n", text)
        self.assertIn("Fort Smith, Arkansas", text)
        self.assertNotIn("5 and 7 Dec 2026", text)
        self.assertNotIn("robotaxi", text.lower())


class ManifestLockTests(unittest.TestCase):
    """A publish manifest locks the reviewed bytes. short.py and story.py copy them."""

    SLUG = "tesla-builds-the-netherlands-biggest-grid-battery"
    SHA = "88be9f017a4ae477f5b0cf40451121f39c9f3005547bebbc475f5164ec63ca11"
    FILE = "video/grok-arkansas/render-out/grok-image-lawsuits-move-to-one-arkansas-judge-short.mp4"

    def setUp(self):
        self.trigger = ROOT / "ops/publish-once" / self.SLUG
        self.durable = ROOT / "ops/approved-renders" / f"{self.SLUG}.json"
        self.trigger.unlink(missing_ok=True)
        self.durable.unlink(missing_ok=True)

    def tearDown(self):
        self.trigger.unlink(missing_ok=True)
        self.durable.unlink(missing_ok=True)
        out = ROOT / "video/out"
        for name in (
            f"{self.SLUG}-en-short.mp4",
            f"{self.SLUG}-en-short.txt",
            f"{self.SLUG}-en-short-report.txt",
            f"{self.SLUG}-en-short.story",
        ):
            (out / name).unlink(missing_ok=True)

    def _manifest(self, sha=None):
        sha = sha or self.SHA
        return "\n".join([
            f"sha256: {sha}",
            "seconds: 23.61",
            "title: 372 Megapacks in One Dutch Port",
            f"file: {self.FILE}",
            "credit: Photos: a reviewed still, not a new render.",
            "tags: Tesla, TrendingTesla",
            "",
        ])

    def test_the_manifest_file_is_copied_unchanged(self):
        self.trigger.parent.mkdir(parents=True, exist_ok=True)
        self.trigger.write_text(self._manifest(), encoding="utf-8")
        self.assertFalse(short.use_approved_render(self.SLUG, "nl"))
        self.assertTrue(short.use_approved_render(self.SLUG, "en"))
        dest = ROOT / "video/out" / f"{self.SLUG}-en-short.mp4"
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), self.SHA)
        text = dest.with_suffix(".txt").read_text(encoding="utf-8")
        self.assertIn("TITLE:\n372 Megapacks in One Dutch Port #Shorts\n", text)
        self.assertIn("Kokoro", text)
        self.assertIn("a reviewed still", text)
        self.assertNotIn("5 and 7 Dec 2026", text)
        self.assertFalse((ROOT / "video/out" / f"{self.SLUG}-en-short.story").exists())
        report = (ROOT / "video/out" / f"{self.SLUG}-en-short-report.txt").read_text(encoding="utf-8")
        self.assertIn("No re-render", report)

    def test_story_py_copies_the_manifest_file(self):
        sys.path.insert(0, str(ROOT / "video"))
        import story
        self.trigger.parent.mkdir(parents=True, exist_ok=True)
        self.trigger.write_text(self._manifest(), encoding="utf-8")
        out = ROOT / "video/out"
        out.mkdir(exist_ok=True)
        marker = out / f"{self.SLUG}-en-short.story"
        marker.write_text("story\n", encoding="utf-8")
        old = sys.argv
        sys.argv = ["story.py", self.SLUG, "en"]
        try:
            story.main()
        finally:
            sys.argv = old
        dest = out / f"{self.SLUG}-en-short.mp4"
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), self.SHA)
        self.assertFalse(marker.exists())
        self.assertIn("Kokoro", dest.with_suffix(".txt").read_text(encoding="utf-8"))

    def test_a_durable_lock_survives_without_the_trigger(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import once_video
        spec = once_video.dump_lock(once_video.parse_manifest(self._manifest()))
        self.durable.parent.mkdir(parents=True, exist_ok=True)
        self.durable.write_text(json.dumps(spec), encoding="utf-8")
        self.assertFalse(self.trigger.exists())
        self.assertTrue(short.use_approved_render(self.SLUG, "en"))
        dest = ROOT / "video/out" / f"{self.SLUG}-en-short.mp4"
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), self.SHA)

    def test_a_hash_mismatch_does_not_render(self):
        self.trigger.parent.mkdir(parents=True, exist_ok=True)
        self.trigger.write_text(self._manifest("0" * 64), encoding="utf-8")
        dest = ROOT / "video/out" / f"{self.SLUG}-en-short.mp4"
        dest.unlink(missing_ok=True)
        with self.assertRaises(SystemExit) as caught:
            short.use_approved_render(self.SLUG, "en")
        self.assertIn("do not match", str(caught.exception))
        self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
