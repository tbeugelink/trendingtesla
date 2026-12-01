#!/usr/bin/env python3
"""Tests for tools/x_post.py. Run: python3 tools/test_x_post.py"""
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

# Public sample credentials from X's OAuth 1.0a signature walkthrough. Not a live account.
SAMPLE = {
    "X_API_KEY": "xvz1evFS4wEEPTGEFPHBog",
    "X_API_SECRET": "kAcSOqF21Fu85e7zjz7ZN2U4ZRhfV3WpwPAoE3Z7kBw",
    "X_ACCESS_TOKEN": "370773112-GmHxMAgYyLbNEtIKZeRNFsMKPR9EyMZeS9weJAEb",
    "X_ACCESS_TOKEN_SECRET": "LswwdoUaIvS8ltyTt5jkRh4J50vUPVVHtR2YPi5kE",
}
SAMPLE_NONCE = "kYjzVBB8Y0ZFabxSWbWovY3uYSQ2pTgmZeNu2VS4cg"
SAMPLE_TIMESTAMP = 1318622958
# HMAC-SHA1 over POST https://api.x.com/2/tweets with the sample oauth params and no body params.
TWEETS_SIGNATURE = "lr+tV/DKclEvXKVjG6tgaSSLV0k="
USERS_ME_SIGNATURE = "s6npKHEFSxFN4Kn7jGHKfpcDUOI="
WSJ_SLUG = "wsj-says-spacex-and-tesla-near-a-merger"
RFC_BASE = (
    "POST&http%3A%2F%2Fexample.com%2Frequest&a2%3Dr%2520b%26a3%3D2%2520q"
    "%26a3%3Da%26b5%3D%253D%25253D%26c%2540%3D%26c2%3D%26oauth_consumer_key"
    "%3D9djdj82h48djs9d2%26oauth_nonce%3D7d8f3e4a%26oauth_signature_method"
    "%3DHMAC-SHA1%26oauth_timestamp%3D137131201%26oauth_token%3Dkkk9d7dh3k39sjv7"
)
# Errata 2550: the signature printed in RFC 5849 was computed as GET. POST is this value.
RFC_SIGNATURE = "r6/TJjbCOr97/+UU0NsvSne7s5g="
TWITTER_BASE = (
    "POST&https%3A%2F%2Fapi.twitter.com%2F1.1%2Fstatuses%2Fupdate.json"
    "&include_entities%3Dtrue%26oauth_consumer_key%3Dxvz1evFS4wEEPTGEFPHBog"
    "%26oauth_nonce%3DkYjzVBB8Y0ZFabxSWbWovY3uYSQ2pTgmZeNu2VS4cg"
    "%26oauth_signature_method%3DHMAC-SHA1%26oauth_timestamp%3D1318622958"
    "%26oauth_token%3D370773112-GmHxMAgYyLbNEtIKZeRNFsMKPR9EyMZeS9weJAEb"
    "%26oauth_version%3D1.0%26status%3DHello%2520Ladies%2520%252B%2520Gentlemen"
    "%252C%2520a%2520signed%2520OAuth%2520request%2521"
)


def article(title, description, slug="sample-slug"):
    return {"slug": slug, "en": {"title": title, "description": description}}


def sample_env(**extra):
    env = {"X_POST_WAIT": "0"}
    env.update(SAMPLE)
    env.update(extra)
    return env


def header_params(header):
    assert header.startswith("OAuth "), header
    params = {}
    for part in header[len("OAuth "):].split(", "):
        key, value = part.split("=", 1)
        assert value.startswith('"') and value.endswith('"'), part
        params[urllib.parse.unquote(key)] = urllib.parse.unquote(value[1:-1])
    return params


def scripted(responses):
    """responses: list of (status, body). status >= 400 raises HTTPError."""
    calls = []

    def urlopen(req, timeout=None):
        calls.append(req)
        status, body = responses[len(calls) - 1]
        raw = body if isinstance(body, bytes) else body.encode()
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "error", None, io.BytesIO(raw))
        resp = mock.MagicMock()
        resp.status = status
        resp.read.return_value = raw
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    return calls, urlopen


