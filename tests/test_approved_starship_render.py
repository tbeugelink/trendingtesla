#!/usr/bin/env python3
"""The approved Starship Florida Short is copied. It is not rendered again."""
import hashlib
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


if __name__ == "__main__":
    unittest.main()
