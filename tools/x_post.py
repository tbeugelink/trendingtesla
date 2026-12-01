#!/usr/bin/env python3
"""Post a new article to X (Twitter) through Buffer.

Buffer's GraphQL API names that network "twitter" (an "x" service is accepted too).
The connected channel is whatever X account is linked in Buffer, intended for @TrendingTeslaCo.

Runs from GitHub Actions on a push to main, and by hand:

  python3 tools/x_post.py                         # push: only newly added content/articles/*.json
  python3 tools/x_post.py --slug <slug>           # post one article on demand
  python3 tools/x_post.py --slug <slug> --dry-run # print the post and the payload, send nothing
  python3 tools/x_post.py --list-channels         # print connected channels, send nothing

A push posts a file only when `git diff --diff-filter=A` shows it was added. An edit of an
article that is already on main is not posted again.

Needs the secret BUFFER_API_KEY. If the key is missing, or Buffer has no twitter/x channel yet,
this prints a ::warning:: that lists the connected services (or says they could not be queried)
and exits 0. The workflow stays green until the channel is connected.

ops/videos-paused is not read. Pausing YouTube and Shorts does not pause this post.

The post is the English title, one sentence from the English description, and the live URL.
X counts every URL as 23 characters (t.co). The text stays within 280 on that scale.
The title is never cut and never given an ellipsis.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.buffer.com"
SITE = "https://trendingtesla.com"
X_SERVICES = {"twitter", "x"}
LIMIT = 280
TCO_LEN = 23
ENUMS = {"mode", "schedulingType", "type"}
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


def gql(query, variables=None):
    key = os.environ.get("BUFFER_API_KEY", "").strip()
    req = urllib.request.Request(
        API,
        data=json.dumps({"query": query, "variables": variables or {}}).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Buffer HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    if data.get("errors"):
        raise RuntimeError(f"Buffer: {json.dumps(data['errors'])[:300]}")
    return data["data"]


def literal(value, key=None):
    """Python value -> GraphQL input literal (enum fields unquoted)."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k}: {literal(item, k)}" for k, item in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(literal(item) for item in value) + "]"
    if key in ENUMS:
        return value
    return json.dumps(value, ensure_ascii=False)


def mutation(inp):
    return (
        "mutation { createPost(input: %s) {\n"
        "        ... on PostActionSuccess { post { id } }\n"
        "        ... on MutationError { message } } }"
    ) % literal(inp)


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


def attempts(text, channel_id, now=None):
    base = {"text": text, "channelId": channel_id, "schedulingType": "automatic"}
    moment = now or (datetime.now(timezone.utc) + timedelta(minutes=3))
    due = moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return [
        {**base, "mode": "shareNow"},
        {**base, "mode": "customScheduled", "dueAt": due},
    ]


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


def channels_query(org_id):
    return "query { channels(input: {organizationId: %s}) { id name service } }" % json.dumps(org_id)


def fetch_channels():
    data = gql("query { account { organizations { id name } } }")
    found = []
    for org in data["account"]["organizations"]:
        found.extend(gql(channels_query(org["id"]))["channels"])
    return found


def x_channels(channels):
    return [c for c in channels if (c.get("service") or "").strip().lower() in X_SERVICES]


def channel_list(channels):
    if not channels:
        return "none"
    return ", ".join(f"{c.get('name') or c.get('id')} ({c.get('service') or '?'})" for c in channels)


def missing_key_warning(action):
    return f"::warning::BUFFER_API_KEY missing, {action}. Connected services: not queried"


def no_channel_warning(channels):
    return (
        "::warning::No X/Twitter channel connected in Buffer (looked for service twitter or x). "
        f"Connected: {channel_list(channels)}. Skipping X."
    )


def has_key():
    return bool(os.environ.get("BUFFER_API_KEY", "").strip())


def show_post(article, channels):
    text = compose(article)
    print(f"slug: {article['slug']}")
    print(f"x_length: {x_length(text)}/{LIMIT}")
    print(text)
    targets = channels or [{"id": "", "name": "(channel not looked up)", "service": "twitter"}]
    for channel in targets:
        payload = attempts(text, channel.get("id") or "")[0]
        print(f"--- payload name={channel.get('name')} service={channel.get('service')} ---")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        print(mutation(payload))
    return text


def publish(text, channel, slug):
    service = (channel.get("service") or "twitter").lower()
    name = channel.get("name") or channel.get("id")
    last = "no attempt"
    for payload in attempts(text, channel["id"]):
        try:
            result = gql(mutation(payload))["createPost"]
        except RuntimeError as exc:
            last = str(exc)
            continue
        if result.get("post"):
            print(f"::notice::{service} via Buffer ({name}): post {result['post']['id']} for {slug} ({payload['mode']})")
            return True
        last = result.get("message") or "unknown Buffer error"
    print(f"::warning::{service} post via Buffer ({name}) failed for {slug}: {last}")
    return False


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
    parser = argparse.ArgumentParser(description="Post new articles to X through Buffer.")
    parser.add_argument("--slug", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--list-channels", action="store_true")
    args = parser.parse_args(argv)
    slug = (args.slug or os.environ.get("INPUT_SLUG") or "").strip()
    dry = args.dry_run or truthy(os.environ.get("INPUT_DRY_RUN"))
    listing = args.list_channels or truthy(os.environ.get("INPUT_LIST_CHANNELS"))
    return slug, dry, listing


def list_channels():
    if not has_key():
        print(missing_key_warning("cannot list Buffer channels"))
        return 0
    try:
        channels = fetch_channels()
    except (RuntimeError, KeyError, TypeError) as exc:
        print(f"::error::Buffer channel lookup failed: {exc}")
        return 1
    print(f"Connected Buffer channels ({len(channels)}):")
    for channel in channels:
        print(f"name={channel.get('name', '')} service={channel.get('service', '')} id={channel.get('id', '')}")
    services = sorted({(c.get("service") or "") for c in channels})
    print("services: " + (", ".join(s for s in services if s) or "none"))
    return 0


def main(argv=None):
    slug, dry, listing = parse_args(None if argv is None else argv)
    if listing:
        return list_channels()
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
        channels = []
        if has_key():
            try:
                everyone = fetch_channels()
            except (RuntimeError, KeyError, TypeError) as exc:
                print(f"::warning::Buffer channel lookup failed during dry run: {exc}")
            else:
                channels = x_channels(everyone)
                if not channels:
                    print(no_channel_warning(everyone))
        else:
            print(missing_key_warning("dry run only, nothing sent"))
        for article in articles:
            show_post(article, channels)
        return 0
    if not has_key():
        print(missing_key_warning("skipping X"))
        return 0
    try:
        everyone = fetch_channels()
    except (RuntimeError, KeyError, TypeError) as exc:
        print(f"::error::Buffer channel lookup failed: {exc}")
        return 1
    channels = x_channels(everyone)
    if not channels:
        print(no_channel_warning(everyone))
        return 0
    wait_for_deploy()
    failed = 0
    for article in articles:
        try:
            text = compose(article)
        except ValueError as exc:
            print(f"::warning::skip {article.get('slug')}: {exc}")
            failed += 1
            continue
        if x_length(text) > LIMIT:
            print(f"::warning::skip {article.get('slug')}: post is {x_length(text)} > {LIMIT}")
            failed += 1
            continue
        for channel in channels:
            if not publish(text, channel, article.get("slug") or ""):
                failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
