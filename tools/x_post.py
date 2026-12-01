#!/usr/bin/env python3
"""Post a new article to X with the X API v2.

POST https://api.x.com/2/tweets
Authorization is OAuth 1.0a User Context (HMAC-SHA1), signed with the stdlib.
The account is @TrendingTeslaCo.

Runs from GitHub Actions on a push to main, and by hand:

  python3 tools/x_post.py                         # push: only newly added content/articles/*.json
  python3 tools/x_post.py --slug <slug>           # post one article on demand
  python3 tools/x_post.py --slug <slug> --dry-run # print the post and the JSON body, send nothing
  python3 tools/x_post.py --check-auth            # GET /2/users/me, confirm the handle, send no post

A push posts a file only when `git diff --diff-filter=A` shows it was added. An edit of an
article that is already on main is not posted again.

Needs X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, and X_ACCESS_TOKEN_SECRET. If any of those
is missing, this prints a ::warning:: naming each missing secret and exits 0, so a push
stays green until the secrets exist.

`--check-auth` calls GET https://api.x.com/2/users/me and prints the username and id.
It confirms the handle matches X_EXPECTED_USERNAME (default TrendingTeslaCo, case-insensitive)
and does not post. Posting itself sends {"text": "..."} and does not call /2/users/me,
because that read can 403 on a plan that is still allowed to create posts.

ops/videos-paused is not read. Pausing YouTube and Shorts does not pause this post.

The post is the English title, one sentence from the English description, and the live URL.
No byline and no personal name is added. X counts every URL as 23 characters (t.co).
The text stays within 280 on that scale. The title is never cut and never given an ellipsis.
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TWEETS_URL = "https://api.x.com/2/tweets"
USERS_ME_URL = "https://api.x.com/2/users/me"
SITE = "https://trendingtesla.com"
DEFAULT_USERNAME = "TrendingTeslaCo"
SECRET_NAMES = (
    "X_API_KEY",
    "X_API_SECRET",
    "X_ACCESS_TOKEN",
    "X_ACCESS_TOKEN_SECRET",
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


def percent_encode(value):
    """RFC 3986 encoding for OAuth (RFC 5849 section 3.6). Space is %20, not +."""
    return urllib.parse.quote(str(value), safe="")


def base_string_uri(url):
    """Scheme, host, and path. No query. Default ports 80 and 443 are omitted."""
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    else:
        netloc = host
    path = parts.path or "/"
    return f"{scheme}://{netloc}{path}"


def normalized_parameters(pairs):
    """RFC 5849 section 3.4.1.3.2. `pairs` are decoded (name, value) tuples."""
    encoded = sorted((percent_encode(key), percent_encode(value)) for key, value in pairs)
    return "&".join(f"{key}={value}" for key, value in encoded)


def signature_base_string(method, url, params):
    """METHOD & percent(base URI) & percent(normalized params).

    Query parameters on `url` are included. `params` are extra decoded pairs
    (the OAuth parameters, and form fields when the body is form-encoded).
    A JSON body is not a form body and must not be passed in `params`.
    """
    query = urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query, keep_blank_values=True)
    pairs = list(query)
    pairs.extend(params)
    return "&".join([
        method.upper(),
        percent_encode(base_string_uri(url)),
        percent_encode(normalized_parameters(pairs)),
    ])


def signing_key(consumer_secret, token_secret):
    return percent_encode(consumer_secret) + "&" + percent_encode(token_secret or "")


def hmac_sha1_signature(base, consumer_secret, token_secret):
    key = signing_key(consumer_secret, token_secret)
    digest = hmac.new(key.encode("utf-8"), base.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def authorization_header(oauth_params):
    """OAuth header. Parameter values are percent-encoded; oauth_signature is included."""
    parts = []
    for key in sorted(oauth_params):
        parts.append(f'{percent_encode(key)}="{percent_encode(oauth_params[key])}"')
    return "OAuth " + ", ".join(parts)


def oauth_parameters(creds, timestamp, nonce):
    return [
        ("oauth_consumer_key", creds["X_API_KEY"]),
        ("oauth_nonce", str(nonce)),
        ("oauth_signature_method", "HMAC-SHA1"),
        ("oauth_timestamp", str(timestamp)),
        ("oauth_token", creds["X_ACCESS_TOKEN"]),
        ("oauth_version", "1.0"),
    ]


def signed_oauth_params(method, url, creds, timestamp, nonce):
    params = oauth_parameters(creds, timestamp, nonce)
    base = signature_base_string(method, url, params)
    signature = hmac_sha1_signature(base, creds["X_API_SECRET"], creds["X_ACCESS_TOKEN_SECRET"])
    signed = dict(params)
    signed["oauth_signature"] = signature
    return signed


def credentials():
    return {name: os.environ.get(name, "").strip() for name in SECRET_NAMES}


def missing_secrets(creds=None):
    creds = credentials() if creds is None else creds
    return [name for name in SECRET_NAMES if not creds.get(name)]


def missing_secrets_warning(missing, action):
    return f"::warning::Missing X API secret(s): {', '.join(missing)}. {action}."


def expected_username():
    raw = os.environ.get("X_EXPECTED_USERNAME", "").strip().lstrip("@")
    return raw or DEFAULT_USERNAME


def same_username(actual, expected):
    return actual.strip().lstrip("@").lower() == expected.strip().lstrip("@").lower()


def status_url(tweet_id):
    return f"https://x.com/{expected_username()}/status/{tweet_id}"


def redact(text, creds):
    """Remove secret values from text that is about to be printed."""
    values = [
        creds.get(name, "")
        for name in SECRET_NAMES
        if len(creds.get(name, "")) >= 8
    ]
    values = sorted(set(values), key=len, reverse=True)
    redacted = text
    for value in values:
        redacted = redacted.replace(value, "[redacted]")
        encoded = percent_encode(value)
        if encoded != value:
            redacted = redacted.replace(encoded, "[redacted]")
    return redacted


def public_body(body, creds, limit=800):
    text = redact(body or "", creds).replace("\r", " ").replace("\n", " ").strip()
    if not text:
        return "(empty body)"
    if len(text) > limit:
        return text[:limit] + "..."
    return text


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


def api_request(method, url, creds, body=None, timestamp=None, nonce=None):
    """Signed request. `body` is JSON and is not part of the OAuth signature."""
    if timestamp is None:
        timestamp = int(time.time())
    if nonce is None:
        nonce = secrets.token_hex(16)
    signed = signed_oauth_params(method, url, creds, timestamp, nonce)
    headers = {
        "Authorization": authorization_header(signed),
        "Accept": "application/json",
    }
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read() if exc.fp is not None else b""
        return exc.code, raw.decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        return 0, redact(str(exc.reason), creds)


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


def compose(article):
    """English title, one-sentence lead, and the article URL. Title is never ellipsized."""
    en = article.get("en") or {}
    title = clean_space(en.get("title") or "")
    slug = clean_space(article.get("slug") or "")
    if not title or not slug:
        raise ValueError("article needs an English title and a slug")
    url = article_url(slug)
    lead = first_sentence(lead_source(article))
    budget = lead_budget(title, url)
    if lead and x_length(lead) > budget:
        lead = trim_sentence(lead, budget)
        if len(lead) < 40:
            lead = ""
    text = join_post(title, lead, url)
    if x_length(text) > LIMIT:
        text = join_post(title, "", url)
    return text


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


def show_post(article):
    text = compose(article)
    print(f"slug: {article['slug']}")
    print(f"x_length: {x_length(text)}/{LIMIT}")
    print(text)
    print(f"POST {TWEETS_URL}")
    print(json.dumps({"text": text}, ensure_ascii=False))
    return text


def publish(text, creds, slug):
    status, body = api_request("POST", TWEETS_URL, creds, {"text": text})
    if status == 0:
        print(f"::error::X API request failed for {slug}: {body}")
        return False
    if is_duplicate(status, body):
        print(f"::warning::X API HTTP 403 duplicate content for {slug}: {public_body(body, creds)}")
        return True
    if not (200 <= status < 300):
        print(f"::error::X API HTTP {status} for {slug}: {public_body(body, creds)}")
        return False
    try:
        tweet_id = str(json.loads(body)["data"]["id"])
    except (ValueError, KeyError, TypeError):
        print(f"::error::X API HTTP {status} for {slug}: response had no tweet id: {public_body(body, creds)}")
        return False
    if not tweet_id:
        print(f"::error::X API HTTP {status} for {slug}: response had no tweet id: {public_body(body, creds)}")
        return False
    print(f"::notice::{status_url(tweet_id)}")
    return True


def deliver(articles):
    creds = credentials()
    missing = missing_secrets(creds)
    if missing:
        print(missing_secrets_warning(missing, "Skipping X"))
        return 0
    failed = 0
    for article in articles:
        slug = article.get("slug") or ""
        try:
            text = compose(article)
        except ValueError as exc:
            print(f"::warning::skip {slug}: {exc}")
            failed += 1
            continue
        if x_length(text) > LIMIT:
            print(f"::warning::skip {slug}: post is {x_length(text)} > {LIMIT}")
            failed += 1
            continue
        print(f"slug: {slug}")
        print(f"x_length: {x_length(text)}/{LIMIT}")
        if not publish(text, creds, slug):
            failed += 1
    return 1 if failed else 0


def run_check_auth(dry, slug):
    creds = credentials()
    missing = missing_secrets(creds)
    if missing:
        print(missing_secrets_warning(missing, "Cannot check X auth"))
        return 0
    if slug:
        print("::notice::check_auth is set, so this run only verifies the account and does not post")
    if dry:
        print(f"::notice::Dry run: would GET {USERS_ME_URL} and post nothing")
        return 0
    status, body = api_request("GET", USERS_ME_URL, creds)
    if status == 0:
        print(f"::error::X API request failed: {body}")
        return 1
    if not (200 <= status < 300):
        print(f"::error::X API HTTP {status}: {public_body(body, creds)}")
        return 1
    try:
        data = json.loads(body)["data"]
        username = str(data["username"])
        user_id = str(data["id"])
    except (ValueError, KeyError, TypeError):
        print(f"::error::X API HTTP {status}: response had no username: {public_body(body, creds)}")
        return 1
    print(f"username: @{username.lstrip('@')}")
    print(f"id: {user_id}")
    expected = expected_username()
    if not same_username(username, expected):
        print(f"::error::Authenticated as @{username.lstrip('@')} (id {user_id}), expected @{expected}")
        return 1
    print(f"::notice::Authenticated as @{username.lstrip('@')} (id {user_id})")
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
    elif event_name == "push":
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
    missing = missing_secrets()
    if missing:
        print(missing_secrets_warning(missing, "Skipping X"))
        return 0
    wait_for_deploy()
    return deliver(articles)


if __name__ == "__main__":
    sys.exit(main())
