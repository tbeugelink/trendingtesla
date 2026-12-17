#!/usr/bin/env python3
"""A Short video post never falls back to a link-only tweet. Run: python3 tools/test_x_video_post.py"""
import io
import json
import os
import sys
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import x_post  # noqa: E402
import x_video_post  # noqa: E402

ACCESS = "atkSampleAccess005xyz"
ROTATED = "rfrSampleRotated006xyz"


def token(scope):
    return ACCESS, [ROTATED], 0, scope


class VideoPostTests(unittest.TestCase):
    def test_a_refused_slug_does_not_refresh_or_post(self):
        import once_video
        with mock.patch.object(once_video, "x_refused", return_value=True), \
                mock.patch.object(x_post, "refresh_access_token", side_effect=AssertionError("refreshed")), \
                redirect_stdout(io.StringIO()) as buf:
            code = x_video_post.main([
                "--video", "video/out/sample-en-short.mp4",
                "--text", "372 Megapacks in One Dutch Port",
                "--reply", "https://youtu.be/abc\nhttps://trendingtesla.com/sample/",
            ])
        out = buf.getvalue()
        self.assertEqual(code, 1, out)
        self.assertIn("Refusing a second X post", out)
        self.assertIn("Nothing was posted", out)

    def test_publish_run_id_is_the_claim_not_the_x_workflow(self):
        import once_video
        seen = {}

        def refused(slug, run_id):
            seen["slug"] = slug
            seen["run"] = run_id
            return True

        with mock.patch.object(once_video, "x_refused", refused), \
                mock.patch.dict(os.environ, {"PUBLISH_RUN_ID": "50064133341", "GITHUB_RUN_ID": "999"}), \
                redirect_stdout(io.StringIO()):
            code = x_video_post.main([
                "--video", "video/out/sample-en-short.mp4",
                "--text", "372 Megapacks in One Dutch Port",
                "--reply", "https://youtu.be/abc\nhttps://trendingtesla.com/sample/",
            ])
        self.assertEqual(code, 1)
        self.assertEqual(seen["run"], "50064133341")
        self.assertEqual(seen["slug"], "sample")

    def test_dry_run_sends_nothing_and_keeps_the_link_in_the_reply(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = x_video_post.main([
                "--video", "video/out/sample-en-short.mp4",
                "--text", "372 Megapacks in One Dutch Port #Shorts",
                "--reply", "https://youtu.be/abc\nhttps://trendingtesla.com/sample/",
                "--dry-run",
            ])
        out = buf.getvalue()
        self.assertEqual(code, 0, out)
        self.assertIn("dry-run: send nothing", out)
        self.assertIn("372 Megapacks in One Dutch Port", out)
        self.assertNotIn("#Shorts", out)
        body = json.loads(next(line for line in out.splitlines() if line.startswith('{"text"')))
        self.assertNotIn("https://", body["text"])
        self.assertEqual(body["text"], "372 Megapacks in One Dutch Port")
        self.assertIn("https://youtu.be/abc", out)

    def test_a_link_in_the_main_text_is_refused(self):
        with self.assertRaises(SystemExit) as caught:
            x_video_post.post_text("Watch https://youtu.be/abc")
        self.assertIn("must not contain a link", str(caught.exception))

    def test_missing_media_write_does_not_post(self):
        calls = []

        def refresh(_creds, _action):
            return token("tweet.read tweet.write users.read offline.access")

        def urlopen(req, timeout=None):
            calls.append(req.full_url)
            raise AssertionError("network")

        with mock.patch.object(x_post, "refresh_access_token", refresh), \
                mock.patch.object(x_post.urllib.request, "urlopen", urlopen), \
                redirect_stdout(io.StringIO()) as buf:
            code = x_video_post.main([
                "--video", str(ROOT / "ops/videos-paused"),
                "--text", "372 Megapacks in One Dutch Port",
                "--reply", "https://trendingtesla.com/sample/",
            ])
        out = buf.getvalue()
        self.assertEqual(code, 1, out)
        self.assertIn("media.write", out)
        self.assertIn("no link-only post was sent", out.lower())
        self.assertEqual(calls, [])

    def test_upload_403_does_not_post_text(self):
        calls = []

        def refresh(_creds, _action):
            return token("tweet.read tweet.write users.read media.write offline.access")

        def urlopen(req, timeout=None):
            calls.append(req.full_url)
            body = json.dumps({"errors": [{"message": "Your token does not include the media.write scope."}]})
            raise urllib.error.HTTPError(req.full_url, 403, "forbidden", None, io.BytesIO(body.encode()))

        video = ROOT / "video/out/x-video-test.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"not-a-real-video")
        try:
            with mock.patch.object(x_post, "refresh_access_token", refresh), \
                    mock.patch.object(x_post.urllib.request, "urlopen", urlopen), \
                    redirect_stdout(io.StringIO()) as buf:
                code = x_video_post.main([
                    "--video", str(video),
                    "--text", "372 Megapacks in One Dutch Port",
                    "--reply", "https://youtu.be/abc\nhttps://trendingtesla.com/sample/",
                ])
        finally:
            video.unlink(missing_ok=True)
        out = buf.getvalue()
        self.assertEqual(code, 1, out)
        self.assertIn("media.write", out)
        self.assertIn("No link-only post was sent", out)
        self.assertTrue(any("initialize" in url for url in calls), calls)
        self.assertFalse(any(url.rstrip("/").endswith("/2/tweets") for url in calls), calls)


if __name__ == "__main__":
    unittest.main()
