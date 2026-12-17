#!/usr/bin/env python3
"""Tests for tools/x_post.py. Run: python3 tools/test_x_post.py"""
import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import x_post  # noqa: E402

# Sample OAuth 2.0 client credentials. Not a live account.
SAMPLE = {
    "X_CLIENT_ID": "cidSamplePublicId001",
    "X_CLIENT_SECRET": "csec/sample+private002",
    "X_REFRESH_TOKEN": "rfrSampleCurrent003xyz",
    "GH_SECRETS_TOKEN": "ghpSamplePatSecret004xyz",
}
ACCESS = "atkSampleAccess005xyz"
ROTATED = "rfrSampleRotated006xyz"
REPO = "tbeugelink/trendingtesla"
WSJ_SLUG = "wsj-says-spacex-and-tesla-near-a-merger"
OLD_SECRET_NAMES = (
    "X_API_KEY",
    "X_API_SECRET",
    "X_ACCESS_TOKEN",
    "X_ACCESS_TOKEN_SECRET",
)


def article(title, description, slug="sample-slug"):
    return {"slug": slug, "en": {"title": title, "description": description}}


def sample_env(**extra):
    env = {"X_POST_WAIT": "0", "GITHUB_REPOSITORY": REPO}
    env.update(SAMPLE)
    env.update(extra)
    return env


def token_json(access=ACCESS, refresh=ROTATED, include_refresh=True, scope="tweet.read tweet.write users.read offline.access", include_scope=True):
    data = {
        "token_type": "bearer",
        "expires_in": 7200,
        "access_token": access,
    }
    if include_scope:
        data["scope"] = scope
    if include_refresh:
        data["refresh_token"] = refresh
    return json.dumps(data)


MEDIA_SCOPE = "tweet.read tweet.write users.read offline.access media.write"


def media_created(media_id="777"):
    return (200, json.dumps({
        "data": {"id": str(media_id), "media_key": f"3_{media_id}", "expires_after_secs": 86400},
    }))


def created(tweet_id):
    return (201, json.dumps({"data": {"id": str(tweet_id), "text": "posted"}}))


def users_me(username, user_id="42"):
    return (200, json.dumps({
        "data": {"id": str(user_id), "name": "Trending Tesla", "username": username},
    }))


def ok_response(status, body):
    raw = body if isinstance(body, bytes) else body.encode()
    resp = mock.MagicMock()
    resp.status = status
    resp.read.return_value = raw
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def http_urls(events):
    return [event[1] for event in events if event[0] == "http"]


def api_sequence(events):
    return [event[0] for event in events if event[0] in ("http", "gh")]


@contextlib.contextmanager
def sandbox(env, responses=None, urlopen_side_effect=None, gh_returncode=0, gh_stderr="", gh_exc=None, push_articles=None):
    calls = []
    gh_calls = []
    events = []
    real_run = subprocess.run

    def urlopen(req, timeout=None):
        events.append(("http", req.full_url))
        calls.append(req)
        if urlopen_side_effect is not None:
            return urlopen_side_effect(req, timeout)
        if not responses or len(calls) > len(responses):
            raise AssertionError(f"unexpected network call {req.get_method()} {req.full_url}")
        status, body = responses[len(calls) - 1]
        raw = body if isinstance(body, bytes) else body.encode()
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "error", None, io.BytesIO(raw))
        return ok_response(status, raw)

    def wrapped_run(cmd, **kwargs):
        argv = list(cmd) if isinstance(cmd, (list, tuple)) else [str(cmd)]
        if argv and argv[0] == "gh":
            events.append(("gh", argv))
            gh_calls.append({"argv": argv, "input": kwargs.get("input"), "env": kwargs.get("env"), "kwargs": kwargs})
            if gh_exc is not None:
                raise gh_exc
            return subprocess.CompletedProcess(argv, gh_returncode, "", gh_stderr)
        return real_run(cmd, **kwargs)

    def sleep(seconds):
        events.append(("sleep", seconds))

    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.dict(os.environ, env, clear=True))
    stack.enter_context(mock.patch.object(x_post.urllib.request, "urlopen", urlopen))
    stack.enter_context(mock.patch("x_post.subprocess.run", wrapped_run))
    stack.enter_context(mock.patch("x_post.time.sleep", sleep))
    if push_articles is not None:
        stack.enter_context(mock.patch("x_post.push_articles", return_value=push_articles))
    with stack:
        yield calls, gh_calls, events


def run_main(argv, env, responses=None, urlopen_side_effect=None, gh_returncode=0, gh_stderr="", gh_exc=None, push_articles=None):
    buf = StringIO()
    err = StringIO()
    with redirect_stdout(buf), redirect_stderr(err), sandbox(
        env,
        responses=responses,
        urlopen_side_effect=urlopen_side_effect,
        gh_returncode=gh_returncode,
        gh_stderr=gh_stderr,
        gh_exc=gh_exc,
        push_articles=push_articles,
    ) as (calls, gh_calls, events):
        code = x_post.main(argv)
    return code, buf.getvalue(), err.getvalue(), calls, gh_calls, events


def run_deliver(articles, env, responses=None, **kwargs):
    buf = StringIO()
    err = StringIO()
    with redirect_stdout(buf), redirect_stderr(err), sandbox(env, responses=responses, **kwargs) as (calls, gh_calls, events):
        code = x_post.deliver(articles)
    return code, buf.getvalue(), err.getvalue(), calls, gh_calls, events


def assert_hidden(test, text, extra=()):
    for value in list(SAMPLE.values()) + list(extra):
        if not value:
            continue
        test.assertNotIn(value, text)
        encoded = urllib.parse.quote(value, safe="")
        if encoded != value:
            test.assertNotIn(encoded, text)


def visible_log(text):
    return "\n".join(line for line in text.splitlines() if not line.startswith("::add-mask::"))


