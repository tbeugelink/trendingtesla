#!/usr/bin/env python3
"""Re-authorize @TrendingTeslaCo with media.write. Push-triggered. No tokens printed.

  python3 tools/x_reauth.py authorize
  python3 tools/x_reauth.py exchange

authorize reads ops/x-reauth/start, builds an OAuth 2.0 PKCE URL, prints it,
and writes ops/x-reauth/authorize-url.txt. The code_verifier and state are
HMAC-SHA256(X_CLIENT_SECRET, label + nonce). Nothing else is stored.

exchange reads ops/x-reauth/code (the callback's code and state), re-derives
the verifier, exchanges the code at https://api.x.com/2/oauth2/token, checks
GET /2/users/me is @TrendingTeslaCo, and writes X_REFRESH_TOKEN with
GH_SECRETS_TOKEN. The workflow deletes the code file after a successful exchange.

The registered redirect URI is not in this repo, in tools/x_post.py, or in
PR 199. The default is http://127.0.0.1/callback: X allows an http loopback
callback, and trendingtesla.com 301s query strings away, which would drop the
code. A redirect_uri line in the start file overrides the default.
"""
import hashlib
import hmac
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import x_post  # noqa: E402

START = ROOT / "ops" / "x-reauth" / "start"
CODE = ROOT / "ops" / "x-reauth" / "code"
URL_FILE = ROOT / "ops" / "x-reauth" / "authorize-url.txt"
PUBLIC_KEY_FILE = ROOT / "ops" / "x-reauth" / "public-key.json"
SEALED_FILE = ROOT / "ops" / "x-reauth" / "sealed.json"
GITHUB_API = "https://api.github.com"
# Official OAuth 2.0 authorize endpoint. x.com serves the same consent screen.
AUTHORIZE_ENDPOINT = "https://twitter.com/i/oauth2/authorize"
# Not recorded anywhere in the repo. Loopback, so the browser address bar keeps
# the code. Override with a redirect_uri line in ops/x-reauth/start.
DEFAULT_REDIRECT_URI = "http://127.0.0.1/callback"
SCOPES = x_post.OAUTH_SCOPES


def b64url(raw):
    import base64
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def derive(secret, label, nonce):
    """43-character verifier or state. HMAC output is not the client secret."""
    mac = hmac.new(secret.encode("utf-8"), f"{label}\n{nonce}".encode("utf-8"), hashlib.sha256).digest()
    return b64url(mac)


def code_challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return b64url(digest)


def same(left, right):
    left = str(left or "")
    right = str(right or "")
    if len(left) != len(right):
        return False
    return hmac.compare_digest(left, right)


def parse_start(text):
    nonce = ""
    redirect = DEFAULT_REDIRECT_URI
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" in line:
            key, value = line.split(":", 1)
            key = key.strip().lower().replace("-", "_")
            value = value.strip()
            if key == "nonce":
                nonce = value
            elif key in ("redirect_uri", "redirect"):
                redirect = value
            continue
        if not nonce:
            nonce = line
    if not nonce:
        raise ValueError("ops/x-reauth/start needs a nonce")
    if not redirect.startswith("http://") and not redirect.startswith("https://"):
        raise ValueError("redirect_uri must be an http(s) URL")
    return nonce, redirect


def parse_code_file(text):
    """code and state from a callback URL, a query string, or code=/state= lines."""
    blob = (text or "").strip()
    if not blob:
        return "", ""

    def from_query(query):
        parsed = urllib.parse.parse_qs(query, keep_blank_values=False)
        code = (parsed.get("code") or [""])[0].strip()
        state = (parsed.get("state") or [""])[0].strip()
        return code, state

    for line in blob.splitlines():
        line = line.strip()
        if line.startswith("http://") or line.startswith("https://"):
            return from_query(urllib.parse.urlparse(line).query)
    if blob.startswith("http://") or blob.startswith("https://"):
        return from_query(urllib.parse.urlparse(blob).query)
    if "code=" in blob and "\n" not in blob and (blob.startswith("code=") or blob.startswith("?")):
        return from_query(blob.lstrip("?"))
    values = {}
    for raw in blob.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            key, value = line.split("=", 1)
        elif ":" in line:
            key, value = line.split(":", 1)
        else:
            continue
        values[key.strip()] = value.strip()
    return values.get("code", ""), values.get("state", "")