def run_main(argv, env, responses=None, urlopen_side_effect=None, freeze=False):
    calls = []
    if urlopen_side_effect is not None:
        urlopen = urlopen_side_effect
    elif responses is not None:
        calls, urlopen = scripted(responses)
    else:
        def urlopen(req, timeout=None):
            raise AssertionError(f"network call {req.get_method()} {req.full_url}")
    buf = StringIO()
    err = StringIO()
    stack = contextlib.ExitStack()
    stack.enter_context(redirect_stdout(buf))
    stack.enter_context(redirect_stderr(err))
    stack.enter_context(mock.patch.dict(os.environ, env, clear=True))
    stack.enter_context(mock.patch.object(x_post.urllib.request, "urlopen", urlopen))
    if freeze:
        # Nonce and timestamp are chosen before the socket opens, so freeze the whole call.
        stack.enter_context(mock.patch("x_post.time.time", return_value=SAMPLE_TIMESTAMP))
        stack.enter_context(mock.patch("x_post.secrets.token_hex", return_value=SAMPLE_NONCE))
    with stack:
        code = x_post.main(argv)
    return code, buf.getvalue(), err.getvalue(), calls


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
            code, out, err, calls = run_main(["--slug", slug, "--dry-run"], env)
            self.assertEqual(code, 0, slug)
            self.assertEqual(calls, [])
            self.assertIn(raw["en"]["title"], out)
            self.assertIn(f"https://trendingtesla.com/{slug}/", out)
            self.assertIn("POST https://api.x.com/2/tweets", out)
            payload = json.loads(out.strip().splitlines()[-1])
            self.assertEqual(set(payload), {"text"})
            self.assertIn(raw["en"]["title"], payload["text"])
            self.assertIn(f"https://trendingtesla.com/{slug}/", payload["text"])
            self.assertLessEqual(x_post.x_length(payload["text"]), 280, slug)
            for name in x_post.SECRET_NAMES:
                self.assertIn(name, out)
            self.assertIn("::warning::Missing X API secret(s):", out)
            self.assertNotIn("…", payload["text"])
            self.assertNotIn("...", payload["text"])
            self.assertEqual(err, "")