def assert_gh_saves_rotated(test, gh, refresh=ROTATED):
    test.assertEqual(len(gh), 1, gh)
    call = gh[0]
    test.assertEqual(call["argv"], ["gh", "secret", "set", "X_REFRESH_TOKEN", "--repo", REPO])
    test.assertEqual(call["input"], refresh)
    test.assertFalse(str(call["input"]).endswith("\n"))
    test.assertNotIn(refresh, call["argv"])
    test.assertNotIn(SAMPLE["GH_SECRETS_TOKEN"], call["argv"])
    test.assertNotIn(SAMPLE["X_CLIENT_SECRET"], call["argv"])
    joined = " ".join(call["argv"])
    test.assertNotIn(refresh, joined)
    env = call["env"]
    test.assertEqual(env["GH_TOKEN"], SAMPLE["GH_SECRETS_TOKEN"])
    test.assertNotIn("GITHUB_TOKEN", env)
    test.assertNotIn(refresh, env.values())
    test.assertNotEqual(env.get("X_REFRESH_TOKEN"), refresh)
    test.assertTrue(call["kwargs"].get("capture_output"))
    test.assertTrue(call["kwargs"].get("text"))
    test.assertEqual(call["kwargs"].get("encoding"), "utf-8")
    test.assertNotEqual(call["kwargs"].get("shell"), True)


def assert_refresh_before_api(test, calls, events, later_url):
    sequence = api_sequence(events)
    test.assertGreaterEqual(len(sequence), 2, events)
    test.assertEqual(sequence[0], "http")
    test.assertEqual(sequence[1], "gh")
    urls = http_urls(events)
    test.assertEqual(urls[0], x_post.TOKEN_URL)
    test.assertNotIn(x_post.TOKEN_URL, urls[1:])
    test.assertEqual(urls[1], later_url)
    test.assertEqual(calls[0].full_url, x_post.TOKEN_URL)
    test.assertNotEqual(calls[0].get_header("Authorization")[:6], "Bearer")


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
        raw = article(
            "WSJ says SpaceX and Tesla near a merger",
            "The Wall Street Journal reported a combination. A second sentence is left out.",
            "wsj-says-spacex-and-tesla-near-a-merger",
        )
        text = x_post.compose_native(raw)
        lines = text.split("\n")
        self.assertEqual(lines[0], "WSJ says SpaceX and Tesla near a merger")
        self.assertEqual(lines[1], "")
        self.assertEqual(lines[2], "The Wall Street Journal reported a combination.")
        self.assertNotIn("second sentence", text.lower())
        self.assertNotIn("http", text.lower())
        self.assertLessEqual(x_post.x_length(text), x_post.LIMIT)
        self.assertNotIn("#", text)
        reply = x_post.compose_reply(raw)
        self.assertEqual(reply, "Full story: https://trendingtesla.com/wsj-says-spacex-and-tesla-near-a-merger/")
        fallback = x_post.compose(raw)
        self.assertEqual(fallback.split("\n")[-1], "https://trendingtesla.com/wsj-says-spacex-and-tesla-near-a-merger/")
        self.assertLessEqual(x_post.x_length(fallback), x_post.LIMIT)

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

    def test_author_field_is_not_added(self):
        raw = article("Tesla opens a new site", "The site is in Texas.")
        raw["author"] = "A Person"
        raw["en"]["author"] = "A Person"
        text = x_post.compose(raw)
        self.assertNotIn("A Person", text)
        self.assertNotIn("byline", text.lower())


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
            native = x_post.compose_native(raw)
            self.assertEqual(native.split("\n", 1)[0], title, raw["slug"])
            self.assertNotIn(url, native, raw["slug"])
            self.assertNotIn("https://", native, raw["slug"])
            self.assertNotIn("http://", native, raw["slug"])
            self.assertLessEqual(x_post.x_length(native), 280, raw["slug"])
            self.assertEqual(x_post.compose_reply(raw), f"Full story: {url}")
            self.assertLessEqual(x_post.x_length(x_post.compose_reply(raw)), 280, raw["slug"])
            if "\n\n" in text[len(title):]:
                lead = text.split("\n\n")[1]
                if lead != url:
                    self.assertIn(lead[-1], ".!?", raw["slug"])
            seen += 1
        self.assertGreater(seen, 300)

    def test_recent_articles_dry_run(self):
        recent = sorted((ROOT / "content/articles").glob("*.json"))[-8:]
        self.assertGreaterEqual(len(recent), 8)
        env = {"X_POST_WAIT": "0"}
        for path in recent:
            raw = json.loads(path.read_text(encoding="utf-8"))
            slug = raw["slug"]
            code, out, err, calls, gh_calls, events = run_main(["--slug", slug, "--dry-run"], env)
            self.assertEqual(code, 0, slug)
            self.assertEqual(calls, [])
            self.assertEqual(gh_calls, [])
            self.assertEqual(events, [])
            self.assertNotIn(x_post.TOKEN_URL, out)
            self.assertIn(raw["en"]["title"], out)
            self.assertIn(f"https://trendingtesla.com/{slug}/", out)
            self.assertIn("POST https://api.x.com/2/tweets", out)
            payloads = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
            self.assertGreaterEqual(len(payloads), 1, slug)
            main = payloads[0]
            self.assertIn(raw["en"]["title"], main["text"])
            self.assertLessEqual(x_post.x_length(main["text"]), 280, slug)
            if "media" in main:
                self.assertNotIn(f"https://trendingtesla.com/{slug}/", main["text"])
                self.assertEqual(payloads[1]["text"], f"Full story: https://trendingtesla.com/{slug}/")
                self.assertEqual(payloads[1]["reply"]["in_reply_to_tweet_id"], "<main>")
            else:
                self.assertIn(f"https://trendingtesla.com/{slug}/", main["text"])
            payload = main
            for name in x_post.SECRET_NAMES:
                self.assertIn(name, out)
            self.assertIn("::warning::Missing X API secret(s):", out)
            self.assertNotIn("…", payload["text"])
            self.assertNotIn("...", payload["text"])
            self.assertEqual(err, "")