def authorize_url(client_id, secret, nonce, redirect):
    verifier = derive(secret, "verifier", nonce)
    state = derive(secret, "state", nonce)
    query = urllib.parse.urlencode((
        ("response_type", "code"),
        ("client_id", client_id),
        ("redirect_uri", redirect),
        ("scope", SCOPES),
        ("state", state),
        ("code_challenge", code_challenge(verifier)),
        ("code_challenge_method", "S256"),
    ), quote_via=urllib.parse.quote)
    return AUTHORIZE_ENDPOINT + "?" + query, verifier, state


def read_secret(name):
    return os.environ.get(name, "").strip()


def authorize():
    client_id = read_secret("X_CLIENT_ID")
    secret = read_secret("X_CLIENT_SECRET")
    missing = [name for name, value in (("X_CLIENT_ID", client_id), ("X_CLIENT_SECRET", secret)) if not value]
    if missing:
        print(f"::error::Missing {', '.join(missing)}. The authorize URL was not built.")
        return 1
    try:
        nonce, redirect = parse_start(START.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"::error::{exc}")
        return 1
    url, verifier, _state = authorize_url(client_id, secret, nonce, redirect)
    if secret in url or verifier in url:
        print("::error::Refusing to write an authorize URL that contains a secret.")
        return 1
    URL_FILE.parent.mkdir(parents=True, exist_ok=True)
    URL_FILE.write_text(url + "\n", encoding="utf-8")
    print(url)
    return 0


def client_auth_failed(status, body):
    """True when X refused the client authentication and did not return tokens."""
    if status in (401, 403):
        return True
    if status != 400 or not body:
        return False
    try:
        import json
        data = json.loads(body)
    except ValueError:
        return False
    if not isinstance(data, dict) or x_post.token_field(data, "access_token"):
        return False
    return str(data.get("error") or "") in ("invalid_client", "unauthorized_client")


