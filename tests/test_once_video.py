#!/usr/bin/env python3
"""ops/preview-once and ops/publish-once select one Short and never a second upload."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import once_video  # noqa: E402

SLUG = "tesla-builds-the-netherlands-biggest-grid-battery"


class PickTests(unittest.TestCase):
    def test_preview_file_does_not_upload(self):
        path = f"ops/preview-once/{SLUG}"
        kind, slug, err = once_video.pick([("A", path)], lambda p: p == path)
        self.assertEqual((kind, slug, err), ("preview", SLUG, None))

    def test_publish_file_is_the_one_slug(self):
        path = f"ops/publish-once/{SLUG}"
        kind, slug, err = once_video.pick([("A", path)], lambda p: p == path)
        self.assertEqual((kind, slug, err), ("publish", SLUG, None))

    def test_a_deleted_trigger_does_nothing(self):
        path = f"ops/publish-once/{SLUG}"
        kind, slug, err = once_video.pick([("D", path)], lambda _p: False)
        self.assertEqual((kind, slug, err), (None, None, None))

    def test_two_slugs_are_refused(self):
        entries = [
            ("A", "ops/publish-once/one-slug"),
            ("A", "ops/publish-once/other-slug"),
        ]
        kind, slug, err = once_video.pick(entries, lambda _p: True)
        self.assertIsNone(kind)
        self.assertIn("one trigger file only", err)

    def test_preview_and_publish_together_are_refused(self):
        entries = [
            ("A", f"ops/preview-once/{SLUG}"),
            ("A", f"ops/publish-once/{SLUG}"),
        ]
        kind, _slug, err = once_video.pick(entries, lambda _p: True)
        self.assertIsNone(kind)
        self.assertIn("one trigger file only", err)

    def test_a_readme_is_not_a_slug(self):
        kind, slug, err = once_video.pick([("A", "ops/preview-once/README.md")], lambda _p: True)
        self.assertEqual((kind, slug, err), (None, None, None))

    def test_a_file_that_is_already_gone_is_ignored(self):
        path = f"ops/publish-once/{SLUG}"
        kind, slug, err = once_video.pick([("A", path)], lambda _p: False)
        self.assertEqual((kind, slug, err), (None, None, None))


class OutputTests(unittest.TestCase):
    def _as_unrecorded(self, kind, slug):
        """The copy-or-upload branch. These slugs are already on the ledger."""
        real = once_video.recorded
        once_video.recorded = lambda _slug: False
        try:
            return once_video.outputs(kind, slug)
        finally:
            once_video.recorded = real

    def _already_on_the_ledger(self, slug):
        self.assertTrue(once_video.recorded(slug))
        lines = once_video.outputs("publish", slug)
        self.assertIn("already=1", lines)
        self.assertIn("slugs=", lines)
        self.assertIn(f"drop={slug}", lines)
        self.assertIn("thumb=0", lines)
        self.assertNotIn(f"story={slug}", lines)
        self.assertNotIn("qstory=1", lines)
        self.assertNotIn("preview=1", lines)
        return lines

    def test_the_grid_battery_preview_does_not_ask_for_an_upload(self):
        # The Short is already online. A preview still must not ask for an upload.
        self.assertTrue(once_video.recorded(SLUG))
        lines = once_video.outputs("preview", SLUG)
        self.assertIn("preview=1", lines)
        self.assertIn(f"slugs={SLUG}", lines)
        self.assertIn(f"story={SLUG}", lines)
        self.assertIn("thumb=0", lines)
        self.assertNotIn("qstory=1", lines)
        self.assertNotIn("already=1", lines)

    def test_the_grid_battery_publish_asks_for_the_story_upload(self):
        self.assertTrue(once_video.has_story(SLUG))
        self._already_on_the_ledger(SLUG)
        # A story that is not on the ledger still asks for the story upload.
        fresh = self._as_unrecorded("publish", SLUG)
        self.assertIn("qstory=1", fresh)
        self.assertIn(f"story={SLUG}", fresh)
        self.assertIn(f"slugs={SLUG}", fresh)
        self.assertIn(f"drop={SLUG}", fresh)
        self.assertIn("thumb=0", fresh)
        self.assertNotIn("already=1", fresh)
        self.assertNotIn("preview=1", fresh)

    def test_an_approved_render_is_copied_not_told_as_a_story(self):
        slug = "eu-approves-tesla-assisted-driving-for-all-members"
        self.assertTrue(once_video.approved_render(slug))
        self.assertFalse(once_video.has_story(slug))
        self._already_on_the_ledger(slug)
        fresh = self._as_unrecorded("publish", slug)
        self.assertIn(f"slugs={slug}", fresh)
        self.assertIn(f"drop={slug}", fresh)
        self.assertIn("thumb=0", fresh)
        self.assertNotIn(f"story={slug}", fresh)
        self.assertNotIn("qstory=1", fresh)
        self.assertNotIn("preview=1", fresh)
        self.assertNotIn("already=1", fresh)

    def test_the_double_catch_approved_render_is_copied_not_told_as_a_story(self):
        slug = "spacex-will-try-to-catch-both-starship-stages"
        self.assertTrue(once_video.approved_render(slug))
        self.assertFalse(once_video.has_story(slug))
        self._already_on_the_ledger(slug)
        fresh = self._as_unrecorded("publish", slug)
        self.assertIn(f"slugs={slug}", fresh)
        self.assertIn(f"drop={slug}", fresh)
        self.assertIn("thumb=0", fresh)
        self.assertNotIn(f"story={slug}", fresh)
        self.assertNotIn("qstory=1", fresh)
        self.assertNotIn("preview=1", fresh)
        self.assertNotIn("already=1", fresh)

    def test_the_grok_arkansas_approved_render_is_copied_not_told_as_a_story(self):
        slug = "grok-image-lawsuits-move-to-one-arkansas-judge"
        self.assertTrue(once_video.approved_render(slug))
        self.assertFalse(once_video.has_story(slug))
        self.assertFalse(once_video.recorded(slug))
        fresh = self._as_unrecorded("publish", slug)
        self.assertIn(f"slugs={slug}", fresh)
        self.assertIn(f"drop={slug}", fresh)
        self.assertIn("thumb=0", fresh)
        self.assertNotIn(f"story={slug}", fresh)
        self.assertNotIn("qstory=1", fresh)
        self.assertNotIn("preview=1", fresh)
        self.assertNotIn("already=1", fresh)


class PinnedStillTests(unittest.TestCase):
    def test_stock_false_does_not_fetch_a_clip(self):
        sys.path.insert(0, str(ROOT / "video"))
        import clips
        def boom(*_a, **_k):
            raise AssertionError("stock clip was requested")
        old = clips.choose
        clips.choose = boom
        try:
            shots = [{"beat": 0, "dur": 1.2, "img": "megapack-row-sunset.jpg"}]
            beats = [{"stock": False, "text": "372 Megapacks are going up in one Dutch port."}]
            clips.bind_shots(shots, beats, {"models": [], "category": "energy"}, 1080, 1920, 30)
        finally:
            clips.choose = old
        self.assertIsNone(shots[0]["footage"])


class WorkflowTests(unittest.TestCase):
    def test_push_paths_and_the_pause_file(self):
        text = (ROOT / ".github/workflows/shorts.yml").read_text(encoding="utf-8")
        self.assertIn("ops/preview-once/**", text)
        self.assertIn("ops/publish-once/**", text)
        self.assertIn("ops/videos-paused", text)
        self.assertIn("tools/once_video.py", text)
        self.assertIn("once_video.approved_render", text)
        self.assertIn("steps.find.outputs.once == ''", text)
        pause = (ROOT / "ops/videos-paused").read_text(encoding="utf-8")
        self.assertIn("preview-once", pause)
        self.assertIn("publish-once", pause)
        self.assertTrue((ROOT / "ops/videos-paused").is_file())


if __name__ == "__main__":
    unittest.main()