class OAuth2Tests(unittest.TestCase):
    def test_basic_authorization_is_client_id_colon_secret(self):
        header = x_post.basic_authorization("id", "sec/ret+")
        self.assertTrue(header.startswith("Basic "))
        self.assertEqual(base64.b64decode(header.split(" ", 1)[1]), b"id:sec/ret+")
        self.assertNotIn("sec/ret+", header)

    def test_media_scope_name_counts_as_media_access(self):
        self.assertTrue(x_post.has_media_write("offline.access tweet.write media users.read tweet.read"))
        self.assertTrue(x_post.has_media_write("tweet.read media.write"))
        self.assertFalse(x_post.has_media_write("tweet.read tweet.write users.read offline.access"))

    def test_refresh_form_encodes_reserved_characters(self):
        form = x_post.refresh_form("abc+def/ghi==")
        decoded = urllib.parse.unquote_plus(form)
        self.assertIn("grant_type=refresh_token", form)
        self.assertIn("refresh_token=abc%2Bdef%2Fghi%3D%3D", form)
        self.assertNotIn("abc+def/ghi==", form)
        self.assertIn("media.write", decoded)
        self.assertIn("offline.access", decoded)
        bare = x_post.refresh_form("abc+def/ghi==", scope="")
        self.assertEqual(bare, "grant_type=refresh_token&refresh_token=abc%2Bdef%2Fghi%3D%3D")

    def test_rejected_media_scope_retries_with_the_previous_scopes(self):
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [
                (400, json.dumps({
                    "error": "invalid_scope",
                    "error_description": "The requested scope is invalid, unknown, or malformed.",
                })),
                (200, token_json()),
                created("55"),
            ],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(http_urls(events)[:2], [x_post.TOKEN_URL, x_post.TOKEN_URL])
        first = urllib.parse.unquote_plus(calls[0].data.decode())
        second = urllib.parse.unquote_plus(calls[1].data.decode())
        self.assertIn("media.write", first)
        self.assertNotIn("media.write", second)
        self.assertIn("offline.access", second)
        self.assertIn("::notice::X refresh rejected media.write", out)
        assert_gh_saves_rotated(self, gh_calls)
        self.assertEqual(calls[2].full_url, x_post.TWEETS_URL)

    def test_public_client_refresh_sends_client_id_without_basic_auth(self):
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [
                (401, json.dumps({"error": "invalid_client", "error_description": "Client authentication failed."})),
                (200, token_json()),
                created("77"),
            ],
        )
        self.assertEqual(code, 0, out + err)
        self.assertTrue((calls[0].get_header("Authorization") or "").startswith("Basic "))
        self.assertNotIn("client_id=", calls[0].data.decode())
        self.assertFalse((calls[1].get_header("Authorization") or "").startswith("Basic "))
        form = urllib.parse.parse_qs(calls[1].data.decode())
        self.assertEqual(form["client_id"], [SAMPLE["X_CLIENT_ID"]])
        self.assertEqual(form["grant_type"], ["refresh_token"])
        self.assertIn("client_id in the form body", out)
        assert_gh_saves_rotated(self, gh_calls)
        self.assertEqual(http_urls(events)[2], x_post.TWEETS_URL)

    def test_invalid_grant_does_not_retry_the_refresh(self):
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [(400, json.dumps({"error": "invalid_grant", "error_description": "token"}))],
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(http_urls(events), [x_post.TOKEN_URL])
        self.assertEqual(gh_calls, [])
        self.assertNotIn("Retrying", out)

    def test_refresh_request_shape_and_bearer_reuse(self):
        refresh = "abc+def/ghi=="
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(X_REFRESH_TOKEN=refresh),
            [(200, token_json()), created("55")],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(x_post.TOKEN_URL, "https://api.x.com/2/oauth2/token")
        req = calls[0]
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.full_url, "https://api.x.com/2/oauth2/token")
        self.assertEqual(req.get_header("Content-type"), "application/x-www-form-urlencoded")
        self.assertEqual(
            req.get_header("Authorization"),
            x_post.basic_authorization(SAMPLE["X_CLIENT_ID"], SAMPLE["X_CLIENT_SECRET"]),
        )
        decoded = base64.b64decode(req.get_header("Authorization").split(" ", 1)[1])
        self.assertEqual(decoded, f"{SAMPLE['X_CLIENT_ID']}:{SAMPLE['X_CLIENT_SECRET']}".encode())
        self.assertEqual(req.data.decode(), x_post.refresh_form(refresh))
        self.assertIn("media.write", urllib.parse.unquote_plus(req.data.decode()))
        self.assertNotIn(SAMPLE["X_CLIENT_ID"], req.data.decode())
        self.assertNotIn(SAMPLE["X_CLIENT_SECRET"], req.data.decode())
        self.assertNotIn(SAMPLE["GH_SECRETS_TOKEN"], req.data.decode())
        self.assertNotIn("Bearer", req.get_header("Authorization"))
        self.assertNotIn("OAuth", req.get_header("Authorization"))
        assert_refresh_before_api(self, calls, events, x_post.TWEETS_URL)
        assert_gh_saves_rotated(self, gh_calls)
        tweet = calls[1]
        self.assertEqual(tweet.get_method(), "POST")
        self.assertEqual(tweet.get_header("Authorization"), f"Bearer {ACCESS}")
        self.assertEqual(tweet.get_header("Content-type"), "application/json")
        self.assertNotIn(refresh, tweet.data.decode())
        self.assertNotIn(ROTATED, tweet.data.decode())
        self.assertNotIn("::add-mask::", out)
        assert_hidden(self, out + err, [ACCESS, ROTATED, refresh])

    def test_rotated_token_is_saved_before_the_tweet(self):
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [(200, token_json()), created("998877")],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(api_sequence(events), ["http", "gh", "http"])
        assert_refresh_before_api(self, calls, events, x_post.TWEETS_URL)
        assert_gh_saves_rotated(self, gh_calls)
        self.assertLess(out.index("Saved rotated X_REFRESH_TOKEN"), out.index("status/998877"))
        self.assertIn("::notice::https://x.com/TrendingTeslaCo/status/998877", out)
        text = x_post.compose(json.loads((ROOT / "content/articles" / "2026-11-30-wsj-says-spacex-and-tesla-near-a-merger.json").read_text(encoding="utf-8")))
        self.assertEqual(json.loads(calls[1].data.decode()), {"text": text})
        self.assertIn(x_post.NO_MEDIA_NOTICE, out)
        self.assertNotIn(x_post.MEDIA_URL, " ".join(http_urls(events)))
        assert_hidden(self, out + err, [ACCESS, ROTATED])

    def test_missing_gh_token_does_not_refresh(self):
        env = sample_env()
        env["GH_SECRETS_TOKEN"] = "  "
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            env,
            gh_exc=AssertionError("gh must not run"),
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(gh_calls, [])
        self.assertEqual(events, [])
        self.assertIn("::warning::Missing X API secret(s): GH_SECRETS_TOKEN. Skipping X.", out)
        self.assertNotIn("X_CLIENT_ID", out)
        self.assertNotIn("X_CLIENT_SECRET", out)
        self.assertNotIn("X_REFRESH_TOKEN", out)
        self.assertNotIn("GITHUB_REPOSITORY", out)
        self.assertNotIn(SAMPLE["X_REFRESH_TOKEN"], out)
        self.assertNotIn("::error::", out)

    def test_each_missing_secret_skips_the_refresh(self):
        for name in x_post.SECRET_NAMES:
            env = sample_env(X_POST_WAIT="240")
            env[name] = " \n "
            code, out, err, calls, gh_calls, events = run_main(["--slug", WSJ_SLUG], env)
            self.assertEqual(code, 0, name + out)
            self.assertEqual(calls, [], name)
            self.assertEqual(gh_calls, [], name)
            self.assertEqual(events, [], name)
            warning = next(line for line in out.splitlines() if line.startswith("::warning::Missing"))
            self.assertIn(name, warning)
            self.assertIn("Skipping X", warning)
            for other in x_post.SECRET_NAMES:
                if other != name:
                    self.assertNotIn(other, warning, name)

    def test_missing_repository_does_not_refresh(self):
        env = sample_env(X_POST_WAIT="240")
        env["GITHUB_REPOSITORY"] = "   "
        code, out, err, calls, gh_calls, events = run_main(["--slug", WSJ_SLUG], env)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(gh_calls, [])
        self.assertEqual(events, [])
        self.assertIn("GITHUB_REPOSITORY", out)
        self.assertIn("Skipping X", out)
        for name in x_post.SECRET_NAMES:
            self.assertNotIn(name, out)

    def test_all_missing_values_are_named(self):
        code, out, _, calls, gh_calls, _ = run_main(["--slug", WSJ_SLUG], {"X_POST_WAIT": "0"})
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        self.assertEqual(gh_calls, [])
        warning = next(line for line in out.splitlines() if line.startswith("::warning::Missing"))
        self.assertIn(
            "X_CLIENT_ID, X_CLIENT_SECRET, X_REFRESH_TOKEN, GH_SECRETS_TOKEN, GITHUB_REPOSITORY",
            warning,
        )
        self.assertIn("Skipping X", warning)

    def test_dry_run_makes_no_http_call_and_does_not_refresh(self):
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG, "--dry-run"],
            sample_env(X_POST_WAIT="240", GITHUB_ACTIONS="true"),
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(gh_calls, [])
        self.assertEqual(events, [])
        self.assertNotIn("::add-mask::", out)
        self.assertNotIn(x_post.TOKEN_URL, out)
        self.assertNotIn("::warning::Missing", out)
        self.assertIn("POST https://api.x.com/2/tweets", out)
        self.assertIn(x_post.MEDIA_URL, out)
        payloads = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
        self.assertGreaterEqual(len(payloads), 1)
        self.assertLessEqual(x_post.x_length(payloads[0]["text"]), 280)
        self.assertNotIn("https://trendingtesla.com/", payloads[0]["text"])
        self.assertIn("media", payloads[0])
        self.assertEqual(payloads[-1]["text"][:12], "Full story: ")
        assert_hidden(self, out + err, [ACCESS, ROTATED])

    def test_dry_run_from_workflow_inputs(self):
        code, out, _, calls, gh_calls, events = run_main(
            [],
            sample_env(INPUT_SLUG=WSJ_SLUG, INPUT_DRY_RUN="true"),
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        self.assertEqual(gh_calls, [])
        self.assertEqual(events, [])
        self.assertTrue(out.strip().splitlines()[-1].startswith('{"text":'))

    def test_check_auth_dry_run_does_not_refresh_without_a_repository(self):
        env = sample_env(INPUT_CHECK_AUTH="true", INPUT_DRY_RUN="true")
        del env["GITHUB_REPOSITORY"]
        code, out, _, calls, gh_calls, events = run_main([], env)
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        self.assertEqual(gh_calls, [])
        self.assertEqual(events, [])
        self.assertIn("GET https://api.x.com/2/users/me", out)
        self.assertIn("post nothing", out)
        self.assertNotIn("::warning::", out)
        self.assertNotIn(x_post.TOKEN_URL, out)

    def test_push_reuses_one_access_token_for_every_new_article(self):
        articles = [
            article("First title is here", "The first lead is a full sentence.", "one-slug"),
            article("Second title is here", "The second lead is a full sentence.", "two-slug"),
        ]
        code, out, err, calls, gh_calls, events = run_main(
            [],
            sample_env(GITHUB_EVENT_NAME="push", X_POST_WAIT="240"),
            [(200, token_json()), created("1"), created("2")],
            push_articles=articles,
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual([event[0] for event in events], ["http", "gh", "sleep", "http", "http"])
        self.assertEqual(events[2], ("sleep", 240))
        self.assertEqual(len(gh_calls), 1)
        assert_gh_saves_rotated(self, gh_calls)
        self.assertEqual(http_urls(events), [x_post.TOKEN_URL, x_post.TWEETS_URL, x_post.TWEETS_URL])
        self.assertEqual(calls[1].get_header("Authorization"), f"Bearer {ACCESS}")
        self.assertEqual(calls[2].get_header("Authorization"), calls[1].get_header("Authorization"))
        self.assertNotIn(ROTATED, calls[1].get_header("Authorization"))
        self.assertNotIn(SAMPLE["X_REFRESH_TOKEN"], calls[1].get_header("Authorization"))
        self.assertEqual(json.loads(calls[1].data.decode())["text"].split("\n", 1)[0], "First title is here")
        self.assertEqual(json.loads(calls[2].data.decode())["text"].split("\n", 1)[0], "Second title is here")
        self.assertIn("::notice::Waiting 240s", out)
        self.assertLess(out.index("Saved rotated X_REFRESH_TOKEN"), out.index("Waiting 240s"))
        self.assertLess(out.index("Waiting 240s"), out.index("status/1"))
        self.assertLess(out.index("status/1"), out.index("status/2"))
        assert_hidden(self, out + err, [ACCESS, ROTATED])

    def test_actions_masks_access_and_refresh_tokens(self):
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(GITHUB_ACTIONS="true"),
            [(200, token_json()), created("7")],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(api_sequence(events), ["http", "gh", "http"])
        masks = [line for line in out.splitlines() if line.startswith("::add-mask::")]
        for secret in (
            SAMPLE["X_CLIENT_SECRET"],
            SAMPLE["X_REFRESH_TOKEN"],
            SAMPLE["GH_SECRETS_TOKEN"],
            ACCESS,
            ROTATED,
        ):
            self.assertIn(f"::add-mask::{secret}", masks)
        self.assertLess(out.index(f"::add-mask::{ROTATED}"), out.index("Saved rotated X_REFRESH_TOKEN"))
        self.assertLess(out.index(f"::add-mask::{ACCESS}"), out.index("Saved rotated X_REFRESH_TOKEN"))
        assert_hidden(self, visible_log(out) + err, [ACCESS, ROTATED])
        assert_gh_saves_rotated(self, gh_calls)

    def test_token_http_error_does_not_save_or_post(self):
        body = json.dumps({
            "error": "invalid_request",
            "error_description": "Value passed for the token was invalid.",
            "refresh_token": "should-not-be-saved-999",
            "access_token": "should-not-be-used-999",
        })
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [(401, body)],
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].full_url, x_post.TOKEN_URL)
        self.assertEqual(gh_calls, [])
        self.assertEqual(api_sequence(events), ["http"])
        self.assertIn("::error::X token HTTP 401", out)
        self.assertIn("invalid", out)
        self.assertNotIn("rotated on X", out)
        self.assertNotIn("should-not-be-saved-999", out + err)
        self.assertNotIn("should-not-be-used-999", out + err)
        assert_hidden(self, out + err)

    def test_token_transport_error_does_not_save(self):
        def urlopen(req, timeout=None):
            raise urllib.error.URLError(f"timed out {SAMPLE['X_CLIENT_SECRET']}")

        code, out, err, calls, gh_calls, _ = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            urlopen_side_effect=urlopen,
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(calls), 1)
        self.assertEqual(gh_calls, [])
        self.assertIn("::error::X token request failed", out)
        self.assertIn("timed out", out)
        self.assertIn("[redacted]", out)
        self.assertNotIn("rotated on X", out)
        assert_hidden(self, out + err)

    def test_secret_save_failure_does_not_post(self):
        stderr = f"HTTP 403: Resource not accessible by integration {ROTATED} {SAMPLE['GH_SECRETS_TOKEN']}"
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(GITHUB_ACTIONS="true"),
            [(200, token_json())],
            gh_returncode=1,
            gh_stderr=stderr,
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(api_sequence(events), ["http", "gh"])
        self.assertEqual(calls[0].full_url, x_post.TOKEN_URL)
        self.assertTrue(all(call.full_url != x_post.TWEETS_URL for call in calls))
        self.assertTrue(all(call.full_url != x_post.USERS_ME_URL for call in calls))
        assert_gh_saves_rotated(self, gh_calls)
        self.assertIn(x_post.REFRESH_SAVE_ERROR, out)
        self.assertIn("::error::", out)
        self.assertNotIn("Saved rotated", out)
        self.assertNotIn("status/", out)
        assert_hidden(self, visible_log(out) + err, [ACCESS, ROTATED])
        self.assertIn(f"::add-mask::{ACCESS}", out)
        self.assertIn(f"::add-mask::{ROTATED}", out)

    def test_missing_gh_binary_after_rotation_exits_one(self):
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [(200, token_json())],
            gh_exc=OSError(f"gh not found {ROTATED}"),
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(gh_calls), 1)
        self.assertEqual(api_sequence(events), ["http", "gh"])
        self.assertIn(x_post.REFRESH_SAVE_ERROR, out)
        self.assertIn("Developer Console", out)
        self.assertNotIn(ROTATED, out + err)
        self.assertNotIn(x_post.TWEETS_URL, " ".join(call.full_url for call in calls))

    def test_no_new_refresh_token_leaves_the_stored_one_and_still_posts(self):
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [(200, token_json(include_refresh=False)), created("3")],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(gh_calls, [])
        self.assertEqual(api_sequence(events), ["http", "http"])
        self.assertIn("did not include a new refresh_token", out)
        self.assertIn("left unchanged", out)
        self.assertEqual(calls[1].get_header("Authorization"), f"Bearer {ACCESS}")
        self.assertIn("::notice::https://x.com/TrendingTeslaCo/status/3", out)

    def test_check_auth_verifies_trending_tesla_after_saving(self):
        for username in ("TrendingTeslaCo", "trendingteslaco", "TRENDINGTESLACO"):
            code, out, err, calls, gh_calls, events = run_main(
                ["--check-auth"],
                sample_env(INPUT_SLUG=WSJ_SLUG),
                [(200, token_json()), users_me(username, "42")],
            )
            self.assertEqual(code, 0, username + out + err)
            self.assertEqual(api_sequence(events), ["http", "gh", "http"])
            assert_refresh_before_api(self, calls, events, x_post.USERS_ME_URL)
            assert_gh_saves_rotated(self, gh_calls)
            me = calls[1]
            self.assertEqual(me.get_method(), "GET")
            self.assertEqual(me.full_url, "https://api.x.com/2/users/me")
            self.assertIsNone(me.data)
            self.assertEqual(me.get_header("Authorization"), f"Bearer {ACCESS}")
            self.assertNotIn(x_post.TWEETS_URL, http_urls(events))
            self.assertIn(f"username: @{username}", out)
            self.assertIn("id: 42", out)
            self.assertIn(f"::notice::X auth OK for @{username}", out)
            self.assertIn("does not post", out)
            self.assertNotIn("POST https://api.x.com/2/tweets", out)
            assert_hidden(self, out + err, [ACCESS, ROTATED])

    def test_check_auth_rejects_a_different_handle_after_saving(self):
        code, out, err, calls, gh_calls, events = run_main(
            ["--check-auth"],
            sample_env(),
            [(200, token_json()), users_me("SomeoneElse", "7")],
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(api_sequence(events), ["http", "gh", "http"])
        assert_gh_saves_rotated(self, gh_calls)
        self.assertEqual(calls[1].full_url, x_post.USERS_ME_URL)
        self.assertIn("username: @SomeoneElse", out)
        self.assertIn("::error::Authenticated as @SomeoneElse (id 7), expected @TrendingTeslaCo", out)
        self.assertNotIn("X auth OK", out)
        assert_hidden(self, out + err, [ACCESS, ROTATED])

    def test_check_auth_respects_expected_username(self):
        env = sample_env(X_EXPECTED_USERNAME="@customname")
        code, out, _, calls, gh_calls, _ = run_main(
            ["--check-auth"],
            env,
            [(200, token_json()), users_me("CustomName", "9")],
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(calls[1].full_url, x_post.USERS_ME_URL)
        self.assertEqual(len(gh_calls), 1)
        self.assertIn("::notice::X auth OK for @CustomName", out)

    def test_check_auth_api_error_happens_after_the_save(self):
        body = json.dumps({"detail": "Unauthorized", "status": 401})
        code, out, err, calls, gh_calls, events = run_main(
            ["--check-auth"],
            sample_env(),
            [(200, token_json()), (401, body)],
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(api_sequence(events), ["http", "gh", "http"])
        self.assertEqual(calls[1].get_method(), "GET")
        self.assertIn("::error::X API HTTP 401", out)
        self.assertIn("Unauthorized", out)
        self.assertIn("Saved rotated X_REFRESH_TOKEN", out)
        assert_hidden(self, out + err, [ACCESS, ROTATED])
        self.assertEqual(len(gh_calls), 1)

    def test_check_auth_missing_secrets_exits_zero(self):
        env = {"X_POST_WAIT": "0", "X_CLIENT_ID": SAMPLE["X_CLIENT_ID"], "GITHUB_REPOSITORY": REPO}
        code, out, _, calls, gh_calls, events = run_main(["--check-auth"], env)
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        self.assertEqual(gh_calls, [])
        self.assertEqual(events, [])
        warning = next(line for line in out.splitlines() if line.startswith("::warning::Missing"))
        self.assertIn("X_CLIENT_SECRET", warning)
        self.assertIn("X_REFRESH_TOKEN", warning)
        self.assertIn("GH_SECRETS_TOKEN", warning)
        self.assertNotIn("X_CLIENT_ID", warning)
        self.assertIn("Cannot check X auth", warning)
        self.assertNotIn("X auth OK", out)

    def test_local_compose_failure_does_not_refresh(self):
        bad = {"slug": "", "en": {"title": ""}}
        code, out, err, calls, gh_calls, events = run_main(
            [],
            sample_env(),
            push_articles=[bad],
        )
        # No slug and not a push: nothing to post, before any refresh.
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        code, out, err, calls, gh_calls, events = run_deliver([bad], sample_env(), [])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(gh_calls, [])
        self.assertEqual(events, [])
        self.assertIn("skip", out)

    def test_overlong_post_does_not_refresh(self):
        raw = article("T" * 300, "A short lead that should be dropped.", "huge-title")
        code, out, err, calls, gh_calls, events = run_deliver([raw], sample_env(), [])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(gh_calls, [])
        self.assertEqual(events, [])
        self.assertIn(">", out)
        self.assertIn("280", out)


class PostingTests(unittest.TestCase):
    def wsj(self):
        path = ROOT / "content/articles" / "2026-11-30-wsj-says-spacex-and-tesla-near-a-merger.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def test_duplicate_403_warns_and_exits_zero(self):
        body = json.dumps({
            "detail": "You are not allowed to create a Tweet with duplicate content.",
            "title": "Forbidden",
            "status": 403,
        })
        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [(200, token_json()), (403, body)],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(api_sequence(events), ["http", "gh", "http"])
        self.assertEqual(calls[1].full_url, x_post.TWEETS_URL)
        self.assertIn("::warning::X API HTTP 403 duplicate content", out)
        self.assertIn(WSJ_SLUG, out)
        self.assertNotIn("::error::", out)
        self.assertNotIn("::notice::https://x.com/", out)
        assert_hidden(self, out + err, [ACCESS, ROTATED])

    def test_duplicate_error_code_187_exits_zero(self):
        body = json.dumps({"errors": [{"code": 187, "message": "already sent"}]})
        code, out, _, calls, gh_calls, _ = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [(200, token_json()), (403, body)],
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(len(gh_calls), 1)
        self.assertEqual(calls[1].get_method(), "POST")
        self.assertIn("duplicate content", out)
        self.assertNotIn("::error::", out)

    def test_other_403_is_a_real_error_and_redacts_secrets(self):
        blob = x_post.basic_authorization(SAMPLE["X_CLIENT_ID"], SAMPLE["X_CLIENT_SECRET"]).split(" ", 1)[1]
        leaked = (
            "Credits depleted\n"
            f"::error::injected {SAMPLE['X_CLIENT_ID']} {SAMPLE['X_CLIENT_SECRET']} "
            f"{urllib.parse.quote(SAMPLE['X_CLIENT_SECRET'], safe='')} "
            f"{SAMPLE['X_REFRESH_TOKEN']} {SAMPLE['GH_SECRETS_TOKEN']} {ACCESS} {ROTATED} {blob}"
        )
        code, out, err, calls, _, _ = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [(200, token_json()), (403, leaked)],
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(calls), 2)
        self.assertIn("::error::X API HTTP 403", out)
        self.assertIn("Credits depleted", out)
        self.assertIn("[redacted]", out)
        self.assertNotIn("\n::error::injected", out)
        self.assertNotIn(blob, out + err)
        assert_hidden(self, out + err, [ACCESS, ROTATED])

    def test_http_500_prints_status_and_body(self):
        code, out, _, calls, gh_calls, _ = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [(200, token_json()), (500, '{"detail":"unavailable"}')],
        )
        self.assertEqual(code, 1, out)
        self.assertEqual(len(gh_calls), 1)
        self.assertEqual(calls[1].full_url, x_post.TWEETS_URL)
        self.assertIn("::error::X API HTTP 500", out)
        self.assertIn("unavailable", out)

    def test_transport_error_on_the_tweet_exits_one_and_redacts(self):
        def urlopen(req, timeout=None):
            if req.full_url == x_post.TOKEN_URL:
                return ok_response(200, token_json())
            raise urllib.error.URLError(f"timed out {ACCESS} {SAMPLE['X_CLIENT_SECRET']}")

        code, out, err, calls, gh_calls, events = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            urlopen_side_effect=urlopen,
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(api_sequence(events), ["http", "gh", "http"])
        self.assertEqual(len(gh_calls), 1)
        self.assertIn("::error::X API request failed", out)
        self.assertIn("timed out", out)
        self.assertIn("[redacted]", out)
        assert_hidden(self, out + err, [ACCESS, ROTATED])

    def test_workflow_false_does_not_count_as_dry_run(self):
        code, out, _, calls, gh_calls, events = run_main(
            [],
            sample_env(INPUT_SLUG=WSJ_SLUG, INPUT_DRY_RUN="false", INPUT_CHECK_AUTH="false"),
            [(200, token_json()), created("4")],
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(api_sequence(events), ["http", "gh", "http"])
        self.assertEqual(len(gh_calls), 1)
        self.assertEqual(calls[1].get_method(), "POST")
        self.assertEqual(calls[1].get_header("Authorization"), f"Bearer {ACCESS}")
        self.assertIn("::notice::https://x.com/TrendingTeslaCo/status/4", out)

    def test_quoted_post_text_is_json(self):
        raw = article('He said "go" now', "The line is short and complete.", "quoted-title")
        code, out, err, calls, gh_calls, events = run_deliver(
            [raw],
            sample_env(),
            [(200, token_json()), created("15")],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(api_sequence(events), ["http", "gh", "http"])
        body = json.loads(calls[1].data.decode())
        self.assertEqual(set(body), {"text"})
        self.assertIn('He said "go" now', body["text"])
        self.assertEqual(calls[1].get_header("Authorization"), f"Bearer {ACCESS}")
        self.assertEqual(len(gh_calls), 1)

    def test_status_url_uses_expected_username(self):
        code, out, _, calls, _, _ = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(X_EXPECTED_USERNAME="CustomName"),
            [(200, token_json()), created("5")],
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(calls[1].get_method(), "POST")
        self.assertIn("::notice::https://x.com/CustomName/status/5", out)

    def test_one_duplicate_and_one_real_error(self):
        articles = [
            article("First title is here", "The first lead is a full sentence.", "one-slug"),
            article("Second title is here", "The second lead is a full sentence.", "two-slug"),
        ]
        code, out, err, calls, gh_calls, events = run_deliver(
            articles,
            sample_env(),
            [
                (200, token_json()),
                (403, '{"detail":"You are not allowed to create a Tweet with duplicate content."}'),
                (500, '{"detail":"boom"}'),
            ],
        )
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(gh_calls), 1)
        self.assertEqual(http_urls(events), [x_post.TOKEN_URL, x_post.TWEETS_URL, x_post.TWEETS_URL])
        self.assertEqual(calls[1].get_header("Authorization"), calls[2].get_header("Authorization"))
        self.assertEqual(calls[1].get_header("Authorization"), f"Bearer {ACCESS}")
        self.assertIn("duplicate content for one-slug", out)
        self.assertIn("::error::X API HTTP 500 for two-slug", out)

    def test_only_duplicates_exit_zero(self):
        articles = [
            article("First title is here", "The first lead is a full sentence.", "one-slug"),
            article("Second title is here", "The second lead is a full sentence.", "two-slug"),
        ]
        code, out, err, calls, gh_calls, events = run_deliver(
            articles,
            sample_env(),
            [
                (200, token_json()),
                (403, '{"errors":[{"code":187,"message":"duplicate"}]}'),
                (403, '{"detail":"duplicate content"}'),
            ],
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(gh_calls), 1)
        self.assertEqual([call.get_method() for call in calls], ["POST", "POST", "POST"])
        self.assertEqual(api_sequence(events), ["http", "gh", "http", "http"])
        self.assertEqual(json.loads(calls[1].data.decode())["text"].split("\n", 1)[0], "First title is here")
        self.assertEqual(json.loads(calls[2].data.decode())["text"].split("\n", 1)[0], "Second title is here")
        self.assertEqual(calls[1].get_header("Authorization"), f"Bearer {ACCESS}")
        self.assertEqual(calls[2].get_header("Authorization"), f"Bearer {ACCESS}")

    def test_dispatch_without_slug_posts_nothing(self):
        code, out, _, calls, gh_calls, events = run_main([], sample_env(GITHUB_EVENT_NAME="workflow_dispatch"))
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        self.assertEqual(gh_calls, [])
        self.assertEqual(events, [])
        self.assertIn("nothing to post", out)

    def test_a_redispatched_push_posts_the_original_articles(self):
        articles = [article("First title is here", "The first lead is a full sentence.", "one-slug")]
        code, out, err, calls, gh_calls, events = run_main(
            [],
            sample_env(GITHUB_EVENT_NAME="workflow_dispatch", BEFORE="abc111", AFTER="def222", X_POST_WAIT="240"),
            [(200, token_json()), created("1")],
            push_articles=articles,
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual([event[0] for event in events], ["http", "gh", "sleep", "http"])
        self.assertLess(out.index("Saved rotated X_REFRESH_TOKEN"), out.index("Waiting 240s"))
        self.assertIn("status/1", out)
        self.assertEqual(len(gh_calls), 1)

    def test_workflow_boolean_strings(self):
        self.assertTrue(x_post.truthy("true"))
        self.assertTrue(x_post.truthy("True"))
        self.assertFalse(x_post.truthy("false"))
        self.assertFalse(x_post.truthy(""))
        self.assertFalse(x_post.truthy(None))

    def test_blank_secrets_are_missing(self):
        env = sample_env()
        env["GH_SECRETS_TOKEN"] = "   "
        env["X_CLIENT_ID"] = "\n"
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(x_post.missing_secrets(), ["X_CLIENT_ID", "GH_SECRETS_TOKEN"])
            self.assertEqual(x_post.missing_for_refresh(), ["X_CLIENT_ID", "GH_SECRETS_TOKEN"])
            self.assertNotIn("GITHUB_REPOSITORY", x_post.missing_secrets())
        env["GITHUB_REPOSITORY"] = " "
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIn("GITHUB_REPOSITORY", x_post.missing_for_refresh())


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


class MediaTests(unittest.TestCase):
    def test_media_write_uploads_the_photo_and_replies_with_the_link(self):
        raw = article("Tesla opens a new site", "The site is in Texas. A second sentence stays out.", "quoted-title")
        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder) / "hero.jpg"
            photo.write_bytes(b"\xff\xd8\xff\xd9")
            with mock.patch("x_post.hero_file", return_value=photo):
                code, out, err, calls, gh_calls, events = run_deliver(
                    [raw],
                    sample_env(),
                    [(200, token_json(scope=MEDIA_SCOPE)), media_created("777"), created("11"), created("12")],
                )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(http_urls(events), [x_post.TOKEN_URL, x_post.MEDIA_URL, x_post.TWEETS_URL, x_post.TWEETS_URL])
        assert_gh_saves_rotated(self, gh_calls)
        upload = calls[1]
        self.assertEqual(upload.get_method(), "POST")
        self.assertEqual(upload.get_header("Authorization"), f"Bearer {ACCESS}")
        self.assertIn("multipart/form-data", upload.get_header("Content-type"))
        self.assertIn(b"tweet_image", upload.data)
        self.assertIn(b"image/jpeg", upload.data)
        self.assertIn(b"\xff\xd8\xff\xd9", upload.data)
        self.assertNotIn(ACCESS.encode(), upload.data)
        main = json.loads(calls[2].data.decode())
        self.assertEqual(main["media"]["media_ids"], ["777"])
        self.assertEqual(main["text"].split("\n", 1)[0], "Tesla opens a new site")
        self.assertNotIn("http", main["text"])
        self.assertIn("The site is in Texas.", main["text"])
        self.assertNotIn("second sentence", main["text"].lower())
        reply = json.loads(calls[3].data.decode())
        self.assertEqual(reply["text"], "Full story: https://trendingtesla.com/quoted-title/")
        self.assertEqual(reply["reply"]["in_reply_to_tweet_id"], "11")
        self.assertIn("::notice::https://x.com/TrendingTeslaCo/status/11", out)
        self.assertIn("::notice::https://x.com/TrendingTeslaCo/status/12", out)
        assert_hidden(self, out + err, [ACCESS, ROTATED])

    def test_refused_upload_falls_back_to_the_linked_post(self):
        raw = article("Tesla opens a new site", "The site is in Texas.", "quoted-title")
        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder) / "hero.jpg"
            photo.write_bytes(b"\xff\xd8\xff\xd9")
            with mock.patch("x_post.hero_file", return_value=photo):
                code, out, err, calls, gh_calls, events = run_deliver(
                    [raw],
                    sample_env(),
                    [
                        (200, token_json(scope=MEDIA_SCOPE)),
                        (403, '{"title":"Forbidden","detail":"Your client app is not configured with the appropriate oauth1 app permissions for this endpoint. media.write"}'),
                        created("44"),
                    ],
                )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(http_urls(events), [x_post.TOKEN_URL, x_post.MEDIA_URL, x_post.TWEETS_URL])
        self.assertIn(x_post.UPLOAD_DENIED_NOTICE, out)
        body = json.loads(calls[2].data.decode())
        self.assertEqual(set(body), {"text"})
        self.assertIn("https://trendingtesla.com/quoted-title/", body["text"])
        self.assertEqual(len(gh_calls), 1)
        assert_hidden(self, out + err, [ACCESS, ROTATED])

    def test_missing_scope_field_tries_the_upload(self):
        raw = article("Tesla opens a new site", "The site is in Texas.", "quoted-title")
        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder) / "hero.jpg"
            photo.write_bytes(b"\xff\xd8\xff\xd9")
            with mock.patch("x_post.hero_file", return_value=photo):
                code, out, err, calls, _gh, events = run_deliver(
                    [raw],
                    sample_env(),
                    [(200, token_json(include_scope=False)), media_created("9"), created("8"), created("9")],
                )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(http_urls(events)[1], x_post.MEDIA_URL)
        self.assertEqual(json.loads(calls[2].data.decode())["media"]["media_ids"], ["9"])
        self.assertNotIn(x_post.NO_MEDIA_NOTICE, out)


