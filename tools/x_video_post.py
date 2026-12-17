#!/usr/bin/env python3
"""Post one Short to @TrendingTeslaCo as a native video.

The main post is the Short title only. It has no link. A self-reply carries the
YouTube URL and the article URL.

Authorization is the same OAuth 2.0 user-context refresh as tools/x_post.py
(X_CLIENT_ID, X_CLIENT_SECRET, X_REFRESH_TOKEN, GH_SECRETS_TOKEN). The video
goes up through the chunked X API:

  POST https://api.x.com/2/media/upload/initialize
  POST https://api.x.com/2/media/upload/{id}/append
  POST https://api.x.com/2/media/upload/{id}/finalize
  GET  https://api.x.com/2/media/upload?command=STATUS

media_category is tweet_video. If the token has no media.write scope, or any
upload or processing step fails, this exits 1 and does not post a link-only tweet.

  python3 tools/x_video_post.py --video video/out/<slug>-en-short.mp4 \\
      --text "372 Megapacks in One Dutch Port" \\
      --reply "https://youtu.be/<id>\\nhttps://trendingtesla.com/<slug>/"
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import x_post  # noqa: E402

CHUNK = 4 * 1024 * 1024
STATUS_BUDGET = 180
LINK = re.compile(r"https?://", re.I)


def post_text(raw):
    """Short title for the main post. A trailing #Shorts tag is not part of the sentence."""
    text = re.sub(r"\s*#shorts\s*$", "", (raw or "").strip(), flags=re.I).strip()
    if not text:
        raise SystemExit("::error::X main post text is empty. No post was sent.")
    if LINK.search(text):
        raise SystemExit("::error::X main post must not contain a link. No post was sent.")
    return text


def explain(status, body, creds, extra, step):
    shown = x_post.public_body(body, creds, extra)
    print(f"::error::X video {step} HTTP {status}: {shown}")
    low = (body or "").lower()
    if status in (401, 403) or "media.write" in low or "scope" in low:
        print(
            f"::error::The X token cannot upload this video ({step}). "
            "That is a media.write scope or permission failure. No link-only post was sent."
        )
    else:
        print(f"::error::X video upload failed at {step}. No link-only post was sent.")
    return 1


def processing(body):
    """(state, wait_seconds, error_message) from a finalize or STATUS body."""
    try:
        data = json.loads(body or "")
    except ValueError:
        return "", 0, ""
    if not isinstance(data, dict):
        return "", 0, ""
    block = data.get("data") if isinstance(data.get("data"), dict) else data
    if not isinstance(block, dict):
        return "", 0, ""
    info = block.get("processing_info")
    if not isinstance(info, dict):
        return "succeeded", 0, ""
    err = info.get("error")
    message = ""
    if isinstance(err, dict):
        message = str(err.get("message") or err.get("name") or err)
    elif err:
        message = str(err)
    try:
        wait = int(info.get("check_after_secs") or 2)
    except (TypeError, ValueError):
        wait = 2
    return str(info.get("state") or ""), max(1, min(wait, 15)), message


def upload_video(path, access, creds, extra):
    """Chunked tweet_video upload. Returns the media id, or None after printing the reason."""
    path = Path(path)
    size = path.stat().st_size
    if size <= 0:
        print("::error::X video file is empty. No post was sent.")
        return None
    secrets = [access, *(extra or ())]
    status, raw = x_post.api_request("POST", x_post.MEDIA_URL + "/initialize", access, creds, {
        "media_type": "video/mp4",
        "total_bytes": size,
        "media_category": "tweet_video",
    }, extra)
    if not (200 <= status < 300):
        explain(status, raw, creds, secrets, "initialize")
        return None
    media_id = x_post.media_id_from(raw)
    if not media_id:
        explain(status, raw, creds, secrets, "initialize")
        return None
    segment = 0
    with path.open("rb") as handle:
        while True:
            piece = handle.read(CHUNK)
            if not piece:
                break
            body, boundary = x_post.encode_multipart(
                (("segment_index", str(segment)),), path.name, "video/mp4", piece)
            status, raw = x_post.bearer_request(
                "POST", f"{x_post.MEDIA_URL}/{media_id}/append", access, creds, body,
                f"multipart/form-data; boundary={boundary}", extra)
            if not (200 <= status < 300):
                explain(status, raw, creds, secrets, f"append segment {segment}")
                return None
            segment += 1
    status, raw = x_post.bearer_request(
        "POST", f"{x_post.MEDIA_URL}/{media_id}/finalize", access, creds, extra=extra)
    if not (200 <= status < 300):
        explain(status, raw, creds, secrets, "finalize")
        return None
    if not wait_ready(media_id, raw, access, creds, extra):
        return None
    return x_post.media_id_from(raw) or media_id