def post_token(client_id, secret, code, redirect, verifier, creds, basic=True):
    """Confidential clients use Basic auth. A native public client sends client_id in the body."""
    fields = [
        ("grant_type", "authorization_code"),
        ("code", code),
        ("redirect_uri", redirect),
        ("code_verifier", verifier),
    ]
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }
    if basic and secret:
        headers["Authorization"] = x_post.basic_authorization(client_id, secret)
    else:
        fields.append(("client_id", client_id))
    req = urllib.request.Request(
        x_post.TOKEN_URL,
        data=urllib.parse.urlencode(fields).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    return x_post.open_request(req, creds)


def exchange():
    client_id = read_secret("X_CLIENT_ID")
    secret = read_secret("X_CLIENT_SECRET")
    gh = read_secret("GH_SECRETS_TOKEN")
    creds = {
        "X_CLIENT_ID": client_id,
        "X_CLIENT_SECRET": secret,
        "X_REFRESH_TOKEN": "",
        "GH_SECRETS_TOKEN": gh,
    }
    missing = [name for name in ("X_CLIENT_ID", "X_CLIENT_SECRET", "GH_SECRETS_TOKEN") if not creds.get(name)]
    if not x_post.repository():
        missing.append("GITHUB_REPOSITORY")
    if missing:
        print(f"::error::Missing {', '.join(missing)}. The code was not exchanged.")
        return 1
    try:
        nonce, redirect = parse_start(START.read_text(encoding="utf-8"))
        code, state = parse_code_file(CODE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"::error::{exc}")
        return 1
    if not code or not state:
        print("::error::ops/x-reauth/code needs a code and a state. Nothing was exchanged.")
        return 1
    verifier = derive(secret, "verifier", nonce)
    expected = derive(secret, "state", nonce)
    x_post.mask_value(code)
    x_post.mask_value(verifier)
    x_post.mask_held_secrets(creds)
    if not same(state, expected):
        print("::error::OAuth state does not match this nonce. The code was not exchanged.")
        return 1
    status, body = post_token(client_id, secret, code, redirect, verifier, creds, basic=True)
    if client_auth_failed(status, body):
        print("::notice::X rejected Basic client authentication. Retrying with client_id in the form body.")
        status, body = post_token(client_id, secret, code, redirect, verifier, creds, basic=False)
    leaked = x_post.token_secrets(body)
    for value in leaked:
        x_post.mask_value(value)
    if status == 0 or not (200 <= status < 300):
        shown = body if status == 0 else x_post.public_body(body, creds, leaked)
        print(f"::error::X token exchange failed ({status}): {shown}")
        return 1
    try:
        import json
        data = json.loads(body)
    except ValueError:
        print(f"::error::X token exchange was not JSON: {x_post.public_body(body, creds, leaked)}")
        return 1
    access = x_post.token_field(data, "access_token")
    refresh = x_post.token_field(data, "refresh_token")
    x_post.mask_value(access)
    x_post.mask_value(refresh)
    if not access or not refresh:
        print(f"::error::X token exchange had no access_token or refresh_token: {x_post.public_body(body, creds, leaked)}")
        return 1
    me_status, me_body = x_post.api_request(
        "GET", x_post.USERS_ME_URL, access, creds, extra=(refresh, verifier, code))
    me_leaked = x_post.token_secrets(me_body)
    for value in me_leaked:
        x_post.mask_value(value)
    secrets = [access, refresh, verifier, code, *me_leaked]
    if me_status == 0 or not (200 <= me_status < 300):
        shown = me_body if me_status == 0 else x_post.public_body(me_body, creds, secrets)
        print(f"::error::X users/me failed ({me_status}): {shown}")
        return 1
    try:
        import json
        username = str(json.loads(me_body)["data"]["username"])
    except (ValueError, KeyError, TypeError):
        print(f"::error::X users/me had no username: {x_post.public_body(me_body, creds, secrets)}")
        return 1
    expected_name = x_post.expected_username()
    if not x_post.same_username(username, expected_name):
        print(f"::error::Authenticated as @{username.strip().lstrip('@')}, expected @{expected_name}. The refresh token was not saved.")
        return 1
    if not x_post.save_refresh_token(refresh, x_post.repository(), gh, creds, (access, refresh, verifier, code)):
        return 1
    print("::notice::Saved rotated X_REFRESH_TOKEN to GitHub repository secrets")
    print(f"::notice::X re-auth OK for @{username.strip().lstrip('@')}")
    scope = x_post.granted_scope(data)
    if scope is None:
        print("::notice::Token response did not list scopes.")
    elif x_post.has_media_write(scope):
        print("::notice::The new token includes media.write.")
    else:
        print("::notice::The new token does not list media.write.")
    return 0


def github_json(method, path, token, payload=None):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "trendingtesla-reauth",
    }
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(GITHUB_API + path, data=data, headers=headers, method=method)
    return x_post.open_request(req, {})


def fetch_public_key(token, repo):
    status, body = github_json("GET", f"/repos/{repo}/actions/secrets/public-key", token)
    if not (200 <= status < 300):
        print(f"::error::GitHub public key HTTP {status}: {x_post.public_body(body, {}, ())}")
        return None
    try:
        data = json.loads(body)
    except ValueError:
        print("::error::GitHub public key response was not JSON.")
        return None
    key_id = str(data.get("key_id") or "").strip()
    key = str(data.get("key") or "").strip()
    if not key_id or not key:
        print("::error::GitHub public key response was incomplete.")
        return None
    return {"key_id": key_id, "key": key}


