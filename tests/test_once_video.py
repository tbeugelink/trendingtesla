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

    def test_a_publish_without_a_reviewed_lock_is_refused(self):
        self.assertTrue(once_video.has_story(SLUG))
        self._already_on_the_ledger(SLUG)
        with self.assertRaises(SystemExit) as caught:
            self._as_unrecorded("publish", SLUG)
        self.assertIn("no locked reviewed render", str(caught.exception))

    def test_an_approved_render_is_copied_not_told_as_a_story(self):
        slug = "eu-approves-tesla-assisted-driving-for-all-members"
        self.assertTrue(once_video.approved_render(slug))
        self.assertFalse(once_video.has_story(slug))
        self._already_on_the_ledger(slug)
        fresh = self._as_unrecorded("publish", slug)
        self.assertIn(f"slugs={slug}", fresh)
        self.assertIn(f"drop={slug}", fresh)
        self.assertIn("thumb=0", fresh)
        self.assertIn("x=1", fresh)
        self.assertNotIn(f"story={slug}", fresh)
        self.assertNotIn("qstory=1", fresh)
        self.assertNotIn("preview=1", fresh)
        self.assertNotIn("already=1", fresh)
        self.assertNotIn("full=1", fresh)

    def test_the_double_catch_approved_render_is_copied_not_told_as_a_story(self):
        slug = "spacex-will-try-to-catch-both-starship-stages"
        self.assertTrue(once_video.approved_render(slug))
        self.assertFalse(once_video.has_story(slug))
        self._already_on_the_ledger(slug)
        fresh = self._as_unrecorded("publish", slug)
        self.assertIn(f"slugs={slug}", fresh)
        self.assertIn(f"drop={slug}", fresh)
        self.assertIn("thumb=0", fresh)
        self.assertIn("x=1", fresh)
        self.assertNotIn(f"story={slug}", fresh)
        self.assertNotIn("qstory=1", fresh)
        self.assertNotIn("preview=1", fresh)
        self.assertNotIn("already=1", fresh)
        self.assertNotIn("full=1", fresh)

    def test_the_grok_arkansas_approved_render_is_copied_not_told_as_a_story(self):
        slug = "grok-image-lawsuits-move-to-one-arkansas-judge"
        self.assertTrue(once_video.approved_render(slug))
        self.assertFalse(once_video.has_story(slug))
        self._already_on_the_ledger(slug)
        fresh = self._as_unrecorded("publish", slug)
        self.assertIn(f"slugs={slug}", fresh)
        self.assertIn(f"drop={slug}", fresh)
        self.assertIn("thumb=0", fresh)
        self.assertIn("x=1", fresh)
        self.assertNotIn(f"story={slug}", fresh)
        self.assertNotIn("qstory=1", fresh)
        self.assertNotIn("preview=1", fresh)
        self.assertNotIn("already=1", fresh)
        self.assertNotIn("full=1", fresh)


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
        self.assertIn("once_video.reviewed", text)
        self.assertIn("steps.find.outputs.once == ''", text)
        self.assertIn("tools/once_video.py --claim", text)
        self.assertIn("tools/once_video.py --allow-upload", text)
        self.assertIn("tools/once_video.py --allow-buffer", text)
        self.assertNotIn("secrets.X_REFRESH_TOKEN", text)
        self.assertIn("x_token_guard.py --dispatch-short", text)
        self.assertLess(text.index("name: publish-${{ github.run_id }}"), text.index("--dispatch-short"))
        refused = text.split("Remove a refused publish trigger", 1)[1].split("Keep the published file", 1)[0]
        self.assertNotIn("busy", refused)
        short_x = (ROOT / ".github/workflows/short-x.yml").read_text(encoding="utf-8")
        self.assertIn("tools/once_video.py --allow-x", short_x)
        self.assertIn("tools/x_video_post.py", short_x)
        self.assertIn("group: x-post-oauth2", short_x)
        self.assertIn("PUBLISH_RUN_ID", short_x)
        self.assertIn("tools/once_video.py --drop", short_x)
        self.assertIn("steps.fresh.outputs.stale != '1'", short_x)
        self.assertNotIn('noted != "noted=1"', short_x)
        self.assertLess(short_x.index("\nconcurrency:\n"), short_x.index("\njobs:\n"))
        self.assertIn("PUBLISH_RUN_ID", text)
        self.assertIn("THUMB_AT", text)
        self.assertIn("TTS_ENGINE: kokoro", text)
        long = text.split("Make and upload long videos", 1)[1].split("Upload requested queue", 1)[0]
        self.assertIn("steps.find.outputs.longs != ''", long)
        self.assertIn("steps.find.outputs.paused != '1'", long)
        pause = (ROOT / "ops/videos-paused").read_text(encoding="utf-8")
        self.assertIn("preview-once", pause)
        self.assertIn("publish-once", pause)
        self.assertIn("already published", pause)
        self.assertIn("long video", pause.lower())
        self.assertTrue((ROOT / "ops/videos-paused").is_file())
        xvideo = (ROOT / ".github/workflows/x-video.yml").read_text(encoding="utf-8")
        self.assertIn("tools/once_video.py --legacy-x", xvideo)
        docs = (ROOT / "docs/production.md").read_text(encoding="utf-8")
        self.assertIn("sha256", docs)
        self.assertIn("ops/publish-once/<slug>", docs)
        self.assertIn("ops/x-video", docs)
        upload = (ROOT / "video/upload.py").read_text(encoding="utf-8")
        self.assertLess(upload.index("upload_refused"), upload.index("at = token()"))