def wait_ready(media_id, first_body, access, creds, extra):
    state, wait, message = processing(first_body)
    if state == "failed":
        print(f"::error::X video processing failed: {message or 'no error message'}. No link-only post was sent.")
        return False
    if state == "succeeded":
        return True
    deadline = time.time() + STATUS_BUDGET
    secrets = [access, *(extra or ())]
    while time.time() < deadline:
        time.sleep(wait)
        status, raw = x_post.bearer_request(
            "GET",
            f"{x_post.MEDIA_URL}?command=STATUS&media_id={media_id}",
            access, creds, extra=extra)
        if not (200 <= status < 300):
            explain(status, raw, creds, secrets, "status")
            return False
        state, wait, message = processing(raw)
        if state == "succeeded":
            return True
        if state == "failed":
            print(f"::error::X video processing failed: {message or 'no error message'}. No link-only post was sent.")
            return False
        print(f"::notice::X video processing: {state or 'pending'}")
    print("::error::X video processing did not finish. No link-only post was sent.")
    return False


def deliver(video, text, reply):
    creds = x_post.credentials()
    access, extra, code, scope = x_post.refresh_access_token(creds, "Not posting the Short on X")
    if not access:
        if code == 0:
            print("::error::X video post did not run. No post was sent.")
        return 1 if code == 0 else code
    if scope is not None and not x_post.has_media_write(scope):
        print(
            f"::error::X token scope is {scope!r}. media.write is not included. "
            "The Short was not uploaded and no link-only post was sent."
        )
        return 1
    media_id = upload_video(video, access, creds, extra)
    if not media_id:
        return 1
    print(f"x_length: {x_post.x_length(text)}/{x_post.LIMIT}")
    ok, tweet_id = x_post.send_tweet(
        {"text": text, "media": {"media_ids": [media_id]}},
        access, creds, video.stem, extra)
    if not ok or not tweet_id:
        print("::error::X did not accept the video post. No link-only post was sent.")
        return 1
    print(f"x_length: {x_post.x_length(reply)}/{x_post.LIMIT}")
    ok, reply_id = x_post.send_tweet(
        {"text": reply, "reply": {"in_reply_to_tweet_id": tweet_id}},
        access, creds, video.stem + "-reply", extra)
    if not ok or not reply_id:
        print(f"::error::The video post is live at {x_post.status_url(tweet_id)} but the link reply failed.")
        return 1
    print(f"::notice::X reply {x_post.status_url(reply_id)}")
    return 0


def claim_run_id():
    """The run that holds the publish claim. A fresh X workflow sets PUBLISH_RUN_ID."""
    for name in ("PUBLISH_RUN_ID", "GITHUB_RUN_ID"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def main(argv=None):
    parser = argparse.ArgumentParser(description="Post a Short to X as a native video")
    parser.add_argument("--video", required=True)
    parser.add_argument("--text", required=True)
    parser.add_argument("--reply", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    text = post_text(args.text)
    reply = (args.reply or "").strip()
    if not reply or not LINK.search(reply):
        raise SystemExit("::error::The X reply must carry the YouTube or article link. No post was sent.")
    video = Path(args.video)
    import once_video  # noqa: E402
    slug = once_video.short_slug(video)
    if slug and once_video.x_refused(slug, claim_run_id()):
        print(f"::error::Refusing a second X post for {slug}. Nothing was posted.")
        return 1
    if args.dry_run:
        print(f"video: {video}")
        print(f"x_length: {x_post.x_length(text)}/{x_post.LIMIT}")
        print(text)
        print(json.dumps({"text": text, "media": {"media_ids": ["<video>"]}}, ensure_ascii=False))
        print(reply)
        print(json.dumps({"text": reply, "reply": {"in_reply_to_tweet_id": "<main>"}}, ensure_ascii=False))
        print("dry-run: send nothing")
        return 0
    if not video.is_file():
        print(f"::error::X video file is missing: {video}. No post was sent.")
        return 1
    return deliver(video, text, reply)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit as exc:
        if exc.code not in (None, 0) and not str(exc.code).startswith("::"):
            raise
        if isinstance(exc.code, str):
            print(exc.code)
            sys.exit(1)
        raise
