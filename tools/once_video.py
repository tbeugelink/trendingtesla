#!/usr/bin/env python3
"""One Short from a file committed under ops/preview-once/ or ops/publish-once/.

A push that adds or changes ops/preview-once/<slug> renders that Short and does not upload.
A push that adds or changes ops/publish-once/<slug> publishes that one reviewed Short:
it locks the reviewed bytes, uploads them to YouTube, sends Buffer, and a fresh run posts the video on X.
The filename is the article slug. Deleting the file does not render or upload anything.
ops/videos-paused stays. This file is the one-slug override. It does not make a long video.

The publish file is the lock. It names the reviewed mp4 and its sha256. A second publish
for a slug that is already published, or already claimed by another run, is refused
before any upload or post.

  python3 tools/once_video.py <before-sha> <head-sha> [run-id]
  python3 tools/once_video.py --claim <slug> <run-id>
  python3 tools/once_video.py --drop <slug>
  python3 tools/once_video.py --allow-upload <slug> <run-id>
  python3 tools/once_video.py --allow-buffer <slug> <run-id>
  python3 tools/once_video.py --allow-x <slug> <run-id>
  python3 tools/once_video.py --note <slug> <run-id> <youtube|buffer|x> <value>
  python3 tools/once_video.py --legacy-x <slug>
  python3 tools/once_video.py --require-lock <slug>
  python3 tools/once_video.py --require-file <slug> <path>
  python3 tools/once_video.py --x-caption <slug>
  python3 tools/once_video.py --x-reply <slug> <youtube-url>
  python3 tools/once_video.py --youtube-id <slug>
  python3 tools/once_video.py --retry-push <before> <head>
  python3 tools/once_video.py --drop-retry <slug>

Stdout is GitHub Actions outputs (key=value) or one decision word. Notices go to stderr.
--drop removes ops/publish-once/<slug> only when X succeeded and the publish state
is published with a status id, then pushes the deletion. A pending or failed X post
leaves the trigger in place so it can be tried again.
"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SHA = re.compile(r"^[0-9a-f]{64}$")
YT_ID = re.compile(r"^[A-Za-z0-9_-]{6,}$")
YT_URL = re.compile(r"^https://youtu\.be/[A-Za-z0-9_-]+$")
RUN_ID = re.compile(r"^[0-9]+$")
TWEET_ID = re.compile(r"^[0-9]+$")
FOLDERS = {"preview-once": "preview", "publish-once": "publish"}
BOT_NAME = "TrendingTesla bot"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


def classify(path):
    """('preview'|'publish', slug) or (None, None) when the path is not a trigger."""
    parts = Path(path).parts
    if len(parts) != 3 or parts[0] != "ops" or parts[1] not in FOLDERS:
        return None, None
    slug = parts[2]
    if not SLUG.fullmatch(slug):
        return None, None
    return FOLDERS[parts[1]], slug


def pick(entries, exists):
    """Choose the one trigger added or changed in this push.

    entries are (status, path) from git diff --name-status. A missing file is ignored.
    Returns (kind, slug, error). kind is None when there is nothing to do.
    """
    chosen = []
    for status, path in entries:
        code = status[:1]
        if code in ("R", "C"):
            code = "A"
        if code not in ("A", "M"):
            continue
        kind, slug = classify(path)
        if not kind or not exists(path):
            continue
        chosen.append((kind, slug))
    if not chosen:
        return None, None, None
    kinds = {kind for kind, _slug in chosen}
    if len(chosen) > 1 or len(kinds) > 1:
        names = ", ".join(f"{kind}:{slug}" for kind, slug in chosen)
        return None, None, f"one trigger file only, found {names}"
    return chosen[0][0], chosen[0][1], None


def diff_entries(before, head):
    if not before or set(before) <= {"0"}:
        args = ["diff-tree", "--root", "--no-commit-id", "--name-status", "-r", head, "--",
                "ops/preview-once", "ops/publish-once"]
    else:
        args = ["diff", "--name-status", before, head, "--", "ops/preview-once", "ops/publish-once"]
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"::error::git {' '.join(args)} failed: {result.stderr.strip()[:200]}")
    entries = []
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            entries.append((parts[0], parts[-1]))
    return entries


def approved_render(slug):
    """True when video/short.py copies a reviewed MP4 for this slug and does not render."""
    text = (ROOT / "video" / "short.py").read_text(encoding="utf-8")
    start = text.find("APPROVED_RENDERS = {")
    end = text.find("\ndef use_approved_render", start)
    if start < 0 or end < 0:
        return False
    return bool(re.search(rf'^    "{re.escape(slug)}": \{{', text[start:end], re.M))


def parse_manifest(text):
    """Lock fields from a publish-once file. ValueError when the review lock is incomplete."""
    fields = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise ValueError("reviewed render lock has a line without a key")
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip()
    sha = fields.get("sha256", "")
    if not SHA.fullmatch(sha):
        raise ValueError("reviewed render lock needs a sha256")
    try:
        seconds = float(fields.get("seconds", ""))
    except ValueError:
        seconds = 0
    if seconds <= 0:
        raise ValueError("reviewed render lock needs seconds")
    title = " ".join(fields.get("title", "").split())
    if not title or "http://" in title.lower() or "https://" in title.lower():
        raise ValueError("reviewed render lock needs a title and no link")
    rel = fields.get("file", "")
    path = Path(rel)
    if (not rel or path.is_absolute() or ".." in path.parts or not rel.startswith("video/")
            or not rel.endswith(".mp4")):
        raise ValueError("reviewed render lock file must be an mp4 under video/")
    credit = " ".join(fields.get("credit", "").split())
    if not credit:
        raise ValueError("reviewed render lock needs a photo credit")
    tags = [part.strip() for part in fields.get("tags", "Tesla, TrendingTesla").split(",") if part.strip()]
    if "Tesla" not in tags:
        tags.insert(0, "Tesla")
    return {
        "sha256": sha,
        "seconds": seconds,
        "title": title,
        "file": rel,
        "credit": credit,
        "tags": tags,
    }


def lock_from_mapping(data):
    """Manifest fields from the JSON lock written at claim time."""
    if not isinstance(data, dict):
        raise ValueError("reviewed render lock is not a record")
    tags = data.get("tags", ["Tesla", "TrendingTesla"])
    if isinstance(tags, list):
        tags = ", ".join(str(part) for part in tags)
    text = "\n".join([
        f"sha256: {data.get('sha256', '')}",
        f"seconds: {data.get('seconds', '')}",
        f"title: {data.get('title', '')}",
        f"file: {data.get('file', '')}",
        f"credit: {data.get('credit', '')}",
        f"tags: {tags}",
    ])
    return parse_manifest(text)


def manifest_lock(slug):
    path = ROOT / "ops/publish-once" / slug
    if not path.is_file():
        return None
    try:
        return parse_manifest(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def durable_lock(slug):
    path = ROOT / "ops/approved-renders" / f"{slug}.json"
    if not path.is_file():
        return None
    try:
        return lock_from_mapping(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def file_matches(spec):
    path = ROOT / spec["file"]
    if not path.is_file():
        return False
    return hashlib.sha256(path.read_bytes()).hexdigest() == spec["sha256"]


def matching_lock(slug):
    """A manifest or durable lock whose file bytes are the reviewed sha256, or None."""
    for spec in (durable_lock(slug), manifest_lock(slug)):
        if spec and file_matches(spec):
            return spec
    return None


def lock_files_present(slug):
    if not SLUG.fullmatch(slug or ""):
        return False
    return ((ROOT / "ops/publish-once" / slug).is_file()
            or (ROOT / "ops/approved-renders" / f"{slug}.json").is_file())


def lock_problem(slug):
    """Empty when this slug is locked. Otherwise why a publish must not render or upload."""
    if approved_render(slug):
        return ""
    if matching_lock(slug):
        return ""
    if not lock_files_present(slug):
        return "no locked reviewed render"
    for path in (ROOT / "ops/approved-renders" / f"{slug}.json", ROOT / "ops/publish-once" / slug):
        if not path.is_file():
            continue
        try:
            if path.suffix == ".json":
                spec = lock_from_mapping(json.loads(path.read_text(encoding="utf-8")))
            else:
                spec = parse_manifest(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return str(exc)
        if not (ROOT / spec["file"]).is_file():
            return "reviewed file is missing"
        if not file_matches(spec):
            return "reviewed file bytes do not match the lock"
    return "no locked reviewed render"


def reviewed(slug):
    """True when short.py must copy a reviewed file and must not render."""
    return approved_render(slug) or matching_lock(slug) is not None


def approved_spec(slug):
    """Lock record for a slug already listed in video/short.py, or None."""
    if not approved_render(slug):
        return None
    sys.path.insert(0, str(ROOT / "video"))
    import short  # noqa: E402
    raw = short.APPROVED_RENDERS[slug]
    src = ROOT / "video" / raw["file"]
    tags = list(raw.get("tags") or ["Tesla", "TrendingTesla"])
    credit = raw.get("credit") or "Photos: see the article."
    return {
        "sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
        "seconds": raw["seconds"],
        "title": raw["title"],
        "file": "video/" + raw["file"],
        "credit": " ".join(str(credit).split()),
        "tags": tags,
    }


def resolved_lock(slug):
    """The reviewed spec, or None when this slug must not publish.

    The JSON lock is preferred so a later step does not import the video renderer.
    """
    locked = matching_lock(slug)
    if locked:
        return locked
    spec = approved_spec(slug)
    if spec and file_matches(spec):
        return spec
    return None


def has_story(slug):
    # A locked file is copied by short.py. The story renderer must not replace it.
    if reviewed(slug):
        return False
    for path in (ROOT / "content/articles").glob(f"*-{slug}.json"):
        try:
            article = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if article.get("slug") == slug and (article.get("short") or {}).get("story"):
            return True
    return False


def article_exists(slug):
    for path in (ROOT / "content/articles").glob(f"*-{slug}.json"):
        try:
            article = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if article.get("slug") == slug:
            return True
    return False


def recorded(slug):
    """True when this article already has a Short in the local ledgers."""
    sys.path.insert(0, str(ROOT / "video"))
    import upload  # noqa: E402
    return bool(upload.local_duplicate(slug, ""))


def load_state(slug):
    path = ROOT / "ops/publish-state" / f"{slug}.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "publishing", "run": "", "broken": True}
    if not isinstance(data, dict):
        return {"state": "publishing", "run": ""}
    return data


def gate(recorded_hit, state, run_id, locked):
    """What this publish attempt may do.

    publish: claim, then upload and post once.
    resume: this same run already claimed and may finish steps it has not recorded.
    refuse-published: the Short is already published.
    refuse-busy: another run holds the in-progress claim.
    refuse-unlocked: the reviewed file is not locked.
    """
    run_id = str(run_id or "")
    state = state or {}
    kind = str(state.get("state") or "")
    owner = str(state.get("run") or "")
    if kind == "published":
        return "refuse-published"
    if kind == "publishing":
        if owner and owner == run_id:
            return "resume"
        return "refuse-busy"
    if recorded_hit:
        return "refuse-published"
    if not locked:
        return "refuse-unlocked"
    return "publish"


def hold(state, run_id):
    state = state or {}
    return (state.get("state") == "publishing" and bool(run_id)
            and str(state.get("run") or "") == str(run_id))


def allow_upload_word(state, run_id, recorded_hit):
    """ok, skip, or refuse. skip means YouTube already happened and must not be called again."""
    if not hold(state, run_id):
        return "refuse"
    if state.get("youtube") or recorded_hit:
        return "skip"
    return "ok"


def allow_buffer_word(state, run_id):
    if not hold(state, run_id) or not state.get("youtube"):
        return "refuse"
    if state.get("buffer"):
        return "skip"
    return "ok"


def allow_x_word(state, run_id):
    """ok when this run still owes the X post, including an interrupted pending claim.

    skip only when a real status id is already stored. x == "pending" is a claim
    that did not finish, so the same run posts again. Any other run is refused.
    """
    state = state or {}
    marker = state.get("x")
    posted = marker not in ("", None, "pending")
    same_run = bool(run_id) and str(state.get("run") or "") == str(run_id)
    if same_run and posted:
        return "skip"
    if not hold(state, run_id) or not state.get("youtube"):
        return "refuse"
    if posted:
        return "skip"
    return "ok"


def x_is_published(state):
    """True only when X succeeded and the publish state records a status id."""
    state = state or {}
    marker = str(state.get("x") or "")
    return state.get("state") == "published" and bool(TWEET_ID.fullmatch(marker))


def retry_word(state):
    """ok when a publish still owes X. skip when X already succeeded. refuse otherwise."""
    state = state or {}
    if x_is_published(state):
        return "skip"
    if state.get("state") != "publishing":
        return "refuse"
    if state.get("x") not in ("", None, "pending"):
        return "refuse"
    if not YT_ID.fullmatch(str(state.get("youtube") or "")) or not RUN_ID.fullmatch(str(state.get("run") or "")):
        return "refuse"
    return "ok"


def retry_lines(state, slug):
    """GitHub output lines for one ops/retry-x/<slug> file."""
    word = retry_word(state)
    if word == "refuse":
        raise SystemExit(f"::error::{slug} is not waiting on X. Nothing is posted.")
    if word != "ok":
        return ["skip=1", f"slug={slug}"]
    return [
        "skip=0",
        f"slug={slug}",
        f"publish_run={state['run']}",
        f"youtube_url=https://youtu.be/{state['youtube']}",
    ]


def upload_refused(slug, run_id):
    """True when video/upload.py must not call YouTube for this Short."""
    state = load_state(slug)
    if not state:
        return False
    return allow_upload_word(state, run_id, recorded(slug)) != "ok"


def x_refused(slug, run_id):
    """True when tools/x_video_post.py must not upload or post this Short."""
    state = load_state(slug) or {}
    if allow_x_word(state, run_id) == "ok":
        return False
    # The holding run notes x=pending, then posts. A failed pending claim is retried.
    if state.get("x") == "pending" and hold(state, run_id) and state.get("youtube"):
        return False
    if state:
        return True
    return recorded(slug)


def fresh_state(slug, run_id, spec):
    return {
        "slug": slug,
        "state": "publishing",
        "run": str(run_id),
        "sha256": spec["sha256"],
        "youtube": "",
        "buffer": False,
        "x": "",
    }


def note_state(state, run_id, field, value):
    """Return (state, changed). ValueError when this run must not record the step."""
    state = dict(state or {})
    if not hold(state, run_id):
        raise ValueError("this run does not hold the publish")
    if field == "youtube":
        if not YT_ID.fullmatch(value or ""):
            raise ValueError("youtube id")
        current = str(state.get("youtube") or "")
        if current and current != value:
            raise ValueError("youtube already recorded")
        state["youtube"] = value
        return state, current != value
    if field == "buffer":
        current = state.get("buffer")
        if value == "pending":
            if current in (True, "pending"):
                return state, False
            state["buffer"] = "pending"
            return state, True
        if value in ("1", "true", "done"):
            if current is True:
                return state, False
            state["buffer"] = True
            return state, True
        raise ValueError("buffer note")
    if field == "x":
        if not state.get("youtube"):
            raise ValueError("x is not posted before youtube")
        current = str(state.get("x") or "")
        if value == "pending":
            if current:
                return state, False
            state["x"] = "pending"
            return state, True
        if not TWEET_ID.fullmatch(value or ""):
            raise ValueError("x id")
        if current and current not in ("pending", value):
            raise ValueError("x already recorded")
        state["x"] = value
        state["state"] = "published"
        return state, current != value
    raise ValueError("unknown note")


def x_reply(slug, youtube_url):
    url = (youtube_url or "").strip()
    if not SLUG.fullmatch(slug or "") or not YT_URL.fullmatch(url):
        raise ValueError("the X reply needs the slug and a youtu.be url")
    return f"{url}\nhttps://trendingtesla.com/{slug}/"


def short_slug(path):
    match = re.fullmatch(r"(.+)-(en|nl)-short\.mp4", Path(path).name)
    return match.group(1) if match else ""


def outputs(kind, slug, run_id=""):
    """GitHub output lines for one trigger. A published or in-progress Short is not uploaded again."""
    lines = [f"once={kind}", "langs=en", "thumb=0"]
    if kind == "publish":
        lines.append(f"drop={slug}")
    if not article_exists(slug):
        raise SystemExit(f"::error::no article for {slug}")
    if kind == "preview":
        lines.append(f"slugs={slug}")
        if has_story(slug):
            lines.append(f"story={slug}")
        lines.append("preview=1")
        print(f"::notice::Preview only for {slug}. Nothing is uploaded.", file=sys.stderr)
        return lines
    decision = gate(bool(recorded(slug)), load_state(slug), run_id, reviewed(slug))
    if decision == "refuse-published":
        print(f"::notice::{slug} is already published. Nothing new is uploaded or posted.", file=sys.stderr)
        lines.extend(["slugs=", "already=1", "refused=published", "x=0"])
        return lines
    if decision == "refuse-busy":
        print(f"::notice::{slug} is already being published. Nothing new is uploaded or posted.", file=sys.stderr)
        lines.extend(["slugs=", "refused=busy", "x=0"])
        return lines
    if decision == "refuse-unlocked":
        raise SystemExit(
            f"::error::{slug} has no locked reviewed render. Nothing is uploaded or posted.")
    lines.append(f"slugs={slug}")
    lines.append("x=1")
    if decision == "resume":
        lines.append("resume=1")
        print(f"::notice::Resuming publish of {slug} for this run. Finished steps are not repeated.",
              file=sys.stderr)
    else:
        print(f"::notice::Publish {slug} once. Thumbnail is the first frame. Buffer and X follow.",
              file=sys.stderr)
    return lines


def bot_identity():
    subprocess.run(["git", "config", "user.name", BOT_NAME], cwd=ROOT, check=True)
    subprocess.run(["git", "config", "user.email", BOT_EMAIL], cwd=ROOT, check=True)


def sync_main():
    subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=ROOT, check=False)
    subprocess.run(["git", "reset", "-q", "--hard", "origin/main"], cwd=ROOT, check=True)


def dump_lock(spec):
    tags = spec["tags"]
    if not isinstance(tags, list):
        tags = [part.strip() for part in str(tags).split(",") if part.strip()]
    rel = spec["file"] if str(spec["file"]).startswith("video/") else "video/" + spec["file"]
    return {
        "sha256": spec["sha256"],
        "seconds": spec["seconds"],
        "title": spec["title"],
        "file": rel,
        "credit": spec["credit"],
        "tags": tags,
    }


def claim(slug, run_id):
    """Commit the in-progress claim and the byte lock before any upload or post."""
    if not SLUG.fullmatch(slug or ""):
        raise SystemExit("::error::publish slug is not a slug")
    if not RUN_ID.fullmatch(str(run_id or "")):
        raise SystemExit("::error::publish claim needs a run id")
    if not article_exists(slug):
        raise SystemExit(f"::error::no article for {slug}")
    spec = resolved_lock(slug)
    if not spec:
        problem = lock_problem(slug) or "no locked reviewed render"
        raise SystemExit(f"::error::{slug}: {problem}. Nothing is uploaded or posted.")
    sys.path.insert(0, str(ROOT / "tools"))
    import check_article  # noqa: E402
    try:
        check_article.youtube_line(spec["title"], "short")
    except ValueError as exc:
        raise SystemExit(f"::error::{exc}. Nothing is uploaded or posted.") from exc
    bot_identity()
    for _attempt in range(1, 6):
        sync_main()
        spec = resolved_lock(slug)
        if not spec:
            raise SystemExit(f"::error::{slug}: reviewed render is not locked. Nothing is uploaded or posted.")
        current = durable_lock(slug)
        if current and current["sha256"] != spec["sha256"]:
            print(f"::notice::{slug} is already locked to different bytes. Nothing new is uploaded or posted.",
                  file=sys.stderr)
            print("refused=published")
            return 0
        decision = gate(bool(recorded(slug)), load_state(slug), run_id, True)
        if decision == "refuse-published":
            print(f"::notice::{slug} is already published. Nothing new is uploaded or posted.", file=sys.stderr)
            print("refused=published")
            return 0
        if decision == "refuse-busy":
            print(f"::notice::{slug} is already being published. Nothing new is uploaded or posted.", file=sys.stderr)
            print("refused=busy")
            return 0
        if decision == "resume":
            print("claimed=1")
            print("resume=1")
            return 0
        state_path = ROOT / "ops/publish-state" / f"{slug}.json"
        lock_path = ROOT / "ops/approved-renders" / f"{slug}.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(fresh_state(slug, run_id, spec), indent=2) + "\n", encoding="utf-8")
        lock_path.write_text(json.dumps(dump_lock(spec), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        subprocess.run(["git", "add", "--", f"ops/publish-state/{slug}.json", f"ops/approved-renders/{slug}.json"],
                       cwd=ROOT, check=True)
        commit = subprocess.run(["git", "commit", "-qm", f"Claim publish for {slug}"], cwd=ROOT)
        if commit.returncode != 0:
            raise SystemExit("::error::could not commit the publish claim")
        push = subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=ROOT)
        if push.returncode == 0:
            print(f"::notice::Claimed publish for {slug}.", file=sys.stderr)
            print("claimed=1")
            return 0
        subprocess.run(["git", "reset", "-q", "--hard", "HEAD~1"], cwd=ROOT, check=False)
    raise SystemExit(f"::error::could not claim the publish for {slug}. Nothing is uploaded or posted.")


def snapshot_ledgers():
    keep = Path(tempfile.mkdtemp())
    for rel, name in (("content/shorts.json", "shorts.json"), ("ops/short-uploads.json", "short-uploads.json")):
        src = ROOT / rel
        if src.is_file():
            shutil.copyfile(src, keep / name)
    return keep


def note(slug, run_id, field, value):
    """Record one finished step for the run that holds the claim, and push it."""
    if not SLUG.fullmatch(slug or "") or not RUN_ID.fullmatch(str(run_id or "")):
        raise SystemExit("::error::publish note needs a slug and a run id")
    keep = snapshot_ledgers()
    bot_identity()
    for _attempt in range(1, 6):
        sync_main()
        state = load_state(slug)
        if not state:
            raise SystemExit(f"::error::{slug} has no publish claim. Nothing new is recorded.")
        try:
            updated, changed = note_state(state, run_id, field, value)
        except ValueError as exc:
            raise SystemExit(f"::error::{slug}: {exc}. Nothing new is uploaded or posted.") from exc
        if not changed:
            print("noted=0")
            return 0
        path = ROOT / "ops/publish-state" / f"{slug}.json"
        path.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        sys.path.insert(0, str(ROOT / "video"))
        import upload  # noqa: E402
        upload.merge_saved(keep)
        add = ["ops/publish-state/" + slug + ".json"]
        for rel in ("content/shorts.json", "ops/short-uploads.json"):
            if (ROOT / rel).is_file():
                add.append(rel)
        subprocess.run(["git", "add", "--", *add], cwd=ROOT, check=True)
        dirty = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT)
        if dirty.returncode == 0:
            print("noted=0")
            return 0
        commit = subprocess.run(["git", "commit", "-qm", f"Record publish progress for {slug}"], cwd=ROOT)
        if commit.returncode != 0:
            raise SystemExit("::error::could not commit the publish progress")
        push = subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=ROOT)
        if push.returncode == 0:
            print("noted=1")
            return 0
        subprocess.run(["git", "reset", "-q", "--hard", "HEAD~1"], cwd=ROOT, check=False)
    raise SystemExit(f"::error::could not record publish progress for {slug}")


def decision_word(kind, slug, run_id):
    state = load_state(slug)
    if kind == "upload":
        word = allow_upload_word(state, run_id, recorded(slug))
    elif kind == "buffer":
        word = allow_buffer_word(state, run_id)
    elif kind == "x":
        word = allow_x_word(state, run_id)
    else:
        raise SystemExit("::error::unknown allow")
    if word == "refuse":
        print(f"::notice::Refusing {kind} for {slug}. Nothing new is uploaded or posted.", file=sys.stderr)
    elif word == "skip":
        print(f"::notice::{kind} for {slug} is already recorded. Not doing it again.", file=sys.stderr)
    print(word)
    return 0


def x_caption(slug):
    spec = resolved_lock(slug)
    if not spec:
        raise SystemExit(f"::error::{slug} has no locked title. Nothing is posted.")
    sys.path.insert(0, str(ROOT / "tools"))
    import x_video_post  # noqa: E402
    return x_video_post.post_text(spec["title"])


def require_file(slug, path):
    """Exit unless path is the locked reviewed mp4 for this slug."""
    if not SLUG.fullmatch(slug or ""):
        raise SystemExit("::error::reviewed file check needs a slug. Nothing is posted.")
    spec = durable_lock(slug) or manifest_lock(slug)
    if not spec:
        raise SystemExit(f"::error::{slug} has no reviewed lock. Nothing is posted.")
    file_path = Path(path)
    if not file_path.is_file():
        raise SystemExit(f"::error::{slug} reviewed file is missing. Nothing is posted.")
    got = hashlib.sha256(file_path.read_bytes()).hexdigest()
    if got != spec["sha256"]:
        raise SystemExit(
            f"::error::{slug} file sha256 is {got}, the lock is {spec['sha256']}. Nothing is posted.")
    state = load_state(slug) or {}
    claimed = str(state.get("sha256") or "")
    if claimed and claimed != got:
        raise SystemExit(
            f"::error::{slug} file sha256 is {got}, the publish claim is {claimed}. Nothing is posted.")
    print(f"::notice::{slug} matches the locked sha256 {got}.")
    return 0


def retry_push(before, head):
    """Outputs for a push of ops/retry-x/<slug>. A deletion does not post."""
    if not before or set(str(before)) <= {"0"}:
        args = ["diff-tree", "--root", "--no-commit-id", "--name-status", "-r", head, "--", "ops/retry-x"]
    else:
        args = ["diff", "--name-status", before, head, "--", "ops/retry-x"]
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"::error::git {' '.join(args)} failed: {result.stderr.strip()[:200]}")
    slugs = []
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status, path = parts[0][:1], parts[-1]
        if status in ("R", "C"):
            status = "A"
        if status not in ("A", "M"):
            continue
        slug = Path(path).name
        if not SLUG.fullmatch(slug) or not (ROOT / "ops" / "retry-x" / slug).is_file():
            continue
        slugs.append(slug)
    if not slugs:
        print("skip=1")
        return 0
    if len(slugs) != 1:
        raise SystemExit(f"::error::one X retry file only, found {', '.join(slugs)}. Nothing is posted.")
    for line in retry_lines(load_state(slugs[0]), slugs[0]):
        print(line)
    return 0


def drop_retry(slug):
    """Delete ops/retry-x/<slug> after X succeeded, and push that deletion."""
    if not SLUG.fullmatch(slug or ""):
        raise SystemExit("::error::X retry slug is not a slug")
    path = ROOT / "ops" / "retry-x" / slug
    if not path.is_file():
        print(f"::notice::ops/retry-x/{slug} is already gone")
        return 0
    if not x_is_published(load_state(slug)):
        raise SystemExit(f"::error::{slug} is not published on X. ops/retry-x/{slug} stays.")
    bot_identity()
    for _attempt in range(1, 6):
        sync_main()
        target = ROOT / "ops" / "retry-x" / slug
        if not target.is_file():
            print(f"::notice::ops/retry-x/{slug} is already gone")
            return 0
        if not x_is_published(load_state(slug)):
            raise SystemExit(f"::error::{slug} is not published on X. ops/retry-x/{slug} stays.")
        subprocess.run(["git", "rm", "-f", f"ops/retry-x/{slug}"], cwd=ROOT, check=True)
        commit = subprocess.run(["git", "commit", "-qm", f"Remove X retry for {slug}"], cwd=ROOT)
        if commit.returncode != 0:
            raise SystemExit("::error::could not commit the X retry removal")
        push = subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=ROOT)
        if push.returncode == 0:
            print(f"::notice::Removed ops/retry-x/{slug}")
            return 0
        subprocess.run(["git", "reset", "-q", "--hard", "HEAD~1"], cwd=ROOT, check=False)
    raise SystemExit(f"::error::could not push the removal of ops/retry-x/{slug}")


def drop(slug):
    """Delete ops/publish-once/<slug> only after X succeeded, and push that deletion."""
    if not SLUG.fullmatch(slug or ""):
        raise SystemExit("::error::publish-once slug is not a slug")
    path = ROOT / "ops/publish-once" / slug
    if not path.is_file():
        print(f"::notice::{path.relative_to(ROOT)} is already gone")
        return 0
    if not x_is_published(load_state(slug)):
        raise SystemExit(
            f"::error::{slug} is not published on X. ops/publish-once/{slug} stays, so the X post can be tried again.")
    bot_identity()
    for _attempt in range(1, 6):
        sync_main()
        target = ROOT / "ops/publish-once" / slug
        if not target.is_file():
            print(f"::notice::ops/publish-once/{slug} is already gone")
            return 0
        if not x_is_published(load_state(slug)):
            raise SystemExit(
                f"::error::{slug} is not published on X. ops/publish-once/{slug} stays, so the X post can be tried again.")
        subprocess.run(["git", "rm", "-f", f"ops/publish-once/{slug}"], cwd=ROOT, check=True)
        commit = subprocess.run(
            ["git", "commit", "-qm", f"Remove publish-once trigger for {slug}"], cwd=ROOT)
        if commit.returncode != 0:
            raise SystemExit("::error::could not commit the publish-once removal")
        push = subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=ROOT)
        if push.returncode == 0:
            print(f"::notice::Removed ops/publish-once/{slug}")
            return 0
        subprocess.run(["git", "reset", "-q", "--hard", "HEAD~1"], cwd=ROOT, check=False)
    raise SystemExit(f"::error::could not push the removal of ops/publish-once/{slug}")


def main(argv):
    if len(argv) >= 2 and argv[1] == "--drop":
        if len(argv) != 3:
            raise SystemExit("usage: python3 tools/once_video.py --drop <slug>")
        return drop(argv[2])
    if len(argv) >= 2 and argv[1] == "--drop-retry":
        if len(argv) != 3:
            raise SystemExit("usage: python3 tools/once_video.py --drop-retry <slug>")
        return drop_retry(argv[2])
    if len(argv) >= 2 and argv[1] == "--retry-push":
        if len(argv) != 4:
            raise SystemExit("usage: python3 tools/once_video.py --retry-push <before> <head>")
        return retry_push(argv[2], argv[3])
    if len(argv) >= 2 and argv[1] == "--claim":
        if len(argv) != 4:
            raise SystemExit("usage: python3 tools/once_video.py --claim <slug> <run-id>")
        return claim(argv[2], argv[3])
    if len(argv) >= 2 and argv[1] in ("--allow-upload", "--allow-buffer", "--allow-x"):
        if len(argv) != 4:
            raise SystemExit(f"usage: python3 tools/once_video.py {argv[1]} <slug> <run-id>")
        kind = {"--allow-upload": "upload", "--allow-buffer": "buffer", "--allow-x": "x"}[argv[1]]
        return decision_word(kind, argv[2], argv[3])
    if len(argv) >= 2 and argv[1] == "--note":
        if len(argv) != 6:
            raise SystemExit("usage: python3 tools/once_video.py --note <slug> <run-id> <field> <value>")
        return note(argv[2], argv[3], argv[4], argv[5])
    if len(argv) >= 2 and argv[1] == "--legacy-x":
        if len(argv) != 3:
            raise SystemExit("usage: python3 tools/once_video.py --legacy-x <slug>")
        slug = argv[2]
        # ops/x-video is not a publish route. The single publish run posts X.
        print(f"::notice::Refusing ops/x-video for {slug}. X is posted by the publish route. Nothing is posted.",
              file=sys.stderr)
        print("skip=1")
        return 0
    if len(argv) >= 2 and argv[1] == "--require-lock":
        if len(argv) != 3:
            raise SystemExit("usage: python3 tools/once_video.py --require-lock <slug>")
        problem = lock_problem(argv[2])
        if problem:
            raise SystemExit(f"::error::{argv[2]}: {problem}. Nothing is rendered, uploaded or posted.")
        print(f"::notice::{argv[2]} is locked to the reviewed file.", file=sys.stderr)
        return 0
    if len(argv) >= 2 and argv[1] == "--require-file":
        if len(argv) != 4:
            raise SystemExit("usage: python3 tools/once_video.py --require-file <slug> <path>")
        return require_file(argv[2], argv[3])
    if len(argv) >= 2 and argv[1] == "--x-caption":
        if len(argv) != 3:
            raise SystemExit("usage: python3 tools/once_video.py --x-caption <slug>")
        print(x_caption(argv[2]))
        return 0
    if len(argv) >= 2 and argv[1] == "--x-reply":
        if len(argv) != 4:
            raise SystemExit("usage: python3 tools/once_video.py --x-reply <slug> <youtube-url>")
        try:
            print(x_reply(argv[2], argv[3]))
        except ValueError as exc:
            raise SystemExit(f"::error::{exc}. Nothing is posted.") from exc
        return 0
    if len(argv) >= 2 and argv[1] == "--youtube-id":
        if len(argv) != 3:
            raise SystemExit("usage: python3 tools/once_video.py --youtube-id <slug>")
        state = load_state(argv[2]) or {}
        video_id = str(state.get("youtube") or "")
        if YT_ID.fullmatch(video_id):
            print(video_id)
        return 0
    if len(argv) not in (3, 4) or str(argv[1]).startswith("--"):
        raise SystemExit("usage: python3 tools/once_video.py <before> <head> [run-id]")
    run_id = argv[3] if len(argv) == 4 else ""
    kind, slug, error = pick(diff_entries(argv[1], argv[2]), lambda path: (ROOT / path).is_file())
    if error:
        raise SystemExit(f"::error::{error}")
    if not kind:
        print("::notice::No preview-once or publish-once file in this push", file=sys.stderr)
        return 0
    for line in outputs(kind, slug, run_id):
        print(line)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
            sys.exit(1)
        raise
