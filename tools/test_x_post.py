#!/usr/bin/env python3
"""Tests for tools/x_post.py. Run: python3 tools/test_x_post.py"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import x_post  # noqa: E402


def article(title, description, slug="sample-slug"):
    return {"slug": slug, "en": {"title": title, "description": description}}


class FormatTests(unittest.TestCase):
    def test_url_counts_as_tco_length(self):
        url = "https://trendingtesla.com/wsj-says-spacex-and-tesla-near-a-merger/"
        self.assertGreater(len(url), x_post.TCO_LEN)
        self.assertEqual(x_post.x_length("hi " + url + " there"), 3 + x_post.TCO_LEN + 6)
        self.assertEqual(x_post.x_length("abc"), 3)
        self.assertEqual(x_post.x_length(url + " " + url), x_post.TCO_LEN + 1 + x_post.TCO_LEN)

    def test_first_sentence_keeps_abbreviations_and_decimals(self):
        self.assertEqual(
            x_post.first_sentence("U.S. drivers get a new option. Second sentence stays out."),
            "U.S. drivers get a new option.",
        )
        self.assertEqual(
            x_post.first_sentence("FSD V15.2 arrives later. More follows."),
            "FSD V15.2 arrives later.",
        )
        self.assertEqual(
            x_post.first_sentence("Dr. Who checked the car. Next."),
            "Dr. Who checked the car.",
        )

    def test_post_shape_and_limit(self):
        text = x_post.compose(article(
            "WSJ says SpaceX and Tesla near a merger",
            "The Wall Street Journal reported a combination. A second sentence is left out.",
            "wsj-says-spacex-and-tesla-near-a-merger",
        ))
        lines = text.split("\n")
        self.assertEqual(lines[0], "WSJ says SpaceX and Tesla near a merger")
        self.assertEqual(lines[1], "")
        self.assertEqual(lines[2], "The Wall Street Journal reported a combination.")
        self.assertNotIn("second sentence", text.lower())
        self.assertEqual(lines[-1], "https://trendingtesla.com/wsj-says-spacex-and-tesla-near-a-merger/")
        self.assertLessEqual(x_post.x_length(text), x_post.LIMIT)
        self.assertNotIn("#", text)

    def test_overlong_lead_ends_on_a_clause(self):
        title = "Tesla owes 161700 Canadian dollars after the fire"
        lead = (
            "A Quebec judge refused to reopen a default judgment against Tesla Canada over a 2020 Model X "
            "that caught fire while being driven, saying the company's claim that fires usually come from "
            "misuse was backed by no data."
        )
        text = x_post.compose(article(title, lead, "model-x-fire"))
        self.assertIn("while being driven.", text)
        self.assertNotIn("was backed", text)
        self.assertLessEqual(x_post.x_length(text), 280)

        title = "EU delays Tesla Assisted Driving meeting to mid-December"
        lead = (
            "On 25 November 2026 a European Commission spokesperson told Reuters the Technical Committee "
            "on Motor Vehicles will meet on 15 December to consider Tesla's bid for EU-wide approval of "
            "Tesla Assisted Driving."
        )
        text = x_post.compose(article(title, lead, "eu-delays-the-meeting"))
        lead_line = text.split("\n\n")[1]
        self.assertTrue(lead_line.endswith("EU-wide approval."))
        self.assertNotIn("of Tesla", lead_line)
        self.assertLessEqual(x_post.x_length(text), 280)

    def test_long_lead_trims_on_a_word_and_keeps_the_title(self):
        title = "EU delays Tesla Assisted Driving meeting to mid-December"
        lead = "On 25 November 2026 a spokesperson described the calendar " + ("in careful detail " * 30)
        text = x_post.compose(article(title, lead.strip() + ".", "eu-delays-the-meeting"))
        self.assertTrue(text.startswith(title + "\n\n"))
        self.assertNotIn("…", text)
        self.assertNotIn("...", text)
        body = text.split("\n")[2]
        self.assertFalse(body.endswith(" "))
        self.assertIn(body[-1], ".!?")
        self.assertNotRegex(body, r"\b(and|or|the|of|to|for|with)\.$")
        self.assertLessEqual(x_post.x_length(text), x_post.LIMIT)
        self.assertEqual(text.split("\n")[-1], "https://trendingtesla.com/eu-delays-the-meeting/")

    def test_title_is_never_ellipsized(self):
        title = "T" * 300
        text = x_post.compose(article(title, "A short lead that should be dropped because the title is enormous."))
        self.assertTrue(text.startswith(title))
        self.assertNotIn("…", text)
        self.assertNotIn("...", text)
        self.assertNotIn("short lead", text)

    def test_no_hashtag_is_added(self):
        text = x_post.compose(article("Tesla opens a new site", "The site is in Texas."))
        self.assertNotIn("#", text)


class RealArticleTests(unittest.TestCase):
    def articles(self):
        folder = ROOT / "content/articles"
        found = []
        for path in sorted(folder.glob("*.json")):
            found.append(json.loads(path.read_text(encoding="utf-8")))
        return found

    def test_every_article_fits_x(self):
        seen = 0
        for raw in self.articles():
            text = x_post.compose(raw)
            title = raw["en"]["title"].strip()
            url = f"https://trendingtesla.com/{raw['slug']}/"
            self.assertEqual(text.split("\n", 1)[0], title, raw["slug"])
            self.assertNotIn("…", text.split("\n", 1)[0])
            self.assertFalse(text.split("\n", 1)[0].endswith("..."))
            self.assertIn(url, text)
            self.assertEqual(text.strip().splitlines()[-1], url)
            self.assertLessEqual(x_post.x_length(text), 280, raw["slug"])
            self.assertNotIn("#", text, raw["slug"])
            if "\n\n" in text[len(title):]:
                lead = text.split("\n\n")[1]
                if lead != url:
                    self.assertIn(lead[-1], ".!?", raw["slug"])
            seen += 1
        self.assertGreater(seen, 300)

    def test_recent_articles_dry_run(self):
        recent = sorted((ROOT / "content/articles").glob("*.json"))[-8:]
        self.assertGreaterEqual(len(recent), 8)
        env = os.environ.copy()
        env.pop("BUFFER_API_KEY", None)
        env.pop("GITHUB_EVENT_NAME", None)
        env["X_POST_WAIT"] = "0"
        for path in recent:
            raw = json.loads(path.read_text(encoding="utf-8"))
            slug = raw["slug"]
            buf = StringIO()
            with redirect_stdout(buf):
                with mock.patch.dict(os.environ, env, clear=True):
                    code = x_post.main(["--slug", slug, "--dry-run"])
            out = buf.getvalue()
            self.assertEqual(code, 0, slug)
            self.assertIn(raw["en"]["title"], out)
            self.assertIn(f"https://trendingtesla.com/{slug}/", out)
            self.assertIn("mode: shareNow", out)
            self.assertIn("schedulingType: automatic", out)
            self.assertIn("::warning::BUFFER_API_KEY missing", out)
            self.assertNotIn("createPost(input:", out.split("mutation", 1)[0])
            length = int(out.split("x_length: ", 1)[1].split("/", 1)[0])
            self.assertLessEqual(length, 280, slug)
            self.assertNotIn("…", out.split("mutation", 1)[0])


class MutationTests(unittest.TestCase):
    def test_enums_are_unquoted_and_text_is_escaped(self):
        text = 'He said "go"\nnow https://trendingtesla.com/a/'
        payload = x_post.attempts(text, "chan-1", now=__import__("datetime").datetime(2026, 12, 1, 8, 0, tzinfo=__import__("datetime").timezone.utc))[1]
        mut = x_post.mutation(x_post.attempts(text, "chan-1")[0])
        self.assertIn("schedulingType: automatic", mut)
        self.assertIn("mode: shareNow", mut)
        self.assertNotIn("schedulingType: \"automatic\"", mut)
        self.assertNotIn("mode: \"shareNow\"", mut)
        self.assertIn(json.dumps(text, ensure_ascii=False), mut)
        self.assertIn("... on PostActionSuccess { post { id } }", mut)
        self.assertIn("... on MutationError { message }", mut)
        self.assertIn("createPost(input:", mut)
        self.assertEqual(payload["mode"], "customScheduled")
        self.assertRegex(payload["dueAt"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.000Z$")
        scheduled = x_post.mutation(payload)
        self.assertIn("mode: customScheduled", scheduled)
        self.assertIn("dueAt:", scheduled)
        self.assertNotIn("mode: \"customScheduled\"", scheduled)

    def test_channel_query_quotes_the_org_id(self):
        query = x_post.channels_query('org"1')
        self.assertIn(json.dumps('org"1'), query)
        self.assertIn("service", query)


class ChannelTests(unittest.TestCase):
    def test_service_names(self):
        channels = [
            {"id": "1", "name": "IG", "service": "instagram"},
            {"id": "2", "name": "TT", "service": "Twitter"},
            {"id": "3", "name": "Alt", "service": "x"},
            {"id": "4", "name": "FB", "service": "facebook"},
        ]
        picked = x_post.x_channels(channels)
        self.assertEqual([c["id"] for c in picked], ["2", "3"])

    def test_missing_key_exits_zero_and_lists_that_services_were_not_queried(self):
        env = {"X_POST_WAIT": "0"}
        buf = StringIO()
        with redirect_stdout(buf), mock.patch.dict(os.environ, env, clear=True):
            code = x_post.main(["--slug", "wsj-says-spacex-and-tesla-near-a-merger"])
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("::warning::BUFFER_API_KEY missing, skipping X", out)
        self.assertIn("Connected services: not queried", out)
        self.assertNotIn("createPost", out)

    def test_no_x_channel_warns_with_connected_services_and_exits_zero(self):
        channels = [
            {"id": "ig", "name": "Trending IG", "service": "instagram"},
            {"id": "fb", "name": "Trending FB", "service": "facebook"},
            {"id": "tt", "name": "Trending TikTok", "service": "tiktok"},
        ]

        def fake_gql(query, variables=None):
            if "organizations" in query:
                return {"account": {"organizations": [{"id": "org", "name": "TT"}]}}
            if "channels" in query:
                return {"channels": channels}
            raise AssertionError(query)

        env = {"BUFFER_API_KEY": "test-key", "X_POST_WAIT": "0", "GITHUB_EVENT_NAME": "workflow_dispatch", "INPUT_SLUG": "wsj-says-spacex-and-tesla-near-a-merger"}
        buf = StringIO()
        with redirect_stdout(buf), mock.patch.dict(os.environ, env, clear=True), mock.patch.object(x_post, "gql", fake_gql):
            code = x_post.main([])
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("::warning::No X/Twitter channel", out)
        self.assertIn("instagram", out)
        self.assertIn("facebook", out)
        self.assertIn("tiktok", out)
        self.assertNotIn("createPost", out)

    def test_list_channels_prints_name_service_id_and_does_not_post(self):
        def fake_gql(query, variables=None):
            if "organizations" in query:
                return {"account": {"organizations": [{"id": "org", "name": "TT"}]}}
            if "channels" in query:
                return {"channels": [{"id": "tw1", "name": "TrendingTeslaCo", "service": "twitter"}]}
            raise AssertionError("posted: " + query[:80])

        buf = StringIO()
        with redirect_stdout(buf), mock.patch.dict(os.environ, {"BUFFER_API_KEY": "k", "X_POST_WAIT": "0"}, clear=True), mock.patch.object(x_post, "gql", fake_gql):
            code = x_post.main(["--list-channels"])
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("name=TrendingTeslaCo service=twitter id=tw1", out)
        self.assertIn("services: twitter", out)

    def test_dry_run_builds_mutation_and_does_not_send(self):
        sent = []

        def fake_gql(query, variables=None):
            if "createPost" in query:
                sent.append(query)
                raise AssertionError("dry run must not send")
            if "organizations" in query:
                return {"account": {"organizations": [{"id": "org", "name": "TT"}]}}
            if "channels" in query:
                return {"channels": [{"id": "tw1", "name": "TrendingTeslaCo", "service": "twitter"}]}
            raise AssertionError(query)

        buf = StringIO()
        with redirect_stdout(buf), mock.patch.dict(os.environ, {"BUFFER_API_KEY": "k", "X_POST_WAIT": "0"}, clear=True), mock.patch.object(x_post, "gql", fake_gql):
            code = x_post.main(["--slug", "wsj-says-spacex-and-tesla-near-a-merger", "--dry-run"])
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertEqual(sent, [])
        self.assertIn("WSJ says SpaceX and Tesla near a merger", out)
        self.assertIn("https://trendingtesla.com/wsj-says-spacex-and-tesla-near-a-merger/", out)
        self.assertIn('"channelId": "tw1"', out)
        self.assertIn("mode: shareNow", out)
        self.assertLessEqual(int(out.split("x_length: ", 1)[1].split("/", 1)[0]), 280)

    def test_share_now_then_scheduled_fallback(self):
        calls = []

        def fake_gql(query, variables=None):
            if "organizations" in query:
                return {"account": {"organizations": [{"id": "org", "name": "TT"}]}}
            if query.startswith("query { channels"):
                return {"channels": [{"id": "tw1", "name": "TrendingTeslaCo", "service": "twitter"}]}
            if "createPost" in query:
                calls.append(query)
                if "shareNow" in query:
                    return {"createPost": {"message": "shareNow rejected"}}
                return {"createPost": {"post": {"id": "post-9"}}}
            raise AssertionError(query)

        env = {
            "BUFFER_API_KEY": "k",
            "X_POST_WAIT": "0",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "INPUT_SLUG": "wsj-says-spacex-and-tesla-near-a-merger",
        }
        buf = StringIO()
        with redirect_stdout(buf), mock.patch.dict(os.environ, env, clear=True), mock.patch.object(x_post, "gql", fake_gql):
            code = x_post.main([])
        out = buf.getvalue()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 2)
        self.assertIn("mode: shareNow", calls[0])
        self.assertIn("mode: customScheduled", calls[1])
        self.assertIn("schedulingType: automatic", calls[0])
        self.assertIn("post-9", out)
        self.assertIn("for wsj-says-spacex-and-tesla-near-a-merger", out)


class DiffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = os.environ.copy()
        self.env.update({
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        })
        subprocess.run(["git", "init", "-b", "main"], cwd=self.root, check=True, capture_output=True)
        (self.root / "ops").mkdir()
        (self.root / "ops" / "videos-paused").write_text("paused\n", encoding="utf-8")
        (self.root / "content" / "articles").mkdir(parents=True)
        self.commit_file("2026-01-01-one.json", "one", "First title", "First lead.")
        self.base = self.rev()
        self.write_article("2026-01-01-one.json", "one", "First title edited", "Edited lead.")
        self.commit_file("2026-01-02-two.json", "two", "Second title", "Second lead.")
        (self.root / "content" / "articles" / "notes.md").write_text("not an article\n", encoding="utf-8")
        self.git("add", "content/articles/notes.md", "content/articles/2026-01-01-one.json")
        self.git("commit", "-m", "edit and a non-json file")
        self.head = self.rev()

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, env=self.env)

    def rev(self):
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, check=True, capture_output=True, text=True, env=self.env).stdout.strip()

    def write_article(self, name, slug, title, description):
        path = self.root / "content" / "articles" / name
        path.write_text(json.dumps({"slug": slug, "en": {"title": title, "description": description}}), encoding="utf-8")
        return path

    def commit_file(self, name, slug, title, description):
        self.write_article(name, slug, title, description)
        self.git("add", f"content/articles/{name}")
        self.git("commit", "-m", name)

    def test_only_added_json_is_selected_while_videos_are_paused(self):
        self.assertTrue((self.root / "ops" / "videos-paused").exists())
        added = x_post.added_article_files(self.root, self.base, self.head, [])
        self.assertEqual(added, ["content/articles/2026-01-02-two.json"])
        err = StringIO()
        with redirect_stderr(err):
            tip_only = x_post.added_article_files(self.root, "0" * 40, self.head, [])
        # The tip commit edits an article and adds a non-json file, so a missing push base
        # that has no commit list must not repost the earlier article.
        self.assertEqual(tip_only, [])
        self.assertIn("Push base is missing", err.getvalue())
        self.assertIn("tip commit only", err.getvalue())

    def test_commits_in_the_push_include_each_added_file(self):
        commits = subprocess.run(
            ["git", "rev-list", "--reverse", "HEAD"], cwd=self.root, check=True, capture_output=True, text=True, env=self.env,
        ).stdout.split()
        added = x_post.added_article_files(self.root, "0" * 40, self.head, commits)
        self.assertEqual(added, [
            "content/articles/2026-01-01-one.json",
            "content/articles/2026-01-02-two.json",
        ])

    def test_deleted_add_is_not_a_net_add(self):
        path = self.root / "content" / "articles" / "2026-01-03-three.json"
        self.write_article("2026-01-03-three.json", "three", "Third", "Third lead.")
        self.git("add", "content/articles/2026-01-03-three.json")
        self.git("commit", "-m", "add three")
        path.unlink()
        self.git("add", "-A", "content/articles")
        self.git("commit", "-m", "delete three")
        added = x_post.added_article_files(self.root, self.head, "HEAD", [])
        self.assertNotIn("content/articles/2026-01-03-three.json", added)
        self.assertNotIn("content/articles/2026-01-01-one.json", added)


class WorkflowTests(unittest.TestCase):
    def test_workflow_posts_on_main_and_ignores_the_video_pause(self):
        text = (ROOT / ".github" / "workflows" / "x-post.yml").read_text(encoding="utf-8")
        self.assertIn("branches: [main]", text)
        self.assertIn('paths: ["content/articles/**"]', text)
        self.assertIn("secrets.BUFFER_API_KEY", text)
        self.assertIn("slug:", text)
        self.assertIn("dry_run:", text)
        self.assertIn("list_channels:", text)
        self.assertIn("type: boolean", text)
        self.assertIn("fetch-depth: 0", text)
        self.assertIn("tools/x_post.py", text)
        self.assertNotIn("hashFiles('ops/videos-paused')", text)
        body = text.replace(
            "# ops/videos-paused stops YouTube and Shorts only. This workflow does not read that file,\n", "")
        self.assertNotIn("ops/videos-paused", body)
        script = (ROOT / "tools" / "x_post.py").read_text(encoding="utf-8")
        code = script.split('"""', 2)[-1]
        self.assertIn('"--diff-filter=A"', code)
        self.assertNotIn("videos-paused", code)


if __name__ == "__main__":
    unittest.main()
