#!/usr/bin/env python3
"""Tests for tools/x_reauth.py. Run: python3 tools/test_x_reauth.py"""
import hashlib
import io
import json
import os
import subprocess
import sys
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import x_post  # noqa: E402
import x_reauth  # noqa: E402

CLIENT = "cidPublicClientId001"
SECRET = "csec/sample+private002"
GH = "ghpSamplePatSecret004xyz"
REFRESH = "rfrNewRefreshToken009xyz"
ACCESS = "atkNewAccessToken008xyz"
REPO = "tbeugelink/trendingtesla"


def token_body(scope="tweet.read tweet.write users.read offline.access media.write"):
    return json.dumps({
        "token_type": "bearer",
        "expires_in": 7200,
        "access_token": ACCESS,
        "refresh_token": REFRESH,
        "scope": scope,
    })


def users_me(username="TrendingTeslaCo"):
    return json.dumps({"data": {"id": "42", "name": "Trending Tesla", "username": username}})


def ok_response(status, body):
    raw = body if isinstance(body, bytes) else body.encode()
    resp = mock.MagicMock()
    resp.status = status
    resp.read.return_value = raw
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


class DeriveTests(unittest.TestCase):
    def test_verifier_and_state_are_deterministic_and_public_safe(self):
        nonce = "nonce-2026-12-10"
        first = x_reauth.derive(SECRET, "verifier", nonce)
        again = x_reauth.derive(SECRET, "verifier", nonce)
        state = x_reauth.derive(SECRET, "state", nonce)
        self.assertEqual(first, again)
        self.assertNotEqual(first, state)
        self.assertGreaterEqual(len(first), 43)
        self.assertLessEqual(len(first), 128)
        self.assertRegex(first, r"^[A-Za-z0-9_-]+$")
        self.assertNotIn(SECRET, first)
        self.assertNotEqual(x_reauth.derive(SECRET, "verifier", "other"), first)

    def test_challenge_is_s256_of_the_verifier(self):
        verifier = x_reauth.derive(SECRET, "verifier", "nonce-1")
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        self.assertEqual(x_reauth.code_challenge(verifier), x_reauth.b64url(digest))

    def test_authorize_url_lists_media_write_and_hides_the_secret(self):
        url, verifier, state = x_reauth.authorize_url(CLIENT, SECRET, "nonce-1", x_reauth.DEFAULT_REDIRECT_URI)
        parsed = urllib.parse.urlparse(url)
        query = urllib.parse.parse_qs(parsed.query)
        self.assertEqual(parsed.scheme + "://" + parsed.netloc + parsed.path, x_reauth.AUTHORIZE_ENDPOINT)
        self.assertEqual(query["response_type"], ["code"])
        self.assertEqual(query["client_id"], [CLIENT])
        self.assertEqual(query["redirect_uri"], [x_reauth.DEFAULT_REDIRECT_URI])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["state"], [state])
        self.assertEqual(query["code_challenge"], [x_reauth.code_challenge(verifier)])
        self.assertIn("media.write", query["scope"][0])
        self.assertIn("offline.access", query["scope"][0])
        self.assertNotIn(SECRET, url)
        self.assertNotIn(verifier, url)
        self.assertNotIn("code_verifier", url)

    def test_start_file_nonce_and_redirect_override(self):
        nonce, redirect = x_reauth.parse_start("nonce: abc-123\nredirect_uri: https://example.com/callback\n")
        self.assertEqual(nonce, "abc-123")
        self.assertEqual(redirect, "https://example.com/callback")
        nonce, redirect = x_reauth.parse_start("# comment\njust-a-nonce\n")
        self.assertEqual(nonce, "just-a-nonce")
        self.assertEqual(redirect, x_reauth.DEFAULT_REDIRECT_URI)

    def test_code_file_accepts_a_callback_url_or_lines(self):
        url = "http://127.0.0.1/callback?state=abc&code=xyz"
        self.assertEqual(x_reauth.parse_code_file(url), ("xyz", "abc"))
        self.assertEqual(x_reauth.parse_code_file("code: xyz\nstate: abc\n"), ("xyz", "abc"))
        self.assertEqual(x_reauth.parse_code_file("code=xyz\nstate=abc\n"), ("xyz", "abc"))


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.id().replace(".", "_"))
        self.folder = ROOT / "ops" / "x-reauth-test"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.start = self.folder / "start"
        self.code = self.folder / "code"
        self.start.write_text("nonce: nonce-1\n", encoding="utf-8")
        _url, _verifier, state = x_reauth.authorize_url(CLIENT, SECRET, "nonce-1", x_reauth.DEFAULT_REDIRECT_URI)
        self.code.write_text(f"code: the-auth-code\nstate: {state}\n", encoding="utf-8")
        self.patches = [
            mock.patch.object(x_reauth, "START", self.start),
            mock.patch.object(x_reauth, "CODE", self.code),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.start.unlink(missing_ok=True)
        self.code.unlink(missing_ok=True)
        self.folder.rmdir()

    def env(self):
        return {
            "X_CLIENT_ID": CLIENT,
            "X_CLIENT_SECRET": SECRET,
            "GH_SECRETS_TOKEN": GH,
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_ACTIONS": "true",
        }

    def run_exchange(self, responses, gh_returncode=0):
        calls = []

        def urlopen(req, timeout=None):
            calls.append(req)
            if len(calls) > len(responses):
                raise AssertionError(f"unexpected {req.full_url}")
            status, body = responses[len(calls) - 1]
            raw = body.encode()
            if status >= 400:
                import urllib.error
                raise urllib.error.HTTPError(req.full_url, status, "error", None, io.BytesIO(raw))
            return ok_response(status, raw)

        gh_calls = []
        real_run = subprocess.run

        def wrapped_run(cmd, **kwargs):
            argv = list(cmd)
            if argv and argv[0] == "gh":
                gh_calls.append({"argv": argv, "input": kwargs.get("input")})
                return subprocess.CompletedProcess(argv, gh_returncode, "", "")
            return real_run(cmd, **kwargs)

        buf = StringIO()
        err = StringIO()
        with redirect_stdout(buf), redirect_stderr(err), mock.patch.dict(os.environ, self.env(), clear=True), \
                mock.patch.object(x_post.urllib.request, "urlopen", urlopen), \
                mock.patch("x_post.subprocess.run", wrapped_run):
            code = x_reauth.exchange()
        return code, buf.getvalue(), err.getvalue(), calls, gh_calls

    def test_exchange_saves_the_refresh_token_and_prints_no_secrets(self):
        code, out, err, calls, gh = self.run_exchange([
            (200, token_body()),
            (200, users_me()),
        ])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(calls[0].full_url, x_post.TOKEN_URL)
        self.assertIn("code_verifier=", calls[0].data.decode())
        self.assertTrue(calls[0].get_header("Authorization").startswith("Basic "))
        form = urllib.parse.parse_qs(calls[0].data.decode())
        self.assertEqual(form["code"], ["the-auth-code"])
        self.assertEqual(form["grant_type"], ["authorization_code"])
        self.assertEqual(form["redirect_uri"], [x_reauth.DEFAULT_REDIRECT_URI])
        self.assertEqual(calls[1].full_url, x_post.USERS_ME_URL)
        self.assertEqual(calls[1].get_header("Authorization"), f"Bearer {ACCESS}")
        self.assertEqual(gh[0]["argv"], ["gh", "secret", "set", "X_REFRESH_TOKEN", "--repo", REPO])
        self.assertEqual(gh[0]["input"], REFRESH)
        text = out + err
        for secret in (SECRET, GH, REFRESH, ACCESS, "the-auth-code"):
            visible = "\n".join(line for line in text.splitlines() if not line.startswith("::add-mask::"))
            self.assertNotIn(secret, visible)
        self.assertIn("media.write", out)
        self.assertIn("@TrendingTeslaCo", out)

    def test_public_client_retries_with_client_id_in_the_body(self):
        code, out, err, calls, gh = self.run_exchange([
            (401, json.dumps({"error": "invalid_client"})),
            (200, token_body()),
            (200, users_me()),
        ])
        self.assertEqual(code, 0, out + err)
        self.assertTrue((calls[0].get_header("Authorization") or "").startswith("Basic "))
        self.assertNotIn("client_id=", calls[0].data.decode())
        self.assertFalse((calls[1].get_header("Authorization") or "").startswith("Basic "))
        form = urllib.parse.parse_qs(calls[1].data.decode())
        self.assertEqual(form["client_id"], [CLIENT])
        self.assertEqual(form["grant_type"], ["authorization_code"])
        self.assertEqual(gh[0]["input"], REFRESH)
        self.assertIn("client_id in the form body", out)
        visible = "\n".join(line for line in (out + err).splitlines() if not line.startswith("::add-mask::"))
        self.assertNotIn(REFRESH, visible)
        self.assertNotIn(ACCESS, visible)
        self.assertNotIn(SECRET, visible)

    def test_wrong_state_is_not_exchanged(self):
        self.code.write_text("code: the-auth-code\nstate: not-the-state\n", encoding="utf-8")
        code, out, err, calls, gh = self.run_exchange([])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(calls, [])
        self.assertEqual(gh, [])
        self.assertIn("state does not match", out)
        visible = "\n".join(line for line in out.splitlines() if not line.startswith("::add-mask::"))
        self.assertNotIn("the-auth-code", visible)

    def test_wrong_account_does_not_save_the_token(self):
        code, out, err, calls, gh = self.run_exchange([
            (200, token_body()),
            (200, users_me("someoneelse")),
        ])
        self.assertEqual(code, 1, out + err)
        self.assertEqual(gh, [])
        self.assertIn("expected @TrendingTeslaCo", out)
        visible = "\n".join(line for line in (out + err).splitlines() if not line.startswith("::add-mask::"))
        self.assertNotIn(REFRESH, visible)
        self.assertNotIn(ACCESS, visible)


class AuthorizeFileTests(unittest.TestCase):
    def test_authorize_writes_the_url_and_not_the_secret(self):
        folder = ROOT / "ops" / "x-reauth-test"
        folder.mkdir(parents=True, exist_ok=True)
        start = folder / "start"
        url_file = folder / "authorize-url.txt"
        start.write_text("nonce: nonce-9\n", encoding="utf-8")
        env = {"X_CLIENT_ID": CLIENT, "X_CLIENT_SECRET": SECRET}
        buf = StringIO()
        with redirect_stdout(buf), mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(x_reauth, "START", start), \
                mock.patch.object(x_reauth, "URL_FILE", url_file):
            code = x_reauth.authorize()
        self.assertEqual(code, 0, buf.getvalue())
        written = url_file.read_text(encoding="utf-8").strip()
        self.assertEqual(buf.getvalue().strip(), written)
        self.assertNotIn(SECRET, written)
        self.assertIn(CLIENT, written)
        self.assertIn("media.write", urllib.parse.unquote(written))
        self.assertIn("redirect_uri=http%3A%2F%2F127.0.0.1%2Fcallback", written)
        start.unlink()
        url_file.unlink()
        folder.rmdir()


class SecretKeyTests(unittest.TestCase):
    def test_publish_public_key_writes_key_id_and_key(self):
        folder = ROOT / "ops" / "x-reauth-test"
        folder.mkdir(parents=True, exist_ok=True)
        key_file = folder / "public-key.json"
        calls = []

        def urlopen(req, timeout=None):
            calls.append(req)
            return ok_response(200, json.dumps({"key_id": "key123", "key": "aabb"}))

        buf = StringIO()
        env = {"GH_SECRETS_TOKEN": GH, "GITHUB_REPOSITORY": REPO}
        with redirect_stdout(buf), mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(x_reauth, "PUBLIC_KEY_FILE", key_file), \
                mock.patch.object(x_post.urllib.request, "urlopen", urlopen):
            code = x_reauth.publish_public_key()
        self.assertEqual(code, 0, buf.getvalue())
        self.assertEqual(json.loads(key_file.read_text(encoding="utf-8")), {"key_id": "key123", "key": "aabb"})
        self.assertIn("key_id: key123", buf.getvalue())
        self.assertNotIn(GH, buf.getvalue().replace("::add-mask::" + GH, ""))
        self.assertIn("/actions/secrets/public-key", calls[0].full_url)
        key_file.unlink()
        folder.rmdir()

    def test_install_sealed_puts_the_ciphertext_and_hides_it(self):
        folder = ROOT / "ops" / "x-reauth-test"
        folder.mkdir(parents=True, exist_ok=True)
        sealed = folder / "sealed.json"
        blob = "QUJDREVGR0g="
        sealed.write_text(json.dumps({"key_id": "key123", "encrypted_value": blob}), encoding="utf-8")
        calls = []

        def urlopen(req, timeout=None):
            calls.append(req)
            if req.get_method() == "GET":
                return ok_response(200, json.dumps({"key_id": "key123", "key": "aabb"}))
            return ok_response(201, "")

        buf = StringIO()
        env = {"GH_SECRETS_TOKEN": GH, "GITHUB_REPOSITORY": REPO}
        with redirect_stdout(buf), mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(x_reauth, "SEALED_FILE", sealed), \
                mock.patch.object(x_post.urllib.request, "urlopen", urlopen):
            code = x_reauth.install_sealed()
        self.assertEqual(code, 0, buf.getvalue())
        self.assertEqual(calls[1].get_method(), "PUT")
        self.assertIn("/actions/secrets/X_REFRESH_TOKEN", calls[1].full_url)
        sent = json.loads(calls[1].data.decode())
        self.assertEqual(sent, {"encrypted_value": blob, "key_id": "key123"})
        visible = "\n".join(line for line in buf.getvalue().splitlines() if not line.startswith("::add-mask::"))
        self.assertNotIn(blob, visible)
        self.assertNotIn(GH, visible)
        self.assertIn("Saved X_REFRESH_TOKEN", visible)
        sealed.unlink()
        folder.rmdir()


class WorkflowTests(unittest.TestCase):
    def test_workflow_is_push_triggered_and_does_not_print_tokens(self):
        text = (ROOT / ".github" / "workflows" / "x-reauth.yml").read_text(encoding="utf-8")
        self.assertIn("ops/x-reauth/start", text)
        self.assertIn("ops/x-reauth/code", text)
        self.assertIn("ops/x-reauth/pubkey", text)
        self.assertIn("ops/x-reauth/sealed.json", text)
        self.assertIn("ops/x-reauth/public-key.json", text)
        self.assertIn("branches: [main]", text)
        self.assertIn("workflow_dispatch", text)
        self.assertIn("secrets.X_CLIENT_ID", text)
        self.assertIn("secrets.X_CLIENT_SECRET", text)
        self.assertIn("secrets.GH_SECRETS_TOKEN", text)
        self.assertIn("secrets.X_REFRESH_TOKEN", text)
        self.assertIn("group: x-post-oauth2", text)
        self.assertIn("contents: write", text)
        self.assertIn("tools/x_reauth.py authorize", text)
        self.assertIn("tools/x_reauth.py exchange", text)
        self.assertIn("tools/x_reauth.py publish-public-key", text)
        self.assertIn("tools/x_reauth.py install-sealed", text)
        self.assertIn("tools/x_reauth.py check", text)
        self.assertIn("git rm ops/x-reauth/code", text)
        self.assertIn("git rm -f ops/x-reauth/sealed.json", text)
        self.assertIn("http://127.0.0.1/callback", text)
        self.assertNotIn("videos-paused", text)
        script = (ROOT / "tools" / "x_reauth.py").read_text(encoding="utf-8")
        self.assertIn(x_reauth.DEFAULT_REDIRECT_URI, script)
        self.assertIn("https://api.x.com/2/oauth2/token", script)
        self.assertNotIn("print(access", script)
        self.assertNotIn("print(refresh", script)
        self.assertNotIn("print(verifier", script)
        self.assertNotIn("print(code", script)


if __name__ == "__main__":
    unittest.main()
