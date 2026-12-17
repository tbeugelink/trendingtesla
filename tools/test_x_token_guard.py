#!/usr/bin/env python3
"""A stale X_REFRESH_TOKEN snapshot is re-dispatched and never refreshed."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import x_token_guard as guard  # noqa: E402

SLUG = "tesla-pauses-robotaxi-in-round-rock-after-crash"
RUN = "50064133341"
URL = "https://youtu.be/C7hQCctq-Qo"
UPDATED = "2026-12-17T13:29:42Z"
CREATED_BEFORE = "2026-12-17T13:29:16Z"
CREATED_AFTER = "2026-12-17T13:36:32Z"


def short_env():
    return {
        "GUARD_SLUG": SLUG,
        "GUARD_PUBLISH_RUN": RUN,
        "GUARD_YOUTUBE_URL": URL,
        "GUARD_ARTIFACT_RUN": RUN,
    }


class SnapshotTests(unittest.TestCase):
    def test_a_secret_written_after_the_run_is_stale(self):
        self.assertTrue(guard.snapshot_stale(UPDATED, CREATED_BEFORE))
        self.assertTrue(guard.snapshot_stale(CREATED_BEFORE, CREATED_BEFORE))
        self.assertFalse(guard.snapshot_stale(UPDATED, CREATED_AFTER))

    def test_decide_redispatches_twice_then_stops(self):
        self.assertEqual(guard.decide(False, 0), "use")
        self.assertEqual(guard.decide(True, 0), "redispatch")
        self.assertEqual(guard.decide(True, 1), "redispatch")
        self.assertEqual(guard.decide(True, 2), "give-up")
        self.assertEqual(guard.decide(True, "2"), "give-up")

    def test_a_fresh_snapshot_does_not_dispatch(self):
        def dispatch(_workflow, _inputs):
            raise AssertionError("dispatched")

        self.assertEqual(
            guard.execute(guard.SHORT_WORKFLOW, UPDATED, CREATED_AFTER, 0, dispatch, short_env()),
            "use",
        )

    def test_a_stale_short_run_redispatches_the_same_claim(self):
        sent = []
        action = guard.execute(
            guard.SHORT_WORKFLOW, UPDATED, CREATED_BEFORE, 0, lambda name, inputs: sent.append((name, inputs)),
            short_env(),
        )
        self.assertEqual(action, "redispatch")
        self.assertEqual(sent, [(
            "short-x.yml",
            {
                "slug": SLUG,
                "publish_run": RUN,
                "youtube_url": URL,
                "artifact_run": RUN,
                "attempt": "1",
            },
        )])
        blob = json.dumps(sent)
        self.assertNotIn("token", blob.lower())
        self.assertNotIn("ghp", blob)

    def test_a_stale_article_run_keeps_the_push_range(self):
        sent = []
        env = {
            "INPUT_SLUG": "",
            "INPUT_DRY_RUN": "false",
            "INPUT_CHECK_AUTH": "false",
            "BEFORE": "aaa111",
            "AFTER": "bbb222",
        }
        guard.execute(
            guard.ARTICLE_WORKFLOW, UPDATED, CREATED_BEFORE, 1,
            lambda name, inputs: sent.append((name, inputs)), env,
        )
        self.assertEqual(sent[0][0], "x-post.yml")
        self.assertEqual(sent[0][1]["before"], "aaa111")
        self.assertEqual(sent[0][1]["after"], "bbb222")
        self.assertEqual(sent[0][1]["attempt"], "2")
        self.assertEqual(sent[0][1]["dry_run"], "false")
        self.assertEqual(sent[0][1]["slug"], "")

    def test_the_third_stale_run_does_not_dispatch_or_refresh(self):
        def dispatch(_workflow, _inputs):
            raise AssertionError("dispatched")

        with self.assertRaises(SystemExit) as caught:
            guard.execute(guard.ARTICLE_WORKFLOW, UPDATED, CREATED_BEFORE, 2, dispatch, {})
        self.assertIn("does not refresh", str(caught.exception))

    def test_a_bad_timestamp_does_not_dispatch(self):
        def dispatch(_workflow, _inputs):
            raise AssertionError("dispatched")

        with self.assertRaises(SystemExit) as caught:
            guard.execute(guard.SHORT_WORKFLOW, "yesterday", CREATED_AFTER, 0, dispatch, short_env())
        self.assertIn("does not refresh", str(caught.exception))

    def test_an_earlier_x_run_that_finished_later_is_stale(self):
        runs = [{
            "conclusion": "success",
            "created_at": "2026-12-17T13:24:00Z",
            "updated_at": UPDATED,
        }]
        self.assertTrue(guard.completion_stale(runs, CREATED_BEFORE))
        self.assertFalse(guard.completion_stale(runs, "2026-12-17T13:40:00Z"))
        self.assertFalse(guard.completion_stale([
            {"conclusion": "cancelled", "created_at": "2026-12-17T13:24:00Z", "updated_at": UPDATED},
        ], CREATED_BEFORE))

    def test_short_dispatch_rejects_a_link_that_is_not_youtube(self):
        with self.assertRaises(SystemExit) as caught:
            guard.short_dispatch_inputs(SLUG, RUN, "https://x.com/status/1", "", "0")
        self.assertIn("youtu.be", str(caught.exception))
        inputs = guard.short_dispatch_inputs(SLUG, RUN, URL, "", "0")
        self.assertEqual(inputs["artifact_run"], RUN)
        self.assertEqual(inputs["attempt"], "0")


class WorkflowTests(unittest.TestCase):
    def test_the_short_post_is_a_fresh_run_and_both_sides_guard_the_snapshot(self):
        shorts = (ROOT / ".github/workflows/shorts.yml").read_text(encoding="utf-8")
        short_x = (ROOT / ".github/workflows/short-x.yml").read_text(encoding="utf-8")
        article = (ROOT / ".github/workflows/x-post.yml").read_text(encoding="utf-8")
        reauth = (ROOT / ".github/workflows/x-reauth.yml").read_text(encoding="utf-8")
        self.assertNotIn("secrets.X_REFRESH_TOKEN", shorts)
        self.assertNotIn("\n  post_x:", shorts)
        self.assertIn("--dispatch-short", shorts)
        self.assertLess(shorts.index("name: publish-${{ github.run_id }}"), shorts.index("--dispatch-short"))
        self.assertIn("group: x-post-oauth2\n", short_x)
        self.assertLess(short_x.index("\nconcurrency:\n"), short_x.index("\njobs:\n"))
        self.assertEqual(short_x.count("concurrency:"), 1)
        self.assertIn("x_token_guard.py --workflow short-x.yml", short_x)
        self.assertIn("secrets.X_REFRESH_TOKEN", short_x)
        self.assertIn("--require-file", short_x)
        self.assertLess(article.index("x_token_guard.py"), article.index("X_POST_WAIT=240"))
        self.assertLess(article.index("X_POST_WAIT=240"), article.index("python tools/x_post.py"))
        self.assertIn("actions: write", article)
        self.assertLess(
            reauth.index("x_token_guard.py --workflow x-reauth.yml"),
            reauth.index("tools/x_reauth.py check"),
        )
        deliver = (ROOT / "tools" / "x_post.py").read_text(encoding="utf-8").split("def deliver(", 1)[1]
        deliver = deliver.split("\ndef run_check_auth", 1)[0]
        self.assertLess(deliver.index("refresh_access_token"), deliver.index("wait_for_deploy"))


if __name__ == "__main__":
    unittest.main()