GROK_SHA = "88be9f017a4ae477f5b0cf40451121f39c9f3005547bebbc475f5164ec63ca11"
GROK_FILE = "video/grok-arkansas/render-out/grok-image-lawsuits-move-to-one-arkansas-judge-short.mp4"


def manifest_text(sha=GROK_SHA):
    return "\n".join([
        f"sha256: {sha}",
        "seconds: 23.61",
        "title: 372 Megapacks in One Dutch Port",
        f"file: {GROK_FILE}",
        "credit: Photos: a reviewed still, not a new render.",
        "tags: Tesla, TrendingTesla",
        "",
    ])


class RouteTests(unittest.TestCase):
    def test_gate_refuses_a_published_or_busy_slug_and_accepts_one_lock(self):
        self.assertEqual(once_video.gate(True, None, "1", True), "refuse-published")
        self.assertEqual(once_video.gate(False, {"state": "published", "run": "1"}, "2", True), "refuse-published")
        self.assertEqual(
            once_video.gate(False, {"state": "publishing", "run": "1"}, "2", True), "refuse-busy")
        self.assertEqual(
            once_video.gate(True, {"state": "publishing", "run": "1"}, "1", True), "resume")
        self.assertEqual(once_video.gate(False, None, "1", False), "refuse-unlocked")
        self.assertEqual(once_video.gate(False, None, "1", True), "publish")

    def test_steps_are_not_repeated_for_the_run_that_holds_the_claim(self):
        state = once_video.fresh_state("example-slug", "9", {
            "sha256": GROK_SHA, "seconds": 23.61, "title": "372 Megapacks in One Dutch Port",
            "file": GROK_FILE, "credit": "Photos: a reviewed still.", "tags": ["Tesla"],
        })
        self.assertEqual(once_video.allow_upload_word(state, "9", False), "ok")
        self.assertEqual(once_video.allow_upload_word(state, "8", False), "refuse")
        noted, changed = once_video.note_state(state, "9", "youtube", "abcdefghijk")
        self.assertTrue(changed)
        self.assertEqual(once_video.allow_upload_word(noted, "9", False), "skip")
        self.assertEqual(once_video.allow_upload_word(noted, "9", True), "skip")
        self.assertEqual(once_video.allow_buffer_word(noted, "9"), "ok")
        self.assertEqual(once_video.allow_x_word(noted, "9"), "ok")
        pending, changed = once_video.note_state(noted, "9", "x", "pending")
        self.assertTrue(changed)
        self.assertEqual(pending["x"], "pending")
        self.assertEqual(once_video.allow_x_word(pending, "9"), "ok")
        self.assertEqual(once_video.allow_x_word(pending, "8"), "refuse")
        self.assertFalse(once_video.x_is_published(pending))
        again, changed = once_video.note_state(pending, "9", "x", "pending")
        self.assertFalse(changed)
        self.assertEqual(again["x"], "pending")
        self.assertEqual(once_video.allow_x_word(again, "9"), "ok")
        done, changed = once_video.note_state(pending, "9", "x", "12345")
        self.assertTrue(changed)
        self.assertEqual(done["state"], "published")
        self.assertTrue(once_video.x_is_published(done))
        self.assertEqual(once_video.allow_x_word(done, "9"), "skip")
        self.assertEqual(once_video.allow_x_word(done, "8"), "refuse")
        with self.assertRaises(ValueError):
            once_video.note_state(state, "9", "x", "pending")
        with self.assertRaises(ValueError):
            once_video.note_state(noted, "9", "youtube", "othermovie1")

    def test_the_reply_carries_both_links_and_the_title_has_none(self):
        reply = once_video.x_reply(SLUG, "https://youtu.be/abcdefghijk")
        self.assertEqual(reply, f"https://youtu.be/abcdefghijk\nhttps://trendingtesla.com/{SLUG}/")
        with self.assertRaises(ValueError):
            once_video.x_reply(SLUG, "https://example.com/watch")
        spec = once_video.parse_manifest(manifest_text())
        self.assertEqual(spec["sha256"], GROK_SHA)
        self.assertEqual(spec["title"], "372 Megapacks in One Dutch Port")
        self.assertTrue(once_video.file_matches(spec))
        with self.assertRaises(ValueError):
            once_video.parse_manifest("sha256: nope\nseconds: 1\ntitle: Hi\nfile: video/a.mp4\ncredit: Photos: x")
        with self.assertRaises(ValueError):
            once_video.parse_manifest(manifest_text().replace(GROK_FILE, "video/../../etc/passwd.mp4"))

    def test_a_locked_manifest_is_one_publish_and_a_second_run_is_refused(self):
        slug = SLUG
        trigger = ROOT / "ops/publish-once" / slug
        state = ROOT / "ops/publish-state" / f"{slug}.json"
        self.assertFalse(trigger.exists())
        self.assertFalse(state.exists())
        trigger.parent.mkdir(parents=True, exist_ok=True)
        try:
            trigger.write_text(manifest_text(), encoding="utf-8")
            self.assertTrue(once_video.reviewed(slug))
            self.assertFalse(once_video.has_story(slug))
            fresh = self._fresh_publish(slug)
            self.assertIn(f"slugs={slug}", fresh)
            self.assertIn("x=1", fresh)
            self.assertIn("thumb=0", fresh)
            self.assertNotIn("qstory=1", fresh)
            self.assertNotIn("preview=1", fresh)
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text('{"state":"publishing","run":"111","youtube":"","buffer":false,"x":""}\n',
                             encoding="utf-8")
            busy = once_video.outputs("publish", slug, "222")
            self.assertIn("refused=busy", busy)
            self.assertIn("slugs=", busy)
            self.assertNotIn(f"slugs={slug}", busy)
            self.assertIn("x=0", busy)
            same = once_video.outputs("publish", slug, "111")
            self.assertIn("resume=1", same)
            self.assertIn(f"slugs={slug}", same)
            self.assertIn("x=1", same)
        finally:
            trigger.unlink(missing_ok=True)
            state.unlink(missing_ok=True)

    def test_a_pending_publish_can_be_retried_without_another_upload(self):
        slug = "tesla-pauses-robotaxi-in-round-rock-after-crash"
        state = {
            "state": "publishing", "run": "50064133341", "youtube": "C7hQCctq-Qo",
            "buffer": True, "x": "pending",
        }
        self.assertEqual(once_video.retry_word(state), "ok")
        self.assertEqual(once_video.retry_lines(state, slug), [
            "skip=0",
            f"slug={slug}",
            "publish_run=50064133341",
            "youtube_url=https://youtu.be/C7hQCctq-Qo",
        ])
        done = dict(state, state="published", x="1234567890")
        self.assertEqual(once_video.retry_word(done), "skip")
        self.assertEqual(once_video.retry_lines(done, slug)[0], "skip=1")
        self.assertEqual(once_video.retry_word({"state": "publishing", "run": "1", "youtube": "", "x": "pending"}), "refuse")
        short_x = (ROOT / ".github/workflows/short-x.yml").read_text(encoding="utf-8")
        self.assertIn("ops/retry-x/**", short_x)
        self.assertIn("--retry-push", short_x)
        self.assertIn("--drop-retry", short_x)
        self.assertNotIn("video/upload.py", short_x)
        self.assertNotIn("tiktok", short_x.lower())

    def test_a_pending_x_post_is_retried_by_the_holding_run(self):
        pending = {
            "state": "publishing", "run": "50064133341", "youtube": "C7hQCctq-Qo",
            "buffer": True, "x": "pending",
        }
        self.assertEqual(once_video.allow_x_word(pending, "50064133341"), "ok")
        self.assertEqual(once_video.allow_x_word(pending, "50063135317"), "refuse")
        self.assertFalse(once_video.x_is_published(pending))
        real = once_video.load_state
        once_video.load_state = lambda _slug: pending
        try:
            self.assertFalse(once_video.x_refused("example-slug", "50064133341"))
            self.assertTrue(once_video.x_refused("example-slug", "1"))
        finally:
            once_video.load_state = real
        published = dict(pending, state="published", x="1234567890")
        self.assertTrue(once_video.x_is_published(published))
        self.assertEqual(once_video.allow_x_word(published, "50064133341"), "skip")

    def test_require_file_accepts_only_the_locked_bytes(self):
        slug = "tesla-pauses-robotaxi-in-round-rock-after-crash"
        path = ROOT / "video/round-rock-robotaxi/render-out" / f"{slug}-short.mp4"
        self.assertEqual(once_video.require_file(slug, path), 0)
        with self.assertRaises(SystemExit) as caught:
            once_video.require_file(slug, ROOT / "ops/videos-paused")
        self.assertIn(once_video.load_state(slug)["sha256"], str(caught.exception))

    def test_a_published_slug_is_refused_for_the_old_x_trigger(self):
        slug = "grok-image-lawsuits-move-to-one-arkansas-judge"
        self.assertTrue(once_video.recorded(slug))
        self.assertTrue(once_video.x_refused(slug, "999"))
        self.assertTrue(once_video.x_refused(slug, ""))

    def _fresh_publish(self, slug):
        real = once_video.recorded
        once_video.recorded = lambda _slug: False
        try:
            return once_video.outputs("publish", slug, "111")
        finally:
            once_video.recorded = real


if __name__ == "__main__":
    unittest.main()
