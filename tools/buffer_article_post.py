#!/usr/bin/env python3
"""Post a new article to Facebook and Instagram through Buffer.

GraphQL goes to the same endpoint as tools/tiktok_post.py: https://api.buffer.com
with Authorization: Bearer BUFFER_API_KEY. Enum fields are written with the
same unquoted literal() helper.

Facebook is a link card. CreatePostInput rejects linkAttachment together with
a non-empty assets array, so the card is metadata.facebook:

  type: post
  linkAttachment: url, title, description, thumbnail.url

assets is []. The thumbnail is the live English OG image. The text is the
English headline, up to two sentences, and https://trendingtesla.com/<slug>/.

Instagram is a feed photo. Buffer's feed-post example sends:

  assets: [{ image: { url } }]
  metadata.instagram: { type: post, shouldShareToFeed: true }

There is no assets.images field. shouldShareToFeed is non-null on
InstagramPostMetadataInput and the feed example sets it true, so the photo
does too. isAiGenerated is left unset. The caption is the English headline,
up to two sentences, and "Full story at trendingtesla.com". No AI-image label
and no personal name is added.

The image URL is the English OG image the page publishes:
https://trendingtesla.com/img/<slug>-en.jpg
An article og_image that starts with /img/ replaces that path. Buffer fetches
the file when the post goes out, so a push waits until Cloudflare has the page.

A push posts a file only when `git diff --diff-filter=A` shows it was added.
An edit of an article that is already on main is not posted again.
ops/videos-paused is not read. Pausing YouTube and Shorts does not pause this post.

Runs from GitHub Actions on a push to main, and by hand:

  python3 tools/buffer_article_post.py
  python3 tools/buffer_article_post.py --slug <slug>
  python3 tools/buffer_article_post.py --slug <slug> --dry-run
  python3 tools/buffer_article_post.py --check-channels

A dry run prints the createPost payloads and sends nothing.
--check-channels lists connected Facebook and Instagram channels and sends no post.
If BUFFER_API_KEY is missing or blank, the run prints a warning and exits 0.
One channel failing is logged, and the other channel is still attempted.
The process exits 1 when any requested channel failed.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import tiktok_post  # noqa: E402
import x_post  # noqa: E402

API = tiktok_post.API
SITE = x_post.SITE
SERVICES = ("facebook", "instagram")
IG_LIMIT = 2200
FB_LIMIT = 63206
IG_CLOSE = "Full story at trendingtesla.com"
MUTATION = """mutation { createPost(input: %s) {
        ... on PostActionSuccess { post { id } }
        ... on MutationError { message } } }"""


def api_key():
    return os.environ.get("BUFFER_API_KEY", "").strip()


def in_actions():
    return os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true"


def mask_key(key):
    if key and in_actions():
        print(f"::add-mask::{key}", flush=True)


def redact(text, key=None):
    secret = api_key() if key is None else key
    if secret:
        text = text.replace(secret, "[redacted]")
    return text


def gql(query):
    """POST a GraphQL document. Same request shape as tools/tiktok_post.py."""
    key = api_key()
    if not key:
        raise RuntimeError("BUFFER_API_KEY missing")
    mask_key(key)
    payload = json.dumps({"query": query, "variables": {}}).encode()
    req = urllib.request.Request(
        API,
        data=payload,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500] if exc.fp is not None else ""
        raise RuntimeError(f"Buffer HTTP {exc.code}: {redact(detail, key)}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Buffer request failed: {redact(str(exc.reason), key)}")
    try:
        data = json.loads(raw)
    except ValueError:
        raise RuntimeError(f"Buffer response was not JSON: {redact(raw[:300], key)}")
    if data.get("errors"):
        raise RuntimeError(f"Buffer: {redact(json.dumps(data['errors'])[:500], key)}")
    if not isinstance(data.get("data"), dict):
        raise RuntimeError(f"Buffer response had no data: {redact(raw[:300], key)}")
    return data["data"]


def mutation(inp):
    return MUTATION % tiktok_post.literal(inp)


def title_of(article):
    return x_post.clean_space((article.get("en") or {}).get("title") or "")


def sentences(text, limit):
    """Up to `limit` sentences. Abbreviations and decimals stay inside the sentence."""
    rest = x_post.clean_space(re.sub(r"<[^>]+>", " ", text or ""))
    parts = []
    while rest and len(parts) < limit:
        sentence = x_post.first_sentence(rest)
        if not sentence:
            break
        parts.append(sentence)
        if sentence == rest:
            break
        rest = x_post.clean_space(rest[len(sentence):])
    return " ".join(parts)


def lead_text(article, limit=2):
    return sentences(x_post.lead_source(article), limit)


def require_article(article):
    title = title_of(article)
    slug = x_post.clean_space(str(article.get("slug") or ""))
    if not title or not slug:
        raise ValueError("article needs an English title and a slug")
    return title, slug


def image_url(article):
    """Live English OG image. Buffer keeps the URL until the post publishes."""
    _, slug = require_article(article)
    og = str(article.get("og_image") or "").strip()
    if og.startswith("/img/"):
        return SITE + og
    prefix = SITE + "/img/"
    if og.startswith(prefix):
        return og
    return f"{SITE}/img/{slug}-en.jpg"


def join_parts(title, lead, closing):
    parts = [title]
    if lead:
        parts.append(lead)
    parts.append(closing)
    return "\n\n".join(parts)


def chosen_lead(article, closing, limit):
    """The longest lead of two, one, or zero sentences that keeps the post inside `limit`."""
    title, _slug = require_article(article)
    for count in (2, 1, 0):
        lead = lead_text(article, count) if count else ""
        if len(join_parts(title, lead, closing)) <= limit:
            return lead
    raise ValueError(f"post is over {limit} characters")


def compose_text(article, closing, limit):
    title, _slug = require_article(article)
    return join_parts(title, chosen_lead(article, closing, limit), closing)


def facebook_closing(article):
    _title, slug = require_article(article)
    return x_post.article_url(slug)


def facebook_text(article):
    return compose_text(article, facebook_closing(article), FB_LIMIT)


def instagram_text(article):
    require_article(article)
    return compose_text(article, IG_CLOSE, IG_LIMIT)


def facebook_metadata(article):
    title, slug = require_article(article)
    closing = facebook_closing(article)
    lead = chosen_lead(article, closing, FB_LIMIT)
    link = {"url": x_post.article_url(slug), "title": title}
    if lead:
        link["description"] = lead
    link["thumbnail"] = {"url": image_url(article)}
    return {"type": "post", "linkAttachment": link}


def build_input(article, service, channel_id, scheduling, mode, due_at=None):
    """createPost input for one channel. Share mode and dueAt vary per attempt."""
    service = service.lower()
    if service == "facebook":
        text = facebook_text(article)
        assets = []
        metadata = {"facebook": facebook_metadata(article)}
    elif service == "instagram":
        text = instagram_text(article)
        assets = [{"image": {"url": image_url(article)}}]
        metadata = {"instagram": {"type": "post", "shouldShareToFeed": True}}
    else:
        raise ValueError(f"unsupported service {service}")
    inp = {
        "text": text,
        "channelId": channel_id,
        "schedulingType": scheduling,
        "mode": mode,
        "assets": assets,
        "metadata": metadata,
    }
    if due_at:
        inp["dueAt"] = due_at
    return inp


def scheduling_for(channel):
    """Buffer publishes pages and business accounts. Groups and personal profiles remind a person."""
    service = (channel.get("service") or "").lower()
    kind = (channel.get("type") or "").lower()
    if service == "instagram" and kind == "profile":
        return "notification"
    if service == "facebook" and kind == "group":
        return "notification"
    return "automatic"


def attempts(article, channel):
    scheduling = scheduling_for(channel)
    service = channel["service"]
    channel_id = channel["id"]
    first = build_input(article, service, channel_id, scheduling, "shareNow")
    due = (datetime.now(timezone.utc) + timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    second = build_input(article, service, channel_id, scheduling, "customScheduled", due)
    return first, second


def usable(channel):
    if channel.get("isLocked") or channel.get("isDisconnected"):
        service = (channel.get("service") or "").lower()
        name = channel.get("name") or channel.get("id") or service
        print(f"::warning::{service} channel {name} is locked or disconnected")
        return False
    return True


def channels(services):
    """Connected channels for the requested services, across every organization."""
    wanted = {service.lower() for service in services}
    found = []
    orgs = gql("query { account { organizations { id name } } }")["account"]["organizations"]
    for org in orgs:
        query = (
            "query { channels(input: {organizationId: %s}) "
            "{ id name service type isLocked isDisconnected } }"
        ) % json.dumps(org["id"])
        for row in gql(query)["channels"]:
            service = (row.get("service") or "").lower()
            if service not in wanted or not usable(row):
                continue
            found.append({
                "id": row["id"],
                "name": row.get("name") or service,
                "service": service,
                "type": (row.get("type") or "").lower(),
                "organization": org.get("name") or "",
            })
    return found


def create_post(inp):
    res = gql(mutation(inp)).get("createPost") or {}
    post = res.get("post") or {}
    post_id = post.get("id")
    if post_id:
        return str(post_id), None
    message = res.get("message") or "Buffer returned no post id"
    return None, redact(str(message))


def publish_channel(article, channel):
    slug = article.get("slug") or ""
    service = channel["service"]
    name = channel.get("name") or service
    last = "no attempt"
    for inp in attempts(article, channel):
        try:
            post_id, err = create_post(inp)
        except RuntimeError as exc:
            last = redact(str(exc))[:300]
            continue
        if post_id:
            print(f"::notice::{service} via Buffer ({name}): post {post_id} for {slug} ({inp['mode']})")
            return True, post_id
        last = redact(err or "no post id")[:300]
    print(f"::error::{service} post for {slug} failed: {last}")
    return False, last


def deliver(articles, services):
    if not api_key():
        print("::warning::BUFFER_API_KEY missing, skipping Buffer article posts")
        return 0
    try:
        found = channels(services)
    except RuntimeError as exc:
        print(f"::error::Buffer channels query failed: {redact(str(exc))[:300]}")
        return 1
    by_service = {}
    for channel in found:
        by_service.setdefault(channel["service"], []).append(channel)
    failed = 0
    for article in articles:
        slug = article.get("slug") or ""
        try:
            for service in services:
                if service == "facebook":
                    facebook_text(article)
                else:
                    instagram_text(article)
            image_url(article)
        except ValueError as exc:
            print(f"::error::{slug or '(no slug)'} failed: {exc}")
            failed += 1
            continue
        outcomes = []
        for service in services:
            targets = by_service.get(service) or []
            if not targets:
                detail = f"no {service} channel connected in Buffer"
                print(f"::error::{service} post for {slug} failed: {detail}")
                outcomes.append(f"{service} failed")
                failed += 1
                continue
            for channel in targets:
                ok, detail = publish_channel(article, channel)
                if ok:
                    outcomes.append(f"{service} posted {detail}")
                else:
                    outcomes.append(f"{service} failed")
                    failed += 1
        print(f"::notice::{slug} Buffer results: {', '.join(outcomes)}")
    return 1 if failed else 0


def show_posts(article, services):
    slug = article.get("slug") or ""
    print(f"slug: {slug}")
    ok = True
    for service in services:
        try:
            inp = build_input(article, service, "(connected channel)", "automatic", "shareNow")
        except ValueError as exc:
            print(f"::error::{slug or '(no slug)'} {service}: {exc}")
            ok = False
            continue
        print(f"service: {service}")
        print(f"POST {API}")
        print(json.dumps(inp, ensure_ascii=False))
    return ok


def parse_services(raw):
    text = (raw or "").strip()
    if not text:
        return list(SERVICES)
    out = []
    for part in text.split(","):
        name = part.strip().lower()
        if not name:
            continue
        if name not in SERVICES:
            print(f"::warning::ignoring unsupported Buffer service {name}")
            continue
        if name not in out:
            out.append(name)
    return out


def added_article_files(root, before, head, commits):
    """Article JSON files added between before and head (`git diff --diff-filter=A`)."""
    return x_post.added_article_files(root, before, head, commits)


def push_articles(root):
    return x_post.push_articles(root)


def run_check(dry, services, slug):
    if slug:
        print("::notice::check_channels is set, so this run only lists channels and does not post")
    if dry:
        if not api_key():
            print("::warning::BUFFER_API_KEY missing, cannot list Buffer channels")
        print(f"::notice::Dry run: would query {API} for {', '.join(services)} channels and post nothing")
        return 0
    if not api_key():
        print("::warning::BUFFER_API_KEY missing, cannot list Buffer channels")
        return 0
    try:
        found = channels(services)
    except RuntimeError as exc:
        print(f"::error::Buffer auth failed: {redact(str(exc))[:300]}")
        return 1
    counts = {}
    for channel in found:
        counts[channel["service"]] = counts.get(channel["service"], 0) + 1
        org = f" org={channel['organization']}" if channel.get("organization") else ""
        print(f"{channel['service']}: {channel['name']} id={channel['id']} type={channel['type']}{org}")
    missing = [service for service in services if service not in counts]
    for service in missing:
        print(f"::warning::no {service} channel connected in Buffer")
    summary = ", ".join(f"{counts.get(service, 0)} {service}" for service in services)
    print(f"::notice::Buffer auth OK: {summary}")
    return 0


def wait_for_deploy():
    raw = os.environ.get("BUFFER_POST_WAIT", "0").strip() or "0"
    try:
        seconds = int(raw)
    except ValueError:
        seconds = 0
    if seconds > 0:
        print(f"::notice::Waiting {seconds}s so Cloudflare can publish the new page and image")
        time.sleep(seconds)


def truthy(value):
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Post new articles to Facebook and Instagram through Buffer.")
    parser.add_argument("--slug", default="")
    parser.add_argument("--services", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check-channels", action="store_true")
    args = parser.parse_args(argv)
    slug = (args.slug or os.environ.get("INPUT_SLUG") or "").strip()
    services = parse_services(args.services or os.environ.get("INPUT_SERVICES") or "")
    dry = args.dry_run or truthy(os.environ.get("INPUT_DRY_RUN"))
    check = args.check_channels or truthy(os.environ.get("INPUT_CHECK_CHANNELS"))
    return slug, services, dry, check


def main(argv=None):
    slug, services, dry, check = parse_args(None if argv is None else argv)
    if not services:
        print("::error::No supported Buffer service in the services list")
        return 1
    if check:
        return run_check(dry, services, slug)
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    if slug:
        article = x_post.find_by_slug(ROOT, slug)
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
        print("::notice::No newly added articles to post to Facebook or Instagram")
        return 0
    if dry:
        if not api_key():
            print("::warning::BUFFER_API_KEY missing, skipping Buffer article posts. Dry run only, nothing sent")
        ok = True
        for article in articles:
            if not show_posts(article, services):
                ok = False
        return 0 if ok else 1
    if not api_key():
        print("::warning::BUFFER_API_KEY missing, skipping Buffer article posts")
        return 0
    wait_for_deploy()
    return deliver(articles, services)


if __name__ == "__main__":
    sys.exit(main())
