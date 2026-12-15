#!/usr/bin/env python3
"""One Short from a file committed under ops/preview-once/ or ops/publish-once/.

A push that adds or changes ops/preview-once/<slug> renders that Short and does not upload.
A push that adds or changes ops/publish-once/<slug> uploads that one Short.
The filename is the article slug. Deleting the file does not render anything.
ops/videos-paused stays. This file is the one-slug override.

  python3 tools/once_video.py <before-sha> <head-sha>
  python3 tools/once_video.py --drop <slug>

Stdout is GitHub Actions outputs (key=value). Notices and errors go to stderr.
--drop removes ops/publish-once/<slug> only when that Short is already recorded,
then pushes the deletion so the same file cannot upload a second copy.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
FOLDERS = {"preview-once": "preview", "publish-once": "publish"}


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


def has_story(slug):
    # An approved file is copied by short.py. The story renderer must not replace it.
    if approved_render(slug):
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


def outputs(kind, slug):
    """GitHub output lines for one trigger. A Short that already exists is not rendered again."""
    lines = [f"once={kind}", "langs=en", "thumb=0"]
    if kind == "publish":
        lines.append(f"drop={slug}")
    if not article_exists(slug):
        raise SystemExit(f"::error::no article for {slug}")
    story = has_story(slug)
    if kind == "publish" and recorded(slug):
        print(f"::notice::{slug} already has a Short. The trigger file will be removed. Nothing new is uploaded.", file=sys.stderr)
        lines.append("slugs=")
        lines.append("already=1")
        return lines
    lines.append(f"slugs={slug}")
    if story:
        lines.append(f"story={slug}")
    if kind == "preview":
        lines.append("preview=1")
        print(f"::notice::Preview only for {slug}. Nothing is uploaded.", file=sys.stderr)
    else:
        if story:
            lines.append("qstory=1")
        print(f"::notice::Publish {slug}. Thumbnail is the first frame.", file=sys.stderr)
    return lines


def drop(slug):
    """Delete ops/publish-once/<slug> after the Short is on the ledger, and push that deletion."""
    if not SLUG.fullmatch(slug or ""):
        raise SystemExit("::error::publish-once slug is not a slug")
    path = ROOT / "ops/publish-once" / slug
    if not path.is_file():
        print(f"::notice::{path.relative_to(ROOT)} is already gone")
        return 0
    if not recorded(slug):
        raise SystemExit(f"::error::{slug} was not uploaded. ops/publish-once/{slug} stays, so it can be tried again.")
    subprocess.run(["git", "config", "user.name", "TrendingTesla bot"], cwd=ROOT, check=True)
    subprocess.run(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"], cwd=ROOT, check=True)
    for _attempt in range(1, 6):
        subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=ROOT, check=False)
        subprocess.run(["git", "reset", "-q", "--hard", "origin/main"], cwd=ROOT, check=True)
        target = ROOT / "ops/publish-once" / slug
        if not target.is_file():
            print(f"::notice::ops/publish-once/{slug} is already gone")
            return 0
        if not recorded(slug):
            raise SystemExit(f"::error::{slug} is not on the upload ledger. The trigger file stays.")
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
    if len(argv) != 3:
        raise SystemExit("usage: python3 tools/once_video.py <before> <head>")
    kind, slug, error = pick(diff_entries(argv[1], argv[2]), lambda path: (ROOT / path).is_file())
    if error:
        raise SystemExit(f"::error::{error}")
    if not kind:
        print("::notice::No preview-once or publish-once file in this push", file=sys.stderr)
        return 0
    for line in outputs(kind, slug):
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