class WorkflowTests(unittest.TestCase):
    def test_workflow_posts_on_main_and_ignores_the_video_pause(self):
        text = (ROOT / ".github" / "workflows" / "x-post.yml").read_text(encoding="utf-8")
        self.assertIn("branches: [main]", text)
        self.assertIn('paths: ["content/articles/**"]', text)
        for name in x_post.SECRET_NAMES:
            self.assertIn(f"secrets.{name}", text)
        self.assertIn("GITHUB_REPOSITORY: ${{ github.repository }}", text)
        self.assertNotIn("BUFFER", text)
        self.assertNotIn("list_channels", text)
        self.assertIn("slug:", text)
        self.assertIn("dry_run:", text)
        self.assertIn("check_auth:", text)
        self.assertEqual(text.count("default: false"), 2)
        self.assertIn("type: boolean", text)
        self.assertIn("fetch-depth: 0", text)
        self.assertIn("tools/x_post.py", text)
        self.assertIn("X_POST_WAIT=240", text)
        self.assertIn('if [ "$GITHUB_EVENT_NAME" = "push" ]', text)
        self.assertIn("tools/x_token_guard.py --workflow x-post.yml", text)
        self.assertLess(text.index("x_token_guard.py"), text.index("X_POST_WAIT=240"))
        self.assertLess(text.index("X_POST_WAIT=240"), text.index("python tools/x_post.py"))
        self.assertIn("actions: write", text)
        self.assertIn("https://api.x.com/2/tweets", text)
        self.assertIn("https://api.x.com/2/media/upload", text)
        self.assertIn("media.write", text)
        self.assertIn("https://api.x.com/2/users/me", text)
        self.assertIn("https://api.x.com/2/oauth2/token", text)
        self.assertLess(text.index("\nconcurrency:\n"), text.index("\njobs:\n"))
        self.assertEqual(text.count("concurrency:"), 1)
        self.assertIn("group: x-post-oauth2\n", text)
        self.assertIn("cancel-in-progress: false\n", text)
        self.assertNotIn("x-post-${{", text)
        for name in OLD_SECRET_NAMES:
            self.assertNotIn(name, text)
        self.assertNotIn("hashFiles('ops/videos-paused')", text)
        body = text.replace(
            "# ops/videos-paused stops YouTube and Shorts only. This workflow does not read that file,\n", "")
        self.assertNotIn("ops/videos-paused", body)
        script = (ROOT / "tools" / "x_post.py").read_text(encoding="utf-8")
        script_deliver = script.split("def deliver(", 1)[1].split("\ndef run_check_auth", 1)[0]
        self.assertLess(script_deliver.index("refresh_access_token"), script_deliver.index("wait_for_deploy"))
        script_main = script.split("def main(", 1)[1]
        self.assertNotIn("wait_for_deploy", script_main)
        code = script.split('"""', 2)[-1]
        self.assertIn('"--diff-filter=A"', code)
        self.assertNotIn("videos-paused", code)
        self.assertNotIn("BUFFER", script)
        self.assertNotIn("buffer", script.lower())
        self.assertNotIn("HMAC-SHA1", script)
        self.assertNotIn("oauth_signature", script)
        self.assertNotIn("import hmac", script)
        self.assertIn("https://api.x.com/2/oauth2/token", script)
        self.assertIn("https://api.x.com/2/tweets", script)
        self.assertIn("https://api.x.com/2/media/upload", script)
        self.assertIn("media.write", script)
        self.assertIn("https://api.x.com/2/users/me", script)
        self.assertIn("Bearer", script)
        self.assertIn("grant_type", script)
        self.assertIn("refresh_token", script)
        self.assertIn("X_REFRESH_TOKEN", script)
        self.assertIn("::add-mask::", script)
        self.assertIn("gh", script)
        for name in OLD_SECRET_NAMES:
            self.assertNotIn(name, script)


if __name__ == "__main__":
    unittest.main()