class OAuthTests(unittest.TestCase):
    def test_percent_encoding_is_rfc_3986(self):
        self.assertEqual(x_post.percent_encode("Ladies + Gentlemen"), "Ladies%20%2B%20Gentlemen")
        self.assertEqual(x_post.percent_encode("!*'()"), "%21%2A%27%28%29")
        self.assertEqual(x_post.percent_encode("~._-"), "~._-")
        self.assertEqual(x_post.percent_encode("a/b"), "a%2Fb")
        self.assertEqual(x_post.percent_encode("é"), "%C3%A9")

    def test_base_string_uri_drops_default_ports_and_query(self):
        self.assertEqual(x_post.base_string_uri("HTTPS://API.X.COM:443/2/tweets"), "https://api.x.com/2/tweets")
        self.assertEqual(x_post.base_string_uri("http://EXAMPLE.COM:80/r%20v/X?id=123"), "http://example.com/r%20v/X")
        self.assertEqual(x_post.base_string_uri("https://www.example.net:8080/?q=1"), "https://www.example.net:8080/")

    def test_signing_key_encodes_secrets_and_keeps_the_ampersand(self):
        self.assertEqual(x_post.signing_key("j49sk3j29djd", "dh893hdasih9"), "j49sk3j29djd&dh893hdasih9")
        self.assertEqual(x_post.signing_key("j49sk3j29djd", ""), "j49sk3j29djd&")
        self.assertEqual(x_post.signing_key("a b", "c/d"), "a%20b&c%2Fd")

    def test_rfc_5849_signature_base_string_and_hmac(self):
        url = "http://example.com/request?b5=%3D%253D&a3=a&c%40=&a2=r%20b"
        params = [
            ("c2", ""),
            ("a3", "2 q"),
            ("oauth_consumer_key", "9djdj82h48djs9d2"),
            ("oauth_token", "kkk9d7dh3k39sjv7"),
            ("oauth_signature_method", "HMAC-SHA1"),
            ("oauth_timestamp", "137131201"),
            ("oauth_nonce", "7d8f3e4a"),
        ]
        base = x_post.signature_base_string("POST", url, params)
        self.assertEqual(base, RFC_BASE)
        self.assertEqual(x_post.hmac_sha1_signature(base, "j49sk3j29djd", "dh893hdasih9"), RFC_SIGNATURE)
        header = x_post.authorization_header({
            "oauth_consumer_key": "9djdj82h48djs9d2",
            "oauth_token": "kkk9d7dh3k39sjv7",
            "oauth_signature_method": "HMAC-SHA1",
            "oauth_timestamp": "137131201",
            "oauth_nonce": "7d8f3e4a",
            "oauth_signature": RFC_SIGNATURE,
        })
        self.assertIn('oauth_signature="r6%2FTJjbCOr97%2F%2BUU0NsvSne7s5g%3D"', header)
        self.assertNotIn(RFC_SIGNATURE, header)
        self.assertTrue(header.startswith("OAuth "))

    def test_twitter_signature_walkthrough(self):
        url = "https://api.twitter.com/1.1/statuses/update.json?include_entities=true"
        params = [
            ("status", "Hello Ladies + Gentlemen, a signed OAuth request!"),
            ("oauth_consumer_key", SAMPLE["X_API_KEY"]),
            ("oauth_nonce", SAMPLE_NONCE),
            ("oauth_signature_method", "HMAC-SHA1"),
            ("oauth_timestamp", "1318622958"),
            ("oauth_token", SAMPLE["X_ACCESS_TOKEN"]),
            ("oauth_version", "1.0"),
        ]
        base = x_post.signature_base_string("POST", url, params)
        self.assertEqual(base, TWITTER_BASE)
        signature = x_post.hmac_sha1_signature(base, SAMPLE["X_API_SECRET"], SAMPLE["X_ACCESS_TOKEN_SECRET"])
        self.assertEqual(signature, "hCtSmYh+iHYCEqBWrE7C7hYmtUk=")

    def test_json_body_is_not_part_of_the_signature(self):
        first = x_post.signed_oauth_params("POST", x_post.TWEETS_URL, SAMPLE, SAMPLE_TIMESTAMP, SAMPLE_NONCE)
        second = x_post.signed_oauth_params("POST", x_post.TWEETS_URL, SAMPLE, SAMPLE_TIMESTAMP, "other-nonce")
        self.assertEqual(first["oauth_signature"], TWEETS_SIGNATURE)
        self.assertNotEqual(first["oauth_signature"], second["oauth_signature"])
        self.assertEqual(first["oauth_signature_method"], "HMAC-SHA1")
        self.assertEqual(first["oauth_version"], "1.0")
        base = x_post.signature_base_string(
            "POST", x_post.TWEETS_URL, [(key, first[key]) for key in first if key != "oauth_signature"]
        )
        self.assertNotIn("trendingtesla", base)
        self.assertNotIn("text", base)


