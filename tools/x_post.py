#!/usr/bin/env python3
"""Post a new article to X with the X API v2.

POST https://api.x.com/2/tweets
Authorization is OAuth 2.0 User Context. A bearer access token comes from
POST https://api.x.com/2/oauth2/token with grant_type=refresh_token.
The account is @TrendingTeslaCo.

X refresh tokens are single-use. This script refreshes once per run and writes
the new refresh token to the GitHub Actions secret X_REFRESH_TOKEN before it
calls any other X endpoint. If that save fails, it exits 1 and does not post.
A dry run never refreshes and never calls X.

Runs from GitHub Actions on a push to main, and by hand:

  python3 tools/x_post.py                         # push: only newly added content/articles/*.json
  python3 tools/x_post.py --slug <slug>           # post one article on demand
  python3 tools/x_post.py --slug <slug> --dry-run # print the post and the JSON body, send nothing
  python3 tools/x_post.py --check-auth            # refresh, GET /2/users/me, confirm the handle, send no post

A push posts a file only when `git diff --diff-filter=A` shows it was added. An edit of an
article that is already on main is not posted again.

Needs X_CLIENT_ID, X_CLIENT_SECRET, X_REFRESH_TOKEN, and GH_SECRETS_TOKEN.
GITHUB_REPOSITORY selects the repo whose X_REFRESH_TOKEN secret is updated.
If any value required to refresh is missing, a live run prints a ::warning::
naming each missing value and exits 0. The refresh token is not sent.

`--check-auth` refreshes, saves the rotated refresh token, calls
GET https://api.x.com/2/users/me, and prints the username and id.
It confirms the handle matches X_EXPECTED_USERNAME (default TrendingTeslaCo,
case-insensitive) and does not post.

ops/videos-paused is not read. Pausing YouTube and Shorts does not pause this post.

The main post is the English title and one sentence from the English description.
It has no link. When the token's scope includes media.write, the article's hero
photo is uploaded with POST https://api.x.com/2/media/upload and attached.
A self-reply then says "Full story: <url>". The refresh asks for
tweet.read, tweet.write, users.read, offline.access and media.write. If X
rejects media.write, one more refresh uses the previous four scopes, so a token
from before re-authorization still posts. When the access token includes
media.write, the hero photo is attached. If it does not, or the upload is
refused, the run posts the title, the sentence and the link, and logs a notice. No byline and no personal name
is added. X counts every URL as 23 characters (t.co). The text stays within 280
on that scale. The title is never cut and never given an ellipsis.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKEN_URL = "https://api.x.com/2/oauth2/token"
TWEETS_URL = "https://api.x.com/2/tweets"
USERS_ME_URL = "https://api.x.com/2/users/me"
MEDIA_URL = "https://api.x.com/2/media/upload"
MEDIA_SCOPE = "media.write"
# X names upload access "media" on a native app and "media.write" on a confidential app.
OAUTH_SCOPES = "tweet.read tweet.write users.read offline.access media.write"
OAUTH_SCOPES_MEDIA = "tweet.read tweet.write users.read offline.access media"
OAUTH_SCOPES_BASE = "tweet.read tweet.write users.read offline.access"
# One-shot upload is for images. Larger files use the chunked initialize/append/finalize calls.
SIMPLE_MEDIA_MAX = 5 * 1024 * 1024
NO_MEDIA_NOTICE = (
    "::notice::X token has no media.write scope, so this post uses the title, lead and link without a photo."
)
UPLOAD_DENIED_NOTICE = (
    "::notice::X refused the media upload (media.write). Posting the title, lead and link without a photo."
)
SITE = "https://trendingtesla.com"
DEFAULT_USERNAME = "TrendingTeslaCo"
SECRET_NAMES = (
    "X_CLIENT_ID",
    "X_CLIENT_SECRET",
    "X_REFRESH_TOKEN",
    "GH_SECRETS_TOKEN",
)
REFRESH_SAVE_ERROR = (
    "The refresh token rotated on X but failed to save to GitHub secrets. "
    "GH_SECRETS_TOKEN needs Actions Secrets Read & Write permission, and a new "
    "refresh token must be generated in the X Developer Console."
)
LIMIT = 280
TCO_LEN = 23
URL_RE = re.compile(r"https?://[^\s]+")
DANGLING = {
    "a", "an", "the", "and", "or", "but", "of", "to", "for", "with", "without", "that",
    "which", "who", "as", "at", "in", "on", "by", "from", "into", "over", "under",
    "after", "before", "about", "than", "so", "its", "their", "his", "her", "until",
    "while", "including", "because", "via", "per", "within", "during",
}
# A lead that does not fit is cut before one of these, or at a comma, so it stays one sentence.
CLAUSE_WORDS = DANGLING | {"and", "but", "or"}
ABBREV = {"mr", "mrs", "ms", "dr", "st", "vs", "inc", "ltd", "no", "u.s", "u.k", "jr", "sr"}


def basic_authorization(client_id, client_secret):
    """Authorization header for a confidential OAuth 2.0 client."""
    blob = f"{client_id}:{client_secret}".encode("utf-8")
    return "Basic " + base64.b64encode(blob).decode("ascii")


def refresh_form(refresh_token, scope=None, client_id=None):
    """application/x-www-form-urlencoded body. The refresh token is percent-encoded.

    scope defaults to the full set, including media.write. Pass an empty string
    to omit the scope field. client_id is set for a native public client, which
    does not send a Basic header.
    """
    if scope is None:
        scope = OAUTH_SCOPES
    fields = [
        ("grant_type", "refresh_token"),
        ("refresh_token", refresh_token),
    ]
    if client_id:
        fields.append(("client_id", client_id))
    if scope:
        fields.append(("scope", scope))
    return urllib.parse.urlencode(fields)


def credentials():
    return {name: os.environ.get(name, "").strip() for name in SECRET_NAMES}


def missing_secrets(creds=None):
    creds = credentials() if creds is None else creds
    return [name for name in SECRET_NAMES if not creds.get(name)]


def repository():
    return os.environ.get("GITHUB_REPOSITORY", "").strip()


def missing_for_refresh(creds=None):
    """Values without which a refresh must not be attempted.

    GH_SECRETS_TOKEN and GITHUB_REPOSITORY are required because the new refresh
    token has to be stored before the old one can be discarded. X invalidates
    the refresh token as soon as the token endpoint accepts it.
    """
    missing = missing_secrets(creds)
    if not repository():
        missing.append("GITHUB_REPOSITORY")
    return missing


def missing_secrets_warning(missing, action):
    return f"::warning::Missing X API secret(s): {', '.join(missing)}. {action}."


def expected_username():
    raw = os.environ.get("X_EXPECTED_USERNAME", "").strip().lstrip("@")
    return raw or DEFAULT_USERNAME


def same_username(actual, expected):
    return actual.strip().lstrip("@").lower() == expected.strip().lstrip("@").lower()


def status_url(tweet_id):
    return f"https://x.com/{expected_username()}/status/{tweet_id}"


def in_actions():
    return os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true"


def mask_value(value):
    """Register a value with GitHub Actions log masking. No-op outside Actions."""
    if not value or not in_actions():
        return
    text = str(value)
    lines = text.splitlines() if ("\n" in text or "\r" in text) else [text]
    for line in lines:
        if line:
            print(f"::add-mask::{line}", flush=True)


def mask_held_secrets(creds):
    for name in ("X_CLIENT_SECRET", "X_REFRESH_TOKEN", "GH_SECRETS_TOKEN"):
        mask_value(creds.get(name, ""))


def redact(text, creds, extra=()):
    """Remove secret values from text that is about to be printed."""
    values = []
    for name in SECRET_NAMES:
        value = creds.get(name, "") if creds else ""
        if len(value) >= 8:
            values.append(value)
    for value in extra or ():
        if value and len(str(value)) >= 8:
            values.append(str(value))
    client_id = creds.get("X_CLIENT_ID", "") if creds else ""
    client_secret = creds.get("X_CLIENT_SECRET", "") if creds else ""
    if client_id and client_secret:
        header = basic_authorization(client_id, client_secret)
        values.append(header)
        values.append(header[len("Basic "):])
    values = sorted(set(values), key=len, reverse=True)
    redacted = text
    for value in values:
        redacted = redacted.replace(value, "[redacted]")
        encoded = urllib.parse.quote(value, safe="")
        if encoded != value:
            redacted = redacted.replace(encoded, "[redacted]")
    return redacted


def public_body(body, creds, extra=(), limit=800):
    text = redact(body or "", creds, extra).replace("\r", " ").replace("\n", " ").strip()
    if not text:
        return "(empty body)"
    if len(text) > limit:
        return text[:limit] + "..."
    return text


def token_field(data, key):
    if not isinstance(data, dict):
        return ""
    value = data.get(key)
    if not isinstance(value, str):
        return ""
    return value.strip()


def token_secrets(body):
    """Access and refresh tokens found in a JSON body. Used only to redact."""
    try:
        data = json.loads(body)
    except ValueError:
        return []
    found = []
    for key in ("access_token", "refresh_token"):
        value = token_field(data, key)
        if value:
            found.append(value)
    return found


def is_duplicate(status, body):
    """X returns HTTP 403 when the post text was already published."""
    if status != 403 or not body:
        return False
    if "duplicate" in body.lower():
        return True
    try:
        data = json.loads(body)
    except ValueError:
        return False
    errors = data.get("errors") if isinstance(data, dict) else None
    if not isinstance(errors, list):
        return False
    return any(isinstance(err, dict) and err.get("code") == 187 for err in errors)


def open_request(req, creds, extra=()):
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read() if exc.fp is not None else b""
        return exc.code, raw.decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        return 0, redact(str(exc.reason), creds, extra)


def scope_rejected(status, body):
    """True when X refused the requested scope and did not rotate the refresh token."""
    if status != 400 or not body:
        return False
    try:
        data = json.loads(body)
    except ValueError:
        return False
    if not isinstance(data, dict) or "refresh_token" in data:
        return False
    error = str(data.get("error") or "")
    description = str(data.get("error_description") or "").lower()
    if error == "invalid_scope":
        return True
    return error == "invalid_request" and "scope" in description


def client_auth_failed(status, body):
    """True when X refused client authentication and did not rotate the refresh token."""
    if status not in (400, 401, 403) or not body:
        return False
    try:
        data = json.loads(body)
    except ValueError:
        return status in (401, 403)
    if not isinstance(data, dict) or "refresh_token" in data or token_field(data, "access_token"):
        return False
    error = str(data.get("error") or "")
    if error in ("invalid_client", "unauthorized_client"):
        return True
    return status in (401, 403) and error != "invalid_scope"


def token_request(creds, scope=None, basic=True):
    form = refresh_form(
        creds["X_REFRESH_TOKEN"],
        scope,
        client_id=None if basic else creds.get("X_CLIENT_ID", ""),
    )
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }
    if basic:
        headers["Authorization"] = basic_authorization(creds["X_CLIENT_ID"], creds["X_CLIENT_SECRET"])
    req = urllib.request.Request(
        TOKEN_URL,
        data=form.encode("utf-8"),
        headers=headers,
        method="POST",
    )
    return open_request(req, creds)


def api_request(method, url, access_token, creds, body=None, extra=()):
    """Bearer request. `body` is JSON. The access token is not logged."""
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    return open_request(req, creds, [access_token, *(extra or ())])


def save_refresh_token(token, repo, gh_token, creds, extra):
    """Write X_REFRESH_TOKEN with `gh secret set`. The token is stdin, never argv.

    Returns False when the rotated token could not be stored. Callers must not
    call the X API after that: the next run would present a dead refresh token.
    """
    if not token or not repo or not gh_token:
        print(f"::error::{REFRESH_SAVE_ERROR}")
        return False
    env = os.environ.copy()
    env.pop("GITHUB_TOKEN", None)
    env["GH_TOKEN"] = gh_token
    try:
        result = subprocess.run(
            ["gh", "secret", "set", "X_REFRESH_TOKEN", "--repo", repo],
            input=token,
            text=True,
            encoding="utf-8",
            capture_output=True,
            env=env,
        )
    except OSError as exc:
        detail = redact(str(exc), creds, extra).replace("\r", " ").replace("\n", " ").strip()
        suffix = f" {detail}" if detail else ""
        print(f"::error::{REFRESH_SAVE_ERROR}{suffix}")
        return False
    if result.returncode != 0:
        detail = " ".join(part.strip() for part in (result.stderr, result.stdout) if part and part.strip())
        detail = redact(detail, creds, extra).replace("\r", " ").replace("\n", " ").strip()
        suffix = f" {detail[:300]}" if detail else ""
        print(f"::error::{REFRESH_SAVE_ERROR}{suffix}")
        return False
    return True


def granted_scope(data):
    """Scope string from a token response. None when the field was omitted."""
    if not isinstance(data, dict) or "scope" not in data:
        return None
    raw = data.get("scope")
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, list):
        return " ".join(str(part).strip() for part in raw if str(part).strip())
    return ""


def has_media_write(scope):
    """True when this grant can upload media. X reports that as media or media.write."""
    granted = set(str(scope or "").replace(",", " ").split())
    return "media.write" in granted or "media" in granted


def refresh_access_token(creds, action):
    """Refresh once. Persist a new refresh token before returning.

    Returns (access_token, extra_secrets, exit_code, scope).
    access_token is None when the caller must stop. exit_code 0 with no token
    means the refresh was refused because a required value was missing.
    exit_code 1 means the token endpoint or the secret save failed.
    On failure the access token is dropped so the caller cannot post.
    scope is None when the token response did not include a scope field.
    The refresh asks for media.write, then for the native-app scope media.
    A token with neither is refreshed once more with the previous scopes.
    A native public client has no secret on the token request: if Basic auth
    is rejected, the same refresh token is sent again with client_id in the
    form body. A rejected scope or client does not rotate the refresh token.
    """
    missing = missing_for_refresh(creds)
    if missing:
        print(missing_secrets_warning(missing, action))
        return None, [], 0, None
    mask_held_secrets(creds)
    basic = True
    status, body = token_request(creds, OAUTH_SCOPES, basic=True)
    if client_auth_failed(status, body):
        print("::notice::X rejected Basic client authentication. Refreshing with client_id in the form body.")
        basic = False
        status, body = token_request(creds, OAUTH_SCOPES, basic=False)
    if scope_rejected(status, body):
        print("::notice::X refresh rejected media.write. Retrying with the media scope.")
        status, body = token_request(creds, OAUTH_SCOPES_MEDIA, basic=basic)
    if scope_rejected(status, body):
        print("::notice::X refresh rejected the media scope. Retrying with the previous scopes.")
        status, body = token_request(creds, OAUTH_SCOPES_BASE, basic=basic)
    if status == 0:
        print(f"::error::X token request failed: {body}")
        return None, [], 1, None
    if not (200 <= status < 300):
        leaked = token_secrets(body)
        for value in leaked:
            mask_value(value)
        print(f"::error::X token HTTP {status}: {public_body(body, creds, leaked)}")
        return None, leaked, 1, None
    try:
        data = json.loads(body)
    except ValueError:
        print(f"::error::X token response was not JSON: {public_body(body, creds)}")
        return None, [], 1, None
    if basic:
        print("::notice::X refresh used Basic client authentication.")
    else:
        print("::notice::X refresh used client_id in the form body.")
    access = token_field(data, "access_token")
    rotated = token_field(data, "refresh_token")
    scope = granted_scope(data)
    mask_value(access)
    mask_value(rotated)
    extra = [value for value in (access, rotated) if value]
    if rotated:
        # Save before GET /2/users/me, media upload, or POST /2/tweets. The old token is already dead.
        if not save_refresh_token(rotated, repository(), creds.get("GH_SECRETS_TOKEN", ""), creds, extra):
            return None, extra, 1, None
        print("::notice::Saved rotated X_REFRESH_TOKEN to GitHub repository secrets")
    else:
        print(
            "::warning::X token response did not include a new refresh_token. "
            "The stored X_REFRESH_TOKEN was left unchanged."
        )
    if not access:
        print(f"::error::X token response had no access_token: {public_body(body, creds, extra)}")
        return None, extra, 1, None
    return access, extra, 0, scope


def char_weight(ch):
    if ord(ch) > 0xFFFF or unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def x_length(text):
    """Characters as X counts them: each http(s) URL weighs 23, the t.co length."""
    text = unicodedata.normalize("NFC", text)
    total = 0
    pos = 0
    for match in URL_RE.finditer(text):
        total += sum(char_weight(ch) for ch in text[pos:match.start()])
        total += TCO_LEN
        pos = match.end()
    total += sum(char_weight(ch) for ch in text[pos:])
    return total


def article_url(slug):
    return f"{SITE}/{slug}/"


def clean_space(text):
    return re.sub(r"\s+", " ", text or "").strip()


def lead_source(article):
    en = article.get("en") or {}
    description = clean_space(en.get("description") or "")
    if description:
        return description
    body = re.sub(r"<[^>]+>", " ", en.get("body") or "")
    return clean_space(body)


def _is_abbreviation(token):
    bare = token.strip(".").lower()
    if bare in ABBREV or token.strip(".").lower() in ABBREV:
        return True
    return len(token) == 1 and token.isalpha()


def first_sentence(text):
    """The first sentence. Decimals, initials and a short abbreviation list stay intact."""
    text = clean_space(text)
    if not text:
        return ""
    for match in re.finditer(r"[.!?]", text):
        i = match.start()
        mark = text[i]
        if mark == "." and i > 0 and i + 1 < len(text) and text[i - 1].isdigit() and text[i + 1].isdigit():
            continue
        token = re.split(r"\s+", text[:i])[-1] if text[:i] else ""
        if mark == "." and _is_abbreviation(token):
            continue
        rest = text[i + 1:]
        if rest == "" or rest.startswith(" "):
            return text[:i + 1].strip()
    return text


def _finish(chunk, budget):
    chunk = chunk.rstrip(" ,;:-–—\"'")
    while True:
        parts = chunk.split()
        if len(parts) <= 1:
            break
        last = parts[-1].lower().strip(".,;:!?\"'")
        if last in DANGLING:
            chunk = " ".join(parts[:-1]).rstrip(" ,;:-–—\"'")
            continue
        break
    if not chunk:
        return ""
    if chunk[-1] not in ".!?":
        if x_length(chunk + ".") <= budget:
            chunk += "."
        else:
            return ""
    if x_length(chunk) <= budget:
        return chunk
    return ""


def _best_cut(chunks, budget):
    best = ""
    for chunk in chunks:
        done = _finish(chunk, budget)
        if len(done) >= 60 and len(done) > len(best):
            best = done
    return best


def _clause_cut(text, budget):
    """Prefer a comma, semicolon or colon. Otherwise cut before a joining word."""
    marks = []
    for index, mark in enumerate(text):
        if mark not in ",;:":
            continue
        if mark == "," and index > 0 and index + 1 < len(text) and text[index - 1].isdigit() and text[index + 1].isdigit():
            continue
        marks.append(text[:index])
    punched = _best_cut(marks, budget)
    if punched:
        return punched
    words = text.split()
    pieces = []
    for count in range(1, len(words)):
        token = words[count].lower().strip(".,;:!?\"'")
        if token in CLAUSE_WORDS and token not in {"that", "which", "who"}:
            pieces.append(" ".join(words[:count]))
    return _best_cut(pieces, budget)


def trim_sentence(text, budget):
    """Shorten inside `budget` on a clause boundary. No ellipsis. The title is not touched here."""
    text = clean_space(text)
    if budget <= 0 or not text:
        return ""
    if x_length(text) <= budget:
        if text[-1] in ".!?":
            return text
        if x_length(text + ".") <= budget:
            return text + "."
    clause = _clause_cut(text, budget)
    if clause:
        return clause
    words = text.split()
    best = ""
    for count in range(1, len(words) + 1):
        candidate = _finish(" ".join(words[:count]), budget)
        if candidate:
            best = candidate
        elif best:
            break
    return best


def join_post(title, lead, url):
    parts = [title]
    if lead:
        parts.append(lead)
    parts.append(url)
    return "\n\n".join(parts)


def lead_budget(title, url):
    return LIMIT - x_length(join_post(title, "", url)) - 2


def _title_lead(article):
    en = article.get("en") or {}
    title = clean_space(en.get("title") or "")
    slug = clean_space(article.get("slug") or "")
    if not title or not slug:
        raise ValueError("article needs an English title and a slug")
    return title, slug, first_sentence(lead_source(article))


def _fit_lead(title, lead, budget):
    if lead and x_length(lead) > budget:
        lead = trim_sentence(lead, budget)
        if len(lead) < 40:
            lead = ""
    return lead


def compose(article):
    """Fallback post: English title, one-sentence lead, and the article URL. Title is never ellipsized."""
    title, slug, lead = _title_lead(article)
    url = article_url(slug)
    lead = _fit_lead(title, lead, lead_budget(title, url))
    text = join_post(title, lead, url)
    if x_length(text) > LIMIT:
        text = join_post(title, "", url)
    return text


def compose_native(article):
    """Main post when a photo is attached: title and one sentence, no link."""
    title, _slug, lead = _title_lead(article)
    budget = LIMIT - x_length(title) - 2
    lead = _fit_lead(title, without_links(lead), budget)
    text = title if not lead else f"{title}\n\n{lead}"
    if x_length(text) > LIMIT:
        text = title
    return text


def compose_reply(article):
    """Self-reply that carries the only link."""
    _title, slug, _lead = _title_lead(article)
    return f"Full story: {article_url(slug)}"


def without_links(text):
    return clean_space(URL_RE.sub(" ", text or ""))


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def is_commit(root, sha):
    if not sha or set(sha) <= {"0"}:
        return False
    return git(root, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0


def _names(root, args):
    result = git(root, *args)
    if result.returncode != 0:
        print(f"::warning::git {' '.join(args)} failed: {result.stderr.strip()[:200]}", file=sys.stderr)
        return []
    return [line for line in result.stdout.splitlines() if line]


def added_in_commit(root, sha):
    return [path for path in _names(root, [
        "diff-tree", "--root", "-m", "--diff-filter=A", "--no-commit-id", "--name-only", "-r", sha, "--", "content/articles",
    ]) if path.endswith(".json")]


def push_commits(event):
    ids = []
    for item in event.get("commits") or []:
        sha = item.get("id") if isinstance(item, dict) else item
        if sha:
            ids.append(sha)
    return ids


def added_article_files(root, before, head, commits):
    """Article JSON files added between before and head. Edits are left out (`--diff-filter=A`)."""
    root = Path(root)
    if is_commit(root, before) and is_commit(root, head):
        paths = _names(root, ["diff", "--name-only", "--diff-filter=A", before, head, "--", "content/articles"])
    else:
        print("::warning::Push base is missing or not in this checkout; using the commits in the push", file=sys.stderr)
        shas = [sha for sha in commits if is_commit(root, sha)]
        if not shas and is_commit(root, head):
            shas = [head]
            print("::warning::No commit list on the push event; looking at the tip commit only", file=sys.stderr)
        paths = []
        for sha in shas:
            paths.extend(added_in_commit(root, sha))
    found = []
    for path in paths:
        if path.endswith(".json") and path.startswith("content/articles/") and (root / path).is_file():
            found.append(path)
    return list(dict.fromkeys(found))


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def articles_from_files(root, paths):
    articles = []
    for path in paths:
        file = Path(root) / path
        try:
            article = load_json(file)
        except (OSError, ValueError) as exc:
            print(f"::warning::skip {path}: {exc}")
            continue
        if not article.get("slug") or not (article.get("en") or {}).get("title"):
            print(f"::warning::skip {path}: missing slug or English title")
            continue
        articles.append(article)
    return articles


def find_by_slug(root, slug):
    hits = []
    folder = Path(root) / "content/articles"
    if not folder.is_dir():
        return None
    for file in sorted(folder.glob("*.json")):
        try:
            article = load_json(file)
        except (OSError, ValueError):
            continue
        if article.get("slug") == slug:
            hits.append(article)
    return hits[-1] if hits else None


def event_payload():
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        return {}
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def push_articles(root):
    event = event_payload()
    before = os.environ.get("BEFORE") or event.get("before") or os.environ.get("GITHUB_EVENT_BEFORE") or ""
    head = os.environ.get("AFTER") or os.environ.get("GITHUB_SHA") or event.get("after") or "HEAD"
    paths = added_article_files(root, before, head, push_commits(event))
    return articles_from_files(root, paths)


_HERO_CACHE = {}


def hero_file(article):
    """Hero photo on disk, or None when this article has no real photo."""
    slug = clean_space((article or {}).get("slug") or "")
    if not slug:
        return None
    if slug in _HERO_CACHE:
        return _HERO_CACHE[slug]
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import build as site
    path = site.hero_files().get(slug)
    _HERO_CACHE[slug] = path
    return path


def media_type_for(path):
    return {".png": "image/png", ".webp": "image/webp"}.get(path.suffix.lower(), "image/jpeg")


def encode_multipart(fields, filename, content_type, payload):
    boundary = "ttx" + os.urandom(8).hex()
    chunks = []
    for name, value in fields:
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8")
        )
    safe_name = filename.replace('"', "").replace("\r", "").replace("\n", "") or "photo.jpg"
    chunks.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="media"; filename="{safe_name}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
    )
    chunks.append(payload)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), boundary


def bearer_request(method, url, access_token, creds, data=None, content_type=None, extra=()):
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    return open_request(req, creds, [access_token, *(extra or ())])


def media_id_from(body):
    try:
        data = json.loads(body)
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    block = data.get("data") if isinstance(data.get("data"), dict) else data
    if not isinstance(block, dict):
        return ""
    value = block.get("id") or block.get("media_id_string") or block.get("media_id") or ""
    return str(value).strip()


def upload_outcome(status, body, creds, extra):
    """(media_id, denied). denied is a 401 or 403, which means the token cannot upload."""
    secrets = list(extra or ())
    if status == 0:
        print(f"::warning::X media upload failed: {body}")
        return "", False
    if status in (401, 403):
        return "", True
    if not (200 <= status < 300):
        print(f"::warning::X media upload HTTP {status}: {public_body(body, creds, secrets)}")
        return "", False
    media_id = media_id_from(body)
    if not media_id:
        print(f"::warning::X media upload HTTP {status}: response had no media id: {public_body(body, creds, secrets)}")
        return "", False
    return media_id, False


def upload_simple(name, payload, content_type, access, creds, extra):
    body, boundary = encode_multipart(
        (("media_category", "tweet_image"), ("media_type", content_type)),
        name, content_type, payload,
    )
    status, raw = bearer_request(
        "POST", MEDIA_URL, access, creds, body,
        f"multipart/form-data; boundary={boundary}", extra,
    )
    return upload_outcome(status, raw, creds, [access, *(extra or ())])


def upload_chunked(name, payload, content_type, access, creds, extra):
    status, raw = api_request("POST", MEDIA_URL + "/initialize", access, creds, {
        "media_type": content_type,
        "total_bytes": len(payload),
        "media_category": "tweet_image",
    }, extra)
    media_id, denied = upload_outcome(status, raw, creds, [access, *(extra or ())])
    if denied or not media_id:
        return "", denied
    offset = 0
    segment = 0
    chunk = 4 * 1024 * 1024
    while offset < len(payload):
        piece = payload[offset:offset + chunk]
        body, boundary = encode_multipart((("segment_index", str(segment)),), name, content_type, piece)
        status, raw = bearer_request(
            "POST", f"{MEDIA_URL}/{media_id}/append", access, creds, body,
            f"multipart/form-data; boundary={boundary}", extra,
        )
        if status in (401, 403):
            return "", True
        if not (200 <= status < 300):
            print(f"::warning::X media append HTTP {status}: {public_body(raw, creds, [access, *(extra or ())])}")
            return "", False
        offset += len(piece)
        segment += 1
    status, raw = bearer_request("POST", f"{MEDIA_URL}/{media_id}/finalize", access, creds, extra=extra)
    if status in (401, 403):
        return "", True
    if not (200 <= status < 300):
        print(f"::warning::X media finalize HTTP {status}: {public_body(raw, creds, [access, *(extra or ())])}")
        return "", False
    final_id = media_id_from(raw) or media_id
    return final_id, False


def upload_media(path, access, creds, extra):
    payload = Path(path).read_bytes()
    content_type = media_type_for(Path(path))
    name = Path(path).name
    if len(payload) <= SIMPLE_MEDIA_MAX:
        return upload_simple(name, payload, content_type, access, creds, extra)
    return upload_chunked(name, payload, content_type, access, creds, extra)


def show_post(article):
    photo = hero_file(article)
    print(f"slug: {article['slug']}")
    if photo:
        text = compose_native(article)
        reply = compose_reply(article)
        print("::notice::Without media.write this run posts the title, lead and link, and attaches no photo.")
        print(f"photo: {photo}")
        print(f"POST {MEDIA_URL}")
        print(f"x_length: {x_length(text)}/{LIMIT}")
        print(text)
        print(f"POST {TWEETS_URL}")
        print(json.dumps({"text": text, "media": {"media_ids": ["<hero>"]}}, ensure_ascii=False))
        print(f"x_length: {x_length(reply)}/{LIMIT}")
        print(reply)
        print(f"POST {TWEETS_URL}")
        print(json.dumps({"text": reply, "reply": {"in_reply_to_tweet_id": "<main>"}}, ensure_ascii=False))
        return text
    text = compose(article)
    print(f"::notice::No hero photo for {article.get('slug')}. Posting the title, lead and link without a photo.")
    print(f"x_length: {x_length(text)}/{LIMIT}")
    print(text)
    print(f"POST {TWEETS_URL}")
    print(json.dumps({"text": text}, ensure_ascii=False))
    return text


def send_tweet(payload, access_token, creds, slug, extra=()):
    """POST /2/tweets. Returns (ok, tweet_id). A duplicate is ok with an empty id."""
    status, body = api_request("POST", TWEETS_URL, access_token, creds, payload, extra)
    secrets = [access_token, *(extra or ())]
    if status == 0:
        print(f"::error::X API request failed for {slug}: {body}")
        return False, ""
    if is_duplicate(status, body):
        print(f"::warning::X API HTTP 403 duplicate content for {slug}: {public_body(body, creds, secrets)}")
        return True, ""
    if not (200 <= status < 300):
        print(f"::error::X API HTTP {status} for {slug}: {public_body(body, creds, secrets)}")
        return False, ""
    try:
        tweet_id = str(json.loads(body)["data"]["id"])
    except (ValueError, KeyError, TypeError):
        print(f"::error::X API HTTP {status} for {slug}: response had no tweet id: {public_body(body, creds, secrets)}")
        return False, ""
    if not tweet_id:
        print(f"::error::X API HTTP {status} for {slug}: response had no tweet id: {public_body(body, creds, secrets)}")
        return False, ""
    print(f"::notice::{status_url(tweet_id)}")
    return True, tweet_id


def publish(text, access_token, creds, slug, extra=()):
    ok, _tweet_id = send_tweet({"text": text}, access_token, creds, slug, extra)
    return ok


def prepare(articles):
    prepared = []
    failed = 0
    for article in articles:
        slug = article.get("slug") or ""
        try:
            linked = compose(article)
            native = compose_native(article)
        except ValueError as exc:
            print(f"::warning::skip {slug}: {exc}")
            failed += 1
            continue
        if x_length(linked) > LIMIT and x_length(native) > LIMIT:
            longest = linked if x_length(linked) >= x_length(native) else native
            print(f"::warning::skip {slug}: post is {x_length(longest)} > {LIMIT}")
            failed += 1
            continue
        prepared.append(article)
    return prepared, failed


def post_article(article, access, creds, extra, state):
    slug = article.get("slug") or ""
    photo = hero_file(article) if state["media"] else None
    if state["media"] and photo:
        media_id, denied = upload_media(photo, access, creds, extra)
        if media_id:
            text = compose_native(article)
            if x_length(text) > LIMIT:
                print(f"::warning::skip {slug}: post is {x_length(text)} > {LIMIT}")
                return False
            print(f"slug: {slug}")
            print(f"x_length: {x_length(text)}/{LIMIT}")
            ok, tweet_id = send_tweet(
                {"text": text, "media": {"media_ids": [media_id]}},
                access, creds, slug, extra,
            )
            if not ok:
                return False
            if not tweet_id:
                return True
            reply = compose_reply(article)
            print(f"x_length: {x_length(reply)}/{LIMIT}")
            ok, _reply_id = send_tweet(
                {"text": reply, "reply": {"in_reply_to_tweet_id": tweet_id}},
                access, creds, slug, extra,
            )
            return ok
        if denied and not state["told"]:
            print(UPLOAD_DENIED_NOTICE)
            state["told"] = True
            state["media"] = False
        elif denied:
            state["media"] = False
        else:
            print(f"::warning::X media upload failed for {slug}. Posting the title, lead and link without a photo.")
    elif state["media"] and not photo:
        print(f"::notice::No hero photo for {slug}. Posting the title, lead and link without a photo.")
    text = compose(article)
    if x_length(text) > LIMIT:
        print(f"::warning::skip {slug}: post is {x_length(text)} > {LIMIT}")
        return False
    print(f"slug: {slug}")
    print(f"x_length: {x_length(text)}/{LIMIT}")
    return publish(text, access, creds, slug, extra)


def deliver(articles):
    creds = credentials()
    if missing_for_refresh(creds):
        _access, _extra, code, _scope = refresh_access_token(creds, "Skipping X")
        return code
    prepared, failed = prepare(articles)
    if not prepared:
        return 1 if failed else 0
    access, extra, code, scope = refresh_access_token(creds, "Skipping X")
    if not access:
        return code
    # The page wait is after the refresh. A run created during the wait then
    # reads the rotated X_REFRESH_TOKEN instead of the token this run discards.
    wait_for_deploy()
    allow_media = scope is None or has_media_write(scope)
    state = {"media": allow_media, "told": False}
    if scope is not None and not allow_media:
        print(NO_MEDIA_NOTICE)
        state["told"] = True
    for article in prepared:
        if not post_article(article, access, creds, extra, state):
            failed += 1
    return 1 if failed else 0


def run_check_auth(dry, slug):
    creds = credentials()
    if dry:
        missing = missing_secrets(creds)
        if missing:
            print(missing_secrets_warning(missing, "Cannot check X auth"))
            return 0
        if slug:
            print("::notice::check_auth is set, so this run only verifies the account and does not post")
        print(f"::notice::Dry run: would GET {USERS_ME_URL} and post nothing")
        return 0
    if not missing_for_refresh(creds) and slug:
        print("::notice::check_auth is set, so this run only verifies the account and does not post")
    access, extra, code, _scope = refresh_access_token(creds, "Cannot check X auth")
    if not access:
        return code
    status, body = api_request("GET", USERS_ME_URL, access, creds, extra=extra)
    if status == 0:
        print(f"::error::X API request failed: {body}")
        return 1
    if not (200 <= status < 300):
        print(f"::error::X API HTTP {status}: {public_body(body, creds, [access, *extra])}")
        return 1
    try:
        data = json.loads(body)["data"]
        username = str(data["username"])
        user_id = str(data["id"])
    except (ValueError, KeyError, TypeError):
        print(f"::error::X API HTTP {status}: response had no username: {public_body(body, creds, [access, *extra])}")
        return 1
    handle = username.strip().lstrip("@")
    print(f"username: @{handle}")
    print(f"id: {user_id}")
    expected = expected_username()
    if not same_username(handle, expected):
        print(f"::error::Authenticated as @{handle} (id {user_id}), expected @{expected}")
        return 1
    print(f"::notice::X auth OK for @{handle}")
    return 0


def wait_for_deploy():
    raw = os.environ.get("X_POST_WAIT", "0").strip() or "0"
    try:
        seconds = int(raw)
    except ValueError:
        seconds = 0
    if seconds > 0:
        print(f"::notice::Waiting {seconds}s so Cloudflare can publish the new page")
        time.sleep(seconds)


def truthy(value):
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Post new articles to X.")
    parser.add_argument("--slug", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check-auth", action="store_true")
    args = parser.parse_args(argv)
    slug = (args.slug or os.environ.get("INPUT_SLUG") or "").strip()
    dry = args.dry_run or truthy(os.environ.get("INPUT_DRY_RUN"))
    check_auth = args.check_auth or truthy(os.environ.get("INPUT_CHECK_AUTH"))
    return slug, dry, check_auth


def main(argv=None):
    slug, dry, check_auth = parse_args(None if argv is None else argv)
    if check_auth:
        return run_check_auth(dry, slug)
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    if slug:
        article = find_by_slug(ROOT, slug)
        if not article:
            print(f"::error::No article with slug {slug}")
            return 1
        articles = [article]
    elif event_name == "push" or os.environ.get("BEFORE", "").strip():
        # A stale snapshot re-dispatches the push as workflow_dispatch and passes
        # the original before/after SHAs. That run still posts the added articles.
        articles = push_articles(ROOT)
    else:
        print("::notice::No article slug and this is not a push; nothing to post")
        return 0
    if not articles:
        print("::notice::No newly added articles to post to X")
        return 0
    if dry:
        missing = missing_secrets()
        if missing:
            print(missing_secrets_warning(missing, "Dry run only, nothing sent"))
        for article in articles:
            show_post(article)
        return 0
    return deliver(articles)


if __name__ == "__main__":
    sys.exit(main())
