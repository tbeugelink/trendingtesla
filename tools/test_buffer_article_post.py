#!/usr/bin/env python3
"""Tests for tools/buffer_article_post.py. Run: python3 tools/test_buffer_article_post.py"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import buffer_article_post as poster  # noqa: E402

KEY = "bufSampleKey001secret"
WSJ_SLUG = "wsj-says-spacex-and-tesla-near-a-merger"
CYBER_SLUG = "tesla-sets-december-10-for-cybercab-in-miami"


def article(title, description, slug="sample-slug", **extra):
    raw = {"slug": slug, "en": {"title": title, "description": description}}
    raw.update(extra)
    return raw


def sample_env(**extra):
    env = {"BUFFER_POST_WAIT": "0", "BUFFER_API_KEY": KEY}
    env.update(extra)
    return env


def gql_data(data):
    return (200, json.dumps({"data": data}))


def organizations(org_id="org1", name="TrendingTesla"):
    return gql_data({"account": {"organizations": [{"id": org_id, "name": name}]}})


def channel(service, cid, name, kind, locked=False, disconnected=False):
    return {
        "id": cid,
        "name": name,
        "service": service,
        "type": kind,
        "isLocked": locked,
        "isDisconnected": disconnected,
    }


def channels_response(*rows):
    return gql_data({"channels": list(rows)})


def page_and_business():
    return channels_response(
        channel("facebook", "fb1", "TrendingTesla", "page"),
        channel("instagram", "ig1", "trendingtesla", "business"),
    )


def created(post_id):
    return gql_data({"createPost": {"post": {"id": str(post_id)}}})


def rejected(message):
    return gql_data({"createPost": {"message": message}})


def ok_response(status, body):
    raw = body if isinstance(body, bytes) else body.encode()
    resp = mock.MagicMock()
    resp.status = status
    resp.read.return_value = raw
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def query_of(req):
    return json.loads(req.data.decode())["query"]


@contextlib.contextmanager
def sandbox(env, responses=None, urlopen_side_effect=None, push_articles=None):
    calls = []
    events = []

    def urlopen(req, timeout=None):
        events.append(("http", req.full_url))
        calls.append(req)
        if urlopen_side_effect is not None:
            return urlopen_side_effect(req, timeout)
        if not responses or len(calls) > len(responses):
            raise AssertionError(f"unexpected network call {req.full_url} {query_of(req)[:180]}")
        status, body = responses[len(calls) - 1]
        raw = body if isinstance(body, bytes) else body.encode()
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "error", None, io.BytesIO(raw))
        return ok_response(status, raw)

    def sleep(seconds):
        events.append(("sleep", seconds))

    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.dict(os.environ, env, clear=True))
    stack.enter_context(mock.patch.object(poster.urllib.request, "urlopen", urlopen))
    stack.enter_context(mock.patch("buffer_article_post.time.sleep", sleep))
    if push_articles is not None:
        stack.enter_context(mock.patch("buffer_article_post.push_articles", return_value=push_articles))
    with stack:
        yield calls, events


def run_main(argv, env, responses=None, urlopen_side_effect=None, push_articles=None):
    buf = StringIO()
    err = StringIO()
    with redirect_stdout(buf), redirect_stderr(err), sandbox(
        env,
        responses=responses,
        urlopen_side_effect=urlopen_side_effect,
        push_articles=push_articles,
    ) as (calls, events):
        code = poster.main(argv)
    return code, buf.getvalue(), err.getvalue(), calls, events


def payloads_from(out):
    return [json.loads(line) for line in out.splitlines() if line.startswith("{")]


def assert_hidden(test, text):
    visible = "\n".join(line for line in text.splitlines() if not line.startswith("::add-mask::"))
    test.assertNotIn(KEY, visible)


class TextTests(unittest.TestCase):
    def test_facebook_text_is_headline_lead_and_url(self):
        raw = article(
            "WSJ says SpaceX and Tesla near a merger",
            "The Wall Street Journal reported a combination. A second sentence stays. A third stays out.",
            WSJ_SLUG,
        )
        text = poster.facebook_text(raw)
        lines = text.split("\n")
        self.assertEqual(lines[0], "WSJ says SpaceX and Tesla near a merger")
        self.assertEqual(lines[2], "The Wall Street Journal reported a combination. A second sentence stays.")
        self.assertNotIn("third stays", text.lower())
        self.assertEqual(lines[-1], f"https://trendingtesla.com/{WSJ_SLUG}/")
        self.assertNotIn("Full story", text)
        self.assertNotIn("#", text)

    def test_instagram_caption_ends_at_the_site(self):
        raw = article(
            "Tesla sets December 10 for Cybercab in Miami",
            "The account posted a date. The clip passed 800,000 views. A third sentence stays out.",
            CYBER_SLUG,
        )
        text = poster.instagram_text(raw)
        self.assertTrue(text.startswith("Tesla sets December 10 for Cybercab in Miami\n\n"))
        self.assertIn("The account posted a date. The clip passed 800,000 views.", text)
        self.assertNotIn("third sentence", text)
        self.assertEqual(text.strip().splitlines()[-1], "Full story at trendingtesla.com")
        self.assertNotIn(f"https://trendingtesla.com/{CYBER_SLUG}/", text)
        self.assertNotIn("#", text)

    def test_one_sentence_lead_is_kept(self):
        raw = article("Tesla opens a new site", "The site is in Texas.")
        self.assertIn("The site is in Texas.", poster.facebook_text(raw))
        self.assertIn("The site is in Texas.", poster.instagram_text(raw))

    def test_abbreviations_and_decimals_stay_in_the_first_sentence(self):
        lead = poster.lead_text(article(
            "A title",
            "U.S. drivers get FSD V15.2 later. The second sentence is the rest.",
        ))
        self.assertEqual(lead, "U.S. drivers get FSD V15.2 later. The second sentence is the rest.")

    def test_author_and_ai_label_are_not_added(self):
        raw = article("Tesla opens a new site", "The site is in Texas.")
        raw["author"] = "Ada Lovelace"
        raw["en"]["author"] = "Ada Lovelace"
        raw["credit"] = {"author": "Ada Lovelace"}
        for text in (poster.facebook_text(raw), poster.instagram_text(raw)):
            self.assertNotIn("Ada Lovelace", text)
            self.assertNotIn("AI-generated", text)
            self.assertNotIn("AI image", text.lower())
            self.assertNotIn("byline", text.lower())

    def test_dutch_copy_is_not_used(self):
        raw = article("English headline", "English lead.")
        raw["nl"] = {"title": "Nederlandse kop", "description": "Nederlandse tekst."}
        text = poster.facebook_text(raw) + poster.instagram_text(raw)
        self.assertIn("English headline", text)
        self.assertNotIn("Nederlandse", text)

    def test_image_url_is_the_english_og_card(self):
        raw = article("Tesla opens a new site", "The site is in Texas.", "tesla-opens-a-new-site")
        raw["image"] = "lib/cybercab-doors-open.jpg"
        self.assertEqual(
            poster.image_url(raw),
            "https://trendingtesla.com/img/tesla-opens-a-new-site-en.jpg",
        )
        raw["og_image"] = "/img/custom-card.jpg"
        self.assertEqual(poster.image_url(raw), "https://trendingtesla.com/img/custom-card.jpg")
        raw["og_image"] = "https://trendingtesla.com/img/absolute-card.jpg"
        self.assertEqual(poster.image_url(raw), "https://trendingtesla.com/img/absolute-card.jpg")

    def test_overlong_instagram_caption_drops_the_lead_and_keeps_the_title(self):
        title = "Tesla opens a new site"
        text = poster.instagram_text(article(title, "word " * 800, "long-lead"))
        self.assertEqual(text, title + "\n\nFull story at trendingtesla.com")
        self.assertNotIn("word", text)
        self.assertLessEqual(len(text), poster.IG_LIMIT)
        self.assertNotIn("…", text)
        self.assertNotIn("...", text)

    def test_title_over_the_instagram_limit_is_rejected(self):
        with self.assertRaises(ValueError):
            poster.instagram_text(article("T" * 2300, "Short lead.", "huge"))


class PayloadTests(unittest.TestCase):
    def cyber(self):
        path = ROOT / "content" / "articles" / "2026-12-02-tesla-sets-december-10-for-cybercab-in-miami.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def test_facebook_is_a_link_card_with_the_live_image(self):
        raw = self.cyber()
        inp = poster.build_input(raw, "facebook", "fb1", "automatic", "shareNow")
        self.assertEqual(inp["assets"], [])
        self.assertEqual(inp["schedulingType"], "automatic")
        self.assertEqual(inp["mode"], "shareNow")
        self.assertEqual(inp["channelId"], "fb1")
        meta = inp["metadata"]["facebook"]
        self.assertEqual(meta["type"], "post")
        self.assertEqual(set(meta), {"type", "linkAttachment"})
        link = meta["linkAttachment"]
        self.assertEqual(link["url"], f"https://trendingtesla.com/{raw['slug']}/")
        self.assertEqual(link["title"], raw["en"]["title"])
        self.assertEqual(link["description"], poster.lead_text(raw))
        self.assertEqual(
            link["thumbnail"]["url"],
            f"https://trendingtesla.com/img/{raw['slug']}-en.jpg",
        )
        blob = json.dumps(inp)
        self.assertNotIn("isAiGenerated", blob)
        self.assertNotIn("shouldShareToFeed", blob)
        self.assertNotIn("AI-generated", blob)
        self.assertNotIn('"image"', blob)

    def test_instagram_is_a_feed_photo(self):
        raw = self.cyber()
        image = f"https://trendingtesla.com/img/{raw['slug']}-en.jpg"
        inp = poster.build_input(raw, "instagram", "ig1", "automatic", "shareNow")
        self.assertEqual(inp["assets"], [{"image": {"url": image}}])
        self.assertEqual(inp["metadata"], {"instagram": {"type": "post", "shouldShareToFeed": True}})
        self.assertNotIn("linkAttachment", inp["metadata"]["instagram"])
        self.assertNotIn("isAiGenerated", json.dumps(inp))
        self.assertNotIn("AI-generated", inp["text"])
        self.assertTrue(inp["text"].endswith("Full story at trendingtesla.com"))
        self.assertNotIn(f"https://trendingtesla.com/{raw['slug']}/", inp["text"])
        query = poster.mutation(inp)
        self.assertIn("type: post", query)
        self.assertIn("shouldShareToFeed: true", query)
        self.assertIn("schedulingType: automatic", query)
        self.assertIn("mode: shareNow", query)
        self.assertIn(image, query)
        self.assertNotIn("isAiGenerated", query)
        self.assertNotIn("linkAttachment", query)
        self.assertNotIn("assets.images", query)

    def test_facebook_mutation_quotes_text_and_leaves_enums_bare(self):
        raw = article('He said "go" now', "The line is short and complete.", "quoted-title")
        query = poster.mutation(poster.build_input(raw, "facebook", "fb1", "automatic", "shareNow"))
        self.assertIn("type: post", query)
        self.assertIn("schedulingType: automatic", query)
        self.assertIn("mode: shareNow", query)
        self.assertIn("assets: []", query)
        self.assertIn('\\"go\\"', query)
        self.assertIn("https://trendingtesla.com/quoted-title/", query)
        self.assertNotIn("isAiGenerated", query)
        self.assertNotIn("shouldShareToFeed", query)

    def test_notification_channels_use_notification_scheduling(self):
        self.assertEqual(poster.scheduling_for({"service": "facebook", "type": "page"}), "automatic")
        self.assertEqual(poster.scheduling_for({"service": "instagram", "type": "business"}), "automatic")
        self.assertEqual(poster.scheduling_for({"service": "facebook", "type": "group"}), "notification")
        self.assertEqual(poster.scheduling_for({"service": "instagram", "type": "profile"}), "notification")
        raw = article("Tesla opens a new site", "The site is in Texas.", "new-site")
        inp = poster.build_input(raw, "instagram", "ig1", "notification", "customScheduled", "2026-12-02T12:03:00.000Z")
        self.assertEqual(inp["schedulingType"], "notification")
        self.assertEqual(inp["mode"], "customScheduled")
        self.assertEqual(inp["dueAt"], "2026-12-02T12:03:00.000Z")

    def test_services_parser(self):
        self.assertEqual(poster.parse_services(""), ["facebook", "instagram"])
        self.assertEqual(poster.parse_services("Instagram, Facebook"), ["instagram", "facebook"])
        buf = StringIO()
        with redirect_stdout(buf):
            self.assertEqual(poster.parse_services("tiktok, facebook"), ["facebook"])
        self.assertIn("ignoring unsupported Buffer service tiktok", buf.getvalue())


class RealArticleTests(unittest.TestCase):
    def articles(self):
        folder = ROOT / "content" / "articles"
        return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*.json"))]

    def test_every_article_has_a_facebook_card_and_an_instagram_photo(self):
        seen = 0
        for raw in self.articles():
            facebook = poster.build_input(raw, "facebook", "fb", "automatic", "shareNow")
            instagram = poster.build_input(raw, "instagram", "ig", "automatic", "shareNow")
            title = raw["en"]["title"].strip()
            url = f"https://trendingtesla.com/{raw['slug']}/"
            image = poster.image_url(raw)
            self.assertEqual(facebook["text"].split("\n", 1)[0], title, raw["slug"])
            self.assertEqual(facebook["text"].strip().splitlines()[-1], url, raw["slug"])
            self.assertEqual(facebook["assets"], [], raw["slug"])
            self.assertEqual(facebook["metadata"]["facebook"]["linkAttachment"]["url"], url)
            self.assertEqual(facebook["metadata"]["facebook"]["linkAttachment"]["thumbnail"]["url"], image)
            self.assertEqual(instagram["text"].split("\n", 1)[0], title, raw["slug"])
            self.assertEqual(instagram["text"].strip().splitlines()[-1], "Full story at trendingtesla.com")
            self.assertEqual(instagram["assets"], [{"image": {"url": image}}])
            self.assertEqual(instagram["metadata"]["instagram"]["type"], "post")
            self.assertTrue(instagram["metadata"]["instagram"]["shouldShareToFeed"])
            self.assertNotIn("isAiGenerated", json.dumps(facebook) + json.dumps(instagram))
            self.assertLessEqual(len(facebook["text"]), poster.FB_LIMIT, raw["slug"])
            self.assertLessEqual(len(instagram["text"]), poster.IG_LIMIT, raw["slug"])
            self.assertNotIn(url, instagram["text"])
            seen += 1
        self.assertGreater(seen, 300)

    def test_recent_articles_dry_run_is_offline(self):
        recent = sorted((ROOT / "content" / "articles").glob("*.json"))[-8:]
        self.assertGreaterEqual(len(recent), 8)
        for path in recent:
            raw = json.loads(path.read_text(encoding="utf-8"))
            code, out, err, calls, events = run_main(
                ["--slug", raw["slug"], "--dry-run"],
                {"BUFFER_POST_WAIT": "240"},
            )
            self.assertEqual(code, 0, raw["slug"] + out + err)
            self.assertEqual(calls, [])
            self.assertEqual(events, [])
            self.assertIn(raw["en"]["title"], out)
            self.assertIn("::warning::BUFFER_API_KEY missing", out)
            bodies = payloads_from(out)
            self.assertEqual(len(bodies), 2, raw["slug"])
            self.assertEqual(bodies[0]["metadata"]["facebook"]["type"], "post")
            self.assertEqual(bodies[0]["assets"], [])
            self.assertEqual(bodies[1]["metadata"]["instagram"]["type"], "post")
            self.assertEqual(bodies[1]["assets"][0]["image"]["url"], f"https://trendingtesla.com/img/{raw['slug']}-en.jpg")
            self.assertTrue(bodies[1]["text"].endswith("Full story at trendingtesla.com"))
            self.assertEqual(err, "")


class NetworkTests(unittest.TestCase):
    def live(self, argv=None, env=None, responses=None, **kwargs):
        return run_main(argv if argv is not None else ["--slug", CYBER_SLUG], env or sample_env(), responses, **kwargs)

    def test_posts_facebook_then_instagram(self):
        code, out, err, calls, events = self.live(responses=[
            organizations(), page_and_business(), created("fbpost"), created("igpost"),
        ])
        self.assertEqual(code, 0, out + err)
        self.assertEqual([event[0] for event in events], ["http", "http", "http", "http"])
        self.assertTrue(all(call.full_url == poster.API for call in calls))
        self.assertTrue(all(call.get_header("Authorization") == f"Bearer {KEY}" for call in calls))
        self.assertNotIn(KEY, calls[2].data.decode())
        self.assertIn("account { organizations", query_of(calls[0]))
        self.assertIn("channels(input:", query_of(calls[1]))
        facebook = query_of(calls[2])
        instagram = query_of(calls[3])
        self.assertIn("linkAttachment", facebook)
        self.assertIn("assets: []", facebook)
        self.assertIn("type: post", facebook)
        self.assertIn(f"https://trendingtesla.com/img/{CYBER_SLUG}-en.jpg", facebook)
        self.assertIn("image:", instagram)
        self.assertIn("shouldShareToFeed: true", instagram)
        self.assertNotIn("linkAttachment", instagram)
        self.assertNotIn("isAiGenerated", facebook + instagram)
        self.assertIn("::notice::facebook via Buffer (TrendingTesla): post fbpost", out)
        self.assertIn("::notice::instagram via Buffer (trendingtesla): post igpost", out)
        self.assertIn("facebook posted fbpost", out)
        self.assertIn("instagram posted igpost", out)
        assert_hidden(self, out + err)

    def test_facebook_failure_still_posts_instagram(self):
        code, out, err, calls, events = self.live(responses=[
            organizations(),
            page_and_business(),
            rejected("facebook rejected this card"),
            rejected("facebook rejected the scheduled card"),
            created("igpost"),
        ])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(calls), 5)
        self.assertIn("linkAttachment", query_of(calls[2]))
        self.assertIn("mode: shareNow", query_of(calls[2]))
        self.assertIn("mode: customScheduled", query_of(calls[3]))
        self.assertIn("dueAt:", query_of(calls[3]))
        self.assertIn("image:", query_of(calls[4]))
        self.assertIn("::error::facebook post for", out)
        self.assertIn("facebook rejected the scheduled card", out)
        self.assertIn("::notice::instagram via Buffer (trendingtesla): post igpost", out)
        self.assertIn("facebook failed, instagram posted igpost", out)
        self.assertEqual([event[0] for event in events], ["http"] * 5)

    def test_instagram_failure_still_posts_facebook(self):
        code, out, err, calls, _events = self.live(responses=[
            organizations(),
            page_and_business(),
            created("fbpost"),
            (500, json.dumps({"errors": [{"message": f"boom {KEY}"}]})),
            (500, f"still down {KEY}"),
        ])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(calls), 5)
        self.assertIn("::notice::facebook via Buffer (TrendingTesla): post fbpost", out)
        self.assertIn("::error::instagram post for", out)
        self.assertIn("[redacted]", out)
        self.assertIn("facebook posted fbpost, instagram failed", out)
        assert_hidden(self, out + err)

    def test_missing_instagram_channel_still_posts_facebook(self):
        code, out, err, calls, _events = self.live(responses=[
            organizations(),
            channels_response(channel("facebook", "fb1", "TrendingTesla", "page")),
            created("fbpost"),
        ])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(calls), 3)
        self.assertIn("post fbpost", out)
        self.assertIn("::error::instagram post for", out)
        self.assertIn("no instagram channel connected in Buffer", out)

    def test_locked_channel_is_skipped(self):
        code, out, err, calls, _events = self.live(responses=[
            organizations(),
            channels_response(
                channel("facebook", "fb1", "Old page", "page", locked=True),
                channel("instagram", "ig1", "trendingtesla", "business"),
            ),
            created("igpost"),
        ])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(calls), 3)
        self.assertIn("locked or disconnected", out)
        self.assertIn("no facebook channel connected", out)
        self.assertIn("post igpost", out)
        assert_hidden(self, out + err)

    def test_channels_query_failure_posts_nothing(self):
        code, out, err, calls, _events = self.live(responses=[
            (401, json.dumps({"errors": [{"message": f"bad key {KEY}"}]})),
        ])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(calls), 1)
        self.assertIn("::error::Buffer channels query failed", out)
        self.assertIn("[redacted]", out)
        self.assertNotIn("createPost", query_of(calls[0]))
        assert_hidden(self, out + err)

    def test_push_waits_then_reuses_the_channel_list(self):
        articles = [
            article("First title is here", "The first lead is a full sentence.", "one-slug"),
            article("Second title is here", "The second lead is a full sentence.", "two-slug"),
        ]
        code, out, err, calls, events = run_main(
            [],
            sample_env(GITHUB_EVENT_NAME="push", BUFFER_POST_WAIT="240"),
            [
                organizations(),
                page_and_business(),
                created("fb-1"),
                created("ig-1"),
                created("fb-2"),
                created("ig-2"),
            ],
            push_articles=articles,
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(events[0], ("sleep", 240))
        self.assertEqual([event[0] for event in events], ["sleep"] + ["http"] * 6)
        self.assertEqual(query_of(calls[0]).count("organizations"), 1)
        self.assertIn("channels(input:", query_of(calls[1]))
        self.assertEqual(json.loads(calls[2].data.decode())["query"].count("createPost"), 1)
        self.assertIn("First title is here", query_of(calls[2]))
        self.assertIn("Second title is here", query_of(calls[4]))
        self.assertIn("::notice::Waiting 240s", out)
        self.assertLess(out.index("Waiting 240s"), out.index("post fb-1"))
        self.assertLess(out.index("post fb-1"), out.index("post ig-1"))
        self.assertLess(out.index("post ig-1"), out.index("post fb-2"))

    def test_group_and_profile_schedule_a_notification(self):
        code, out, err, calls, _events = self.live(responses=[
            organizations(),
            channels_response(
                channel("facebook", "fb1", "Readers", "group"),
                channel("instagram", "ig1", "personal", "profile"),
            ),
            created("fbpost"),
            created("igpost"),
        ])
        self.assertEqual(code, 0, out + err)
        self.assertIn("schedulingType: notification", query_of(calls[2]))
        self.assertIn("schedulingType: notification", query_of(calls[3]))
        self.assertIn("mode: shareNow", query_of(calls[2]))
        self.assertIn("post fbpost", out)
        self.assertIn("post igpost", out)

    def test_share_now_http_error_retries_once_then_moves_on(self):
        code, out, err, calls, _events = self.live(
            env=sample_env(GITHUB_ACTIONS="true"),
            responses=[
                organizations(),
                page_and_business(),
                (500, f"facebook down {KEY}"),
                created("fbpost"),
                created("igpost"),
            ],
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("mode: customScheduled", query_of(calls[3]))
        self.assertIn("::notice::facebook via Buffer (TrendingTesla): post fbpost for", out)
        self.assertIn("(customScheduled)", out)
        self.assertIn(f"::add-mask::{KEY}", out)
        assert_hidden(self, out + err)

    def test_missing_key_exits_zero_without_a_request(self):
        for value in ("", "   ", "\n"):
            code, out, err, calls, events = self.live(env={"BUFFER_POST_WAIT": "240", "BUFFER_API_KEY": value})
            self.assertEqual(code, 0, repr(value) + out + err)
            self.assertEqual(calls, [])
            self.assertEqual(events, [])
            self.assertIn("::warning::BUFFER_API_KEY missing, skipping Buffer article posts", out)
            self.assertNotIn("::error::", out)

    def test_dry_run_with_a_key_stays_offline(self):
        code, out, err, calls, events = self.live(
            ["--slug", CYBER_SLUG, "--dry-run"],
            sample_env(BUFFER_POST_WAIT="240", GITHUB_ACTIONS="true"),
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(events, [])
        self.assertNotIn("::add-mask::", out)
        self.assertNotIn("::warning::", out)
        bodies = payloads_from(out)
        self.assertEqual(bodies[0]["channelId"], "(connected channel)")
        self.assertEqual(bodies[0]["assets"], [])
        self.assertEqual(bodies[1]["metadata"]["instagram"]["shouldShareToFeed"], True)
        self.assertIn(f"POST {poster.API}", out)

    def test_workflow_inputs(self):
        code, out, err, calls, events = run_main(
            [],
            sample_env(INPUT_SLUG=CYBER_SLUG, INPUT_DRY_RUN="true", INPUT_SERVICES="instagram"),
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(events, [])
        bodies = payloads_from(out)
        self.assertEqual(len(bodies), 1)
        self.assertIn("instagram", bodies[0]["metadata"])

    def test_false_flags_post(self):
        code, out, err, calls, _events = run_main(
            [],
            sample_env(
                INPUT_SLUG=CYBER_SLUG,
                INPUT_DRY_RUN="false",
                INPUT_CHECK_CHANNELS="false",
                INPUT_SERVICES="facebook",
            ),
            [organizations(), channels_response(channel("facebook", "fb1", "TrendingTesla", "page")), created("fbpost")],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(calls), 3)
        self.assertIn("post fbpost", out)
        self.assertNotIn("instagram", query_of(calls[2]))

    def test_check_channels_lists_and_does_not_post(self):
        code, out, err, calls, events = run_main(
            ["--check-channels"],
            sample_env(INPUT_SLUG=CYBER_SLUG),
            [organizations(), page_and_business()],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("createPost", query_of(calls[0]) + query_of(calls[1]))
        self.assertEqual([event[0] for event in events], ["http", "http"])
        self.assertIn("does not post", out)
        self.assertIn("facebook: TrendingTesla id=fb1 type=page org=TrendingTesla", out)
        self.assertIn("instagram: trendingtesla id=ig1 type=business org=TrendingTesla", out)
        self.assertIn("::notice::Buffer auth OK: 1 facebook, 1 instagram", out)
        assert_hidden(self, out + err)

    def test_check_channels_warns_when_a_service_is_missing(self):
        code, out, err, calls, _events = run_main(
            ["--check-channels"],
            sample_env(),
            [organizations(), channels_response(channel("facebook", "fb1", "TrendingTesla", "page"))],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(calls), 2)
        self.assertIn("::warning::no instagram channel connected in Buffer", out)
        self.assertIn("Buffer auth OK: 1 facebook, 0 instagram", out)

    def test_check_channels_dry_run_is_offline(self):
        code, out, err, calls, events = run_main(
            [],
            sample_env(INPUT_CHECK_CHANNELS="true", INPUT_DRY_RUN="true", INPUT_SLUG=CYBER_SLUG),
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(events, [])
        self.assertIn("post nothing", out)
        self.assertIn(poster.API, out)
        self.assertNotIn("::warning::", out)

    def test_check_channels_missing_key_exits_zero(self):
        code, out, err, calls, events = run_main(["--check-channels"], {"BUFFER_POST_WAIT": "0"})
        self.assertEqual(code, 0, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(events, [])
        self.assertIn("::warning::BUFFER_API_KEY missing, cannot list Buffer channels", out)

    def test_check_channels_auth_error(self):
        def urlopen(req, timeout=None):
            raise urllib.error.URLError(f"timed out {KEY}")

        code, out, err, calls, _events = run_main(
            ["--check-channels"],
            sample_env(),
            urlopen_side_effect=urlopen,
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(calls), 1)
        self.assertIn("::error::Buffer auth failed", out)
        self.assertIn("[redacted]", out)
        self.assertIn("timed out", out)
        assert_hidden(self, out + err)

    def test_unknown_service_with_nothing_left_exits_one(self):
        code, out, err, calls, events = run_main(["--slug", CYBER_SLUG], sample_env(INPUT_SERVICES="tiktok"))
        self.assertEqual(code, 1, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(events, [])
        self.assertIn("ignoring unsupported Buffer service tiktok", out)
        self.assertIn("::error::No supported Buffer service", out)

    def test_dispatch_without_slug_posts_nothing(self):
        code, out, err, calls, events = run_main([], sample_env(GITHUB_EVENT_NAME="workflow_dispatch"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(events, [])
        self.assertIn("nothing to post", out)

    def test_unknown_slug_exits_one(self):
        code, out, err, calls, events = run_main(["--slug", "not-a-real-article"], sample_env())
        self.assertEqual(code, 1, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(events, [])
        self.assertIn("::error::No article with slug not-a-real-article", out)

    def test_push_with_no_new_articles_does_not_wait(self):
        code, out, err, calls, events = run_main(
            [],
            sample_env(GITHUB_EVENT_NAME="push", BUFFER_POST_WAIT="240"),
            push_articles=[],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(events, [])
        self.assertIn("No newly added articles", out)

    def test_transport_error_on_instagram_is_reported_after_facebook(self):
        def urlopen(req, timeout=None):
            if "channels" in query_of(req) or "organizations" in query_of(req):
                body = organizations()[1] if "organizations" in query_of(req) else page_and_business()[1]
                return ok_response(200, body)
            if "linkAttachment" in query_of(req):
                return ok_response(200, created("fbpost")[1])
            raise urllib.error.URLError("timed out")

        code, out, err, calls, _events = self.live(urlopen_side_effect=urlopen)
        self.assertEqual(code, 1, out + err)
        self.assertGreaterEqual(len(calls), 4)
        self.assertIn("post fbpost", out)
        self.assertIn("::error::instagram post for", out)
        self.assertIn("timed out", out)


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
        self.git("add", "content/articles/2026-01-01-one.json")
        self.git("commit", "-m", "edit the first article")
        self.head = self.rev()

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, env=self.env)

    def rev(self):
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.root, check=True, capture_output=True, text=True, env=self.env,
        ).stdout.strip()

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
        added = poster.added_article_files(self.root, self.base, self.head, [])
        self.assertEqual(added, ["content/articles/2026-01-02-two.json"])


class WorkflowTests(unittest.TestCase):
    def test_workflow_posts_on_main_and_ignores_the_video_pause(self):
        text = (ROOT / ".github" / "workflows" / "buffer-article-post.yml").read_text(encoding="utf-8")
        self.assertIn("branches: [main]", text)
        self.assertIn('paths: ["content/articles/**"]', text)
        self.assertIn("secrets.BUFFER_API_KEY", text)
        self.assertIn("slug:", text)
        self.assertIn("services:", text)
        self.assertIn('default: "facebook,instagram"', text)
        self.assertIn("dry_run:", text)
        self.assertIn("check_channels:", text)
        self.assertEqual(text.count("default: false"), 2)
        self.assertIn("type: boolean", text)
        self.assertIn("fetch-depth: 0", text)
        self.assertIn("tools/buffer_article_post.py", text)
        self.assertIn("BUFFER_POST_WAIT=240", text)
        self.assertIn('if [ "$GITHUB_EVENT_NAME" = "push" ]', text)
        self.assertIn("https://api.buffer.com", text)
        self.assertLess(text.index("\nconcurrency:\n"), text.index("\njobs:\n"))
        self.assertEqual(text.count("concurrency:"), 1)
        self.assertIn("group: buffer-article-post\n", text)
        self.assertIn("cancel-in-progress: false\n", text)
        self.assertNotIn("hashFiles('ops/videos-paused')", text)
        body = text.replace(
            "# ops/videos-paused stops YouTube and Shorts only. This workflow does not read that file,\n", "")
        self.assertNotIn("ops/videos-paused", body)
        script = (ROOT / "tools" / "buffer_article_post.py").read_text(encoding="utf-8")
        code = script.split('"""', 2)[-1]
        self.assertIn("--diff-filter=A", code)
        self.assertIn("x_post.added_article_files", code)
        self.assertNotIn("videos-paused", code)
        self.assertNotIn("social-log", script)
        self.assertNotIn("isAiGenerated", code)
        self.assertIn("https://api.buffer.com", script)
        self.assertEqual(poster.API, "https://api.buffer.com")
        self.assertIn("shouldShareToFeed", code)
        self.assertIn("linkAttachment", code)


if __name__ == "__main__":
    unittest.main()