class PostingTests(unittest.TestCase):
    def wsj(self):
        path = ROOT / "content/articles" / "2026-11-30-wsj-says-spacex-and-tesla-near-a-merger.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def test_post_sends_json_text_and_prints_the_status_url(self):
        env = sample_env(GITHUB_EVENT_NAME="workflow_dispatch", INPUT_SLUG=WSJ_SLUG)
        code, out, err, calls = run_main(
            [], env, [(201, json.dumps({"data": {"id": "998877", "text": "posted"}}))], freeze=True,
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 1)
        req = calls[0]
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.full_url, "https://api.x.com/2/tweets")
        self.assertEqual(req.get_header("Content-type"), "application/json")
        text = x_post.compose(self.wsj())
        self.assertEqual(json.loads(req.data.decode()), {"text": text})
        self.assertIn("\n\n", text)
        params = header_params(req.get_header("Authorization"))
        self.assertEqual(params["oauth_signature_method"], "HMAC-SHA1")
        self.assertEqual(params["oauth_version"], "1.0")
        self.assertEqual(params["oauth_consumer_key"], SAMPLE["X_API_KEY"])
        self.assertEqual(params["oauth_token"], SAMPLE["X_ACCESS_TOKEN"])
        self.assertEqual(params["oauth_timestamp"], str(SAMPLE_TIMESTAMP))
        self.assertEqual(params["oauth_nonce"], SAMPLE_NONCE)
        self.assertEqual(params["oauth_signature"], TWEETS_SIGNATURE)
        self.assertNotIn(SAMPLE["X_API_SECRET"], req.get_header("Authorization"))
        self.assertNotIn(SAMPLE["X_ACCESS_TOKEN_SECRET"], req.get_header("Authorization"))
        self.assertNotIn(SAMPLE["X_API_SECRET"], req.data.decode())
        self.assertIn("::notice::https://x.com/TrendingTeslaCo/status/998877", out)
        for secret in SAMPLE.values():
            self.assertNotIn(secret, out)
            self.assertNotIn(secret, err)

    def test_quoted_post_text_is_json_and_does_not_change_the_signature(self):
        calls, urlopen = scripted([(201, '{"data":{"id":"15"}}')])
        raw = article('He said "go" now', "The line is short and complete.", "quoted-title")
        buf = StringIO()
        with redirect_stdout(buf), mock.patch.dict(os.environ, sample_env(), clear=True), mock.patch(
            "x_post.time.time", return_value=SAMPLE_TIMESTAMP
        ), mock.patch("x_post.secrets.token_hex", return_value=SAMPLE_NONCE), mock.patch.object(
            x_post.urllib.request, "urlopen", urlopen
        ):
            ok = x_post.publish(x_post.compose(raw), x_post.credentials(), raw["slug"])
        self.assertTrue(ok)
        body = json.loads(calls[0].data.decode())
        self.assertEqual(set(body), {"text"})
        self.assertIn('He said "go" now', body["text"])
        self.assertEqual(header_params(calls[0].get_header("Authorization"))["oauth_signature"], TWEETS_SIGNATURE)

    def test_duplicate_403_warns_and_exits_zero(self):
        body = json.dumps({
            "detail": "You are not allowed to create a Tweet with duplicate content.",
            "title": "Forbidden",
            "status": 403,
        })
        code, out, err, calls = run_main(
            ["--slug", WSJ_SLUG],
            sample_env(),
            [(403, body)],
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 1)
        self.assertIn("::warning::X API HTTP 403 duplicate content", out)
        self.assertIn(WSJ_SLUG, out)
        self.assertNotIn("::error::", out)
        self.assertNotIn("::notice::https://x.com/", out)

    def test_duplicate_error_code_187_exits_zero(self):
        body = json.dumps({"errors": [{"code": 187, "message": "already sent"}]})
        code, out, _, calls = run_main(["--slug", WSJ_SLUG], sample_env(), [(403, body)])
        self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 1)
        self.assertIn("duplicate content", out)
        self.assertNotIn("::error::", out)

    def test_other_403_is_a_real_error_and_redacts_secrets(self):
        leaked = (
            "Credits depleted\n"
            f"::error::injected {SAMPLE['X_API_KEY']} {SAMPLE['X_API_SECRET']} "
            f"{SAMPLE['X_ACCESS_TOKEN']} {SAMPLE['X_ACCESS_TOKEN_SECRET']}"
        )
        code, out, err, calls = run_main(["--slug", WSJ_SLUG], sample_env(), [(403, leaked)])
        self.assertEqual(code, 1, out)
        self.assertEqual(len(calls), 1)
        self.assertIn("::error::X API HTTP 403", out)
        self.assertIn("Credits depleted", out)
        self.assertIn("[redacted]", out)
        self.assertNotIn("\n::error::injected", out)
        self.assertNotIn("oauth_signature", out)
        for secret in SAMPLE.values():
            self.assertNotIn(secret, out)
            self.assertNotIn(secret, err)
            self.assertNotIn(urllib.parse.quote(secret, safe=""), out)

    def test_http_500_prints_status_and_body(self):
        code, out, _, _ = run_main(["--slug", WSJ_SLUG], sample_env(), [(500, '{"detail":"unavailable"}')])
        self.assertEqual(code, 1)
        self.assertIn("::error::X API HTTP 500", out)
        self.assertIn("unavailable", out)

    def test_transport_error_exits_one_and_redacts(self):
        def urlopen(req, timeout=None):
            raise urllib.error.URLError(f"timed out {SAMPLE['X_API_SECRET']}")

        code, out, err, _ = run_main(["--slug", WSJ_SLUG], sample_env(), urlopen_side_effect=urlopen)
        self.assertEqual(code, 1, out)
        self.assertIn("::error::X API request failed", out)
        self.assertIn("timed out", out)
        self.assertIn("[redacted]", out)
        self.assertNotIn(SAMPLE["X_API_SECRET"], out)
        self.assertNotIn(SAMPLE["X_API_SECRET"], err)

    def test_missing_secrets_name_each_one_and_exit_zero(self):
        code, out, _, calls = run_main(["--slug", WSJ_SLUG], {"X_POST_WAIT": "0"})
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        warning = next(line for line in out.splitlines() if line.startswith("::warning::Missing"))
        for name in x_post.SECRET_NAMES:
            self.assertIn(name, warning)
        self.assertIn("Skipping X", warning)
        self.assertNotIn("::error::", out)

    def test_one_missing_secret_is_named_and_the_others_are_not(self):
        env = sample_env()
        env["X_ACCESS_TOKEN_SECRET"] = "  "
        code, out, _, calls = run_main(["--slug", WSJ_SLUG], env)
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        warning = next(line for line in out.splitlines() if line.startswith("::warning::Missing"))
        self.assertIn("X_ACCESS_TOKEN_SECRET", warning)
        self.assertNotIn("X_API_KEY", warning)
        self.assertNotIn("X_API_SECRET", warning)
        self.assertNotIn("X_ACCESS_TOKEN,", warning)
        self.assertNotIn(SAMPLE["X_API_KEY"], out)

    def test_dry_run_prints_the_json_body_and_does_not_post(self):
        code, out, _, calls = run_main(["--slug", WSJ_SLUG, "--dry-run"], sample_env())
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        self.assertIn("WSJ says SpaceX and Tesla near a merger", out)
        self.assertIn("https://trendingtesla.com/wsj-says-spacex-and-tesla-near-a-merger/", out)
        self.assertIn("POST https://api.x.com/2/tweets", out)
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(payload, {"text": x_post.compose(self.wsj())})
        self.assertNotIn("::warning::Missing", out)
        self.assertLessEqual(int(out.split("x_length: ", 1)[1].split("/", 1)[0]), 280)
        for secret in (SAMPLE["X_API_SECRET"], SAMPLE["X_ACCESS_TOKEN_SECRET"]):
            self.assertNotIn(secret, out)

    def test_dry_run_from_workflow_inputs(self):
        env = sample_env(INPUT_SLUG=WSJ_SLUG, INPUT_DRY_RUN="false")
        env["INPUT_DRY_RUN"] = "true"
        code, out, _, calls = run_main([], env)
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        self.assertTrue(out.strip().splitlines()[-1].startswith('{"text":'))

    def test_workflow_false_does_not_count_as_dry_run(self):
        calls, urlopen = scripted([(201, '{"data":{"id":"4"}}')])
        env = sample_env(INPUT_SLUG=WSJ_SLUG, INPUT_DRY_RUN="false", INPUT_CHECK_AUTH="false")
        code, out, _, _ = run_main([], env, urlopen_side_effect=urlopen)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].get_method(), "POST")
        self.assertIn("::notice::https://x.com/TrendingTeslaCo/status/4", out)

    def test_check_auth_prints_username_and_id_without_posting(self):
        env = sample_env(INPUT_CHECK_AUTH="true", INPUT_SLUG=WSJ_SLUG)
        code, out, err, calls = run_main(
            [],
            env,
            [(200, json.dumps({"data": {"id": "42", "name": "Trending Tesla", "username": "trendingteslaco"}}))],
            freeze=True,
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 1)
        req = calls[0]
        self.assertEqual(req.get_method(), "GET")
        self.assertEqual(req.full_url, "https://api.x.com/2/users/me")
        self.assertIsNone(req.data)
        params = header_params(req.get_header("Authorization"))
        self.assertEqual(params["oauth_signature"], USERS_ME_SIGNATURE)
        self.assertEqual(params["oauth_signature_method"], "HMAC-SHA1")
        self.assertIn("username: @trendingteslaco", out)
        self.assertIn("id: 42", out)
        self.assertIn("::notice::Authenticated as @trendingteslaco (id 42)", out)
        self.assertIn("does not post", out)
        self.assertNotIn("POST https://api.x.com/2/tweets", out)
        for secret in SAMPLE.values():
            self.assertNotIn(secret, out)
            self.assertNotIn(secret, err)

    def test_check_auth_flag_rejects_a_different_handle(self):
        body = json.dumps({"data": {"id": "7", "name": "Other", "username": "SomeoneElse"}})
        code, out, _, calls = run_main(["--check-auth"], sample_env(), [(200, body)])
        self.assertEqual(code, 1, out)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].get_method(), "GET")
        self.assertIn("username: @SomeoneElse", out)
        self.assertIn("id: 7", out)
        self.assertIn("::error::Authenticated as @SomeoneElse (id 7), expected @TrendingTeslaCo", out)

    def test_check_auth_respects_expected_username(self):
        body = json.dumps({"data": {"id": "9", "name": "Custom", "username": "CustomName"}})
        env = sample_env(X_EXPECTED_USERNAME="@customname")
        code, out, _, calls = run_main(["--check-auth"], env, [(200, body)])
        self.assertEqual(code, 0, out)
        self.assertEqual(calls[0].full_url, "https://api.x.com/2/users/me")
        self.assertIn("::notice::Authenticated as @CustomName (id 9)", out)

    def test_status_url_uses_expected_username(self):
        calls, urlopen = scripted([(201, '{"data":{"id":"5"}}')])
        env = sample_env(X_EXPECTED_USERNAME="CustomName")
        code, out, _, _ = run_main(["--slug", WSJ_SLUG], env, urlopen_side_effect=urlopen)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].get_method(), "POST")
        self.assertIn("::notice::https://x.com/CustomName/status/5", out)

    def test_check_auth_api_error_prints_status_and_body(self):
        body = json.dumps({"detail": "Unauthorized", "status": 401})
        code, out, _, calls = run_main(["--check-auth"], sample_env(), [(401, body)])
        self.assertEqual(code, 1, out)
        self.assertEqual(calls[0].get_method(), "GET")
        self.assertIn("::error::X API HTTP 401", out)
        self.assertIn("Unauthorized", out)
        self.assertNotIn(SAMPLE["X_API_SECRET"], out)

    def test_check_auth_dry_run_does_not_call_the_api(self):
        code, out, _, calls = run_main(
            [],
            sample_env(INPUT_CHECK_AUTH="true", INPUT_DRY_RUN="true"),
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        self.assertIn("GET https://api.x.com/2/users/me", out)
        self.assertIn("post nothing", out)

    def test_check_auth_missing_secrets_exits_zero(self):
        code, out, _, calls = run_main(["--check-auth"], {"X_POST_WAIT": "0", "X_API_KEY": SAMPLE["X_API_KEY"]})
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        warning = next(line for line in out.splitlines() if line.startswith("::warning::Missing"))
        self.assertIn("X_API_SECRET", warning)
        self.assertIn("X_ACCESS_TOKEN", warning)
        self.assertIn("X_ACCESS_TOKEN_SECRET", warning)
        self.assertNotIn("X_API_KEY", warning)
        self.assertNotIn("Authenticated as", out)

    def test_one_duplicate_and_one_real_error(self):
        articles = [
            article("First title is here", "The first lead is a full sentence.", "one-slug"),
            article("Second title is here", "The second lead is a full sentence.", "two-slug"),
        ]
        calls, urlopen = scripted([
            (403, '{"detail":"You are not allowed to create a Tweet with duplicate content."}'),
            (500, '{"detail":"boom"}'),
        ])
        buf = StringIO()
        with redirect_stdout(buf), mock.patch.dict(os.environ, sample_env(), clear=True), mock.patch.object(
            x_post.urllib.request, "urlopen", urlopen
        ):
            code = x_post.deliver(articles)
        out = buf.getvalue()
        self.assertEqual(code, 1, out)
        self.assertEqual(len(calls), 2)
        self.assertIn("duplicate content for one-slug", out)
        self.assertIn("::error::X API HTTP 500 for two-slug", out)

    def test_only_duplicates_exit_zero(self):
        articles = [
            article("First title is here", "The first lead is a full sentence.", "one-slug"),
            article("Second title is here", "The second lead is a full sentence.", "two-slug"),
        ]
        calls, urlopen = scripted([
            (403, '{"errors":[{"code":187,"message":"duplicate"}]}'),
            (403, '{"detail":"duplicate content"}'),
        ])
        buf = StringIO()
        with redirect_stdout(buf), mock.patch.dict(os.environ, sample_env(), clear=True), mock.patch.object(
            x_post.urllib.request, "urlopen", urlopen
        ):
            code = x_post.deliver(articles)
        self.assertEqual(code, 0, buf.getvalue())
        self.assertEqual([req.get_method() for req in calls], ["POST", "POST"])
        self.assertEqual(json.loads(calls[0].data.decode())["text"].split("\n", 1)[0], "First title is here")
        self.assertEqual(json.loads(calls[1].data.decode())["text"].split("\n", 1)[0], "Second title is here")

    def test_dispatch_without_slug_posts_nothing(self):
        code, out, _, calls = run_main([], sample_env(GITHUB_EVENT_NAME="workflow_dispatch"))
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [])
        self.assertIn("nothing to post", out)

    def test_workflow_boolean_strings(self):
        self.assertTrue(x_post.truthy("true"))
        self.assertTrue(x_post.truthy("True"))
        self.assertFalse(x_post.truthy("false"))
        self.assertFalse(x_post.truthy(""))
        self.assertFalse(x_post.truthy(None))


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
        for name in x_post.SECRET_NAMES:
            self.assertIn(f"secrets.{name}", text)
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
        self.assertIn("https://api.x.com/2/tweets", text)
        self.assertIn("https://api.x.com/2/users/me", text)
        self.assertNotIn("hashFiles('ops/videos-paused')", text)
        body = text.replace(
            "# ops/videos-paused stops YouTube and Shorts only. This workflow does not read that file,\n", "")
        self.assertNotIn("ops/videos-paused", body)
        script = (ROOT / "tools" / "x_post.py").read_text(encoding="utf-8")
        code = script.split('"""', 2)[-1]
        self.assertIn('"--diff-filter=A"', code)
        self.assertNotIn("videos-paused", code)
        self.assertNotIn("BUFFER", script)
        self.assertNotIn("buffer", script.lower())
        self.assertIn("HMAC-SHA1", script)
        self.assertIn("https://api.x.com/2/tweets", script)
        self.assertIn("https://api.x.com/2/users/me", script)


if __name__ == "__main__":
    unittest.main()