def publish_public_key():
    token = read_secret("GH_SECRETS_TOKEN")
    repo = x_post.repository()
    if not token or not repo:
        print("::error::Missing GH_SECRETS_TOKEN or GITHUB_REPOSITORY.")
        return 1
    x_post.mask_value(token)
    found = fetch_public_key(token, repo)
    if not found:
        return 1
    PUBLIC_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    PUBLIC_KEY_FILE.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
    print(f"key_id: {found['key_id']}")
    print(f"key: {found['key']}")
    return 0


def install_sealed():
    token = read_secret("GH_SECRETS_TOKEN")
    repo = x_post.repository()
    if not token or not repo:
        print("::error::Missing GH_SECRETS_TOKEN or GITHUB_REPOSITORY.")
        return 1
    x_post.mask_value(token)
    try:
        sealed = json.loads(SEALED_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"::error::ops/x-reauth/sealed.json could not be read: {exc}")
        return 1
    if not isinstance(sealed, dict):
        print("::error::ops/x-reauth/sealed.json must be an object.")
        return 1
    key_id = str(sealed.get("key_id") or "").strip()
    encrypted = str(sealed.get("encrypted_value") or "").strip()
    if not key_id or not encrypted:
        print("::error::ops/x-reauth/sealed.json needs key_id and encrypted_value.")
        return 1
    current = fetch_public_key(token, repo)
    if not current:
        return 1
    if key_id != current["key_id"]:
        print("::error::sealed.json key_id does not match the current Actions secrets public key.")
        return 1
    status, body = github_json(
        "PUT",
        f"/repos/{repo}/actions/secrets/X_REFRESH_TOKEN",
        token,
        {"encrypted_value": encrypted, "key_id": key_id},
    )
    if encrypted:
        body = body.replace(encrypted, "[redacted]")
    if status not in (201, 204):
        print(f"::error::GitHub secret update HTTP {status}: {x_post.public_body(body, {}, ())}")
        return 1
    print("::notice::Saved X_REFRESH_TOKEN to GitHub repository secrets")
    return 0


def check():
    """Refresh once and print only the username and the granted scopes."""
    creds = x_post.credentials()
    access, extra, code, scope = x_post.refresh_access_token(creds, "Cannot check X auth")
    if not access:
        return 1 if code == 0 else code
    status, body = x_post.api_request("GET", x_post.USERS_ME_URL, access, creds, extra=extra)
    leaked = x_post.token_secrets(body)
    for value in leaked:
        x_post.mask_value(value)
    secrets = [access, *extra, *leaked]
    if status == 0 or not (200 <= status < 300):
        shown = body if status == 0 else x_post.public_body(body, creds, secrets)
        print(f"::error::X users/me failed ({status}): {shown}")
        return 1
    try:
        username = str(json.loads(body)["data"]["username"]).strip().lstrip("@")
    except (ValueError, KeyError, TypeError):
        print(f"::error::X users/me had no username: {x_post.public_body(body, creds, secrets)}")
        return 1
    print(f"username: @{username}")
    if scope is None:
        print("scopes: (not listed)")
    else:
        print(f"scopes: {scope}")
    if x_post.has_media_write(scope):
        print("::notice::The token includes media access.")
    else:
        print("::notice::The token does not list media access.")
    expected = x_post.expected_username()
    if not x_post.same_username(username, expected):
        print(f"::error::Authenticated as @{username}, expected @{expected}.")
        return 1
    print(f"::notice::X auth OK for @{username}")
    return 0


def main(argv=None):
    command = (argv[0] if argv else "") or (sys.argv[1] if len(sys.argv) > 1 else "")
    if command == "authorize":
        return authorize()
    if command == "exchange":
        return exchange()
    if command == "publish-public-key":
        return publish_public_key()
    if command == "install-sealed":
        return install_sealed()
    if command == "check":
        return check()
    print("::error::Use authorize, exchange, publish-public-key, install-sealed, or check.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
