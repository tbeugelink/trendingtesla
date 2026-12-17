#!/usr/bin/env python3
"""Keep a single-use X refresh token off a stale GitHub Actions snapshot.

GitHub Actions fixes secrets when a workflow run is created. A job that starts
later still has that copy. X refresh tokens are single-use, so a run created
before the latest X_REFRESH_TOKEN write must not call the token endpoint.

This compares the secret's updated_at with the run's created_at. updated_at is
metadata from the GitHub API. The token value is never read and never printed.
When the snapshot is stale, the same workflow is dispatched again and this run
exits without refreshing. After two re-dispatches the run stops.

  python3 tools/x_token_guard.py --workflow x-post.yml
  python3 tools/x_token_guard.py --workflow short-x.yml
  python3 tools/x_token_guard.py --workflow x-reauth.yml
  python3 tools/x_token_guard.py --dispatch-short --slug <slug> \\
      --publish-run <run-id> --youtube-url https://youtu.be/<id>

--dispatch-short starts the X video workflow from the YouTube job. That new run
reads the secrets current at its creation. GH_TOKEN (the workflow token) dispatches.
GH_SECRETS_TOKEN reads the secret timestamp and is the token tools/x_post.py uses
to store a rotated refresh token.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import once_video  # noqa: E402

API = "https://api.github.com"
MAX_ATTEMPT = 2
SHORT_WORKFLOW = "short-x.yml"
ARTICLE_WORKFLOW = "x-post.yml"
REAUTH_WORKFLOW = "x-reauth.yml"
# Workflows that can rotate X_REFRESH_TOKEN. A run of one of these that started
# before this run and finished at or after this run's creation may have replaced
# the snapshot this run is holding.
TOKEN_WORKFLOWS = (
    "x-post.yml",
    "short-x.yml",
    "x-reauth.yml",
    "x-video.yml",
)


def parse_time(value):
    text = str(value or "").strip()
    if not text:
        raise ValueError("empty timestamp")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def completion_stale(runs, run_created_at):
    """True when an earlier X workflow finished at or after this run was created.

    Used when the secret's updated_at cannot be read. Finishing does not prove a
    rotation, so the caller re-dispatches once instead of refreshing.
    """
    created = parse_time(run_created_at)
    for run in runs or []:
        if str(run.get("conclusion") or "") not in ("success", "failure"):
            continue
        try:
            started = parse_time(run.get("created_at") or "")
            finished = parse_time(run.get("updated_at") or "")
        except ValueError:
            continue
        if started < created and finished >= created:
            return True
    return False


def snapshot_stale(secret_updated_at, run_created_at):
    """True when X_REFRESH_TOKEN was written at or after this run was created.

    The same second is treated as stale. The snapshot may or may not include a
    write from that second, and sending an already-rotated token is the failure.
    """
    return parse_time(secret_updated_at) >= parse_time(run_created_at)


def parse_attempt(value):
    try:
        number = int(str(value or "0").strip() or "0")
    except ValueError:
        return 0
    return max(0, number)


def decide(stale, attempt, max_attempt=MAX_ATTEMPT):
    """use, redispatch, or give-up. give-up does not call the token endpoint."""
    if not stale:
        return "use"
    if parse_attempt(attempt) >= max_attempt:
        return "give-up"
    return "redispatch"


def truthy(value):
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def short_dispatch_inputs(slug, publish_run, youtube_url, artifact_run, attempt):
    if not once_video.SLUG.fullmatch(slug or ""):
        raise SystemExit("::error::X dispatch slug is not a slug. Nothing was dispatched.")
    if not once_video.RUN_ID.fullmatch(str(publish_run or "")):
        raise SystemExit("::error::X dispatch needs the publish run id. Nothing was dispatched.")
    if not once_video.YT_URL.fullmatch(youtube_url or ""):
        raise SystemExit("::error::X dispatch needs a youtu.be url. Nothing was dispatched.")
    artifact = str(artifact_run or publish_run)
    if not once_video.RUN_ID.fullmatch(artifact):
        raise SystemExit("::error::X dispatch artifact run id is not a run id. Nothing was dispatched.")
    return {
        "slug": slug,
        "publish_run": str(publish_run),
        "youtube_url": youtube_url,
        "artifact_run": artifact,
        "attempt": str(parse_attempt(attempt)),
    }


def article_dispatch_inputs(slug, dry_run, check_auth, before, after, attempt):
    if slug and not once_video.SLUG.fullmatch(slug):
        raise SystemExit("::error::X dispatch slug is not a slug. Nothing was dispatched.")
    return {
        "slug": slug or "",
        "dry_run": "true" if truthy(dry_run) else "false",
        "check_auth": "true" if truthy(check_auth) else "false",
        "before": before or "",
        "after": after or "",
        "attempt": str(parse_attempt(attempt)),
    }


def reauth_dispatch_inputs(task, attempt):
    task = (task or "check").strip() or "check"
    if task != "check":
        raise SystemExit("::error::Only the X auth check is re-dispatched. This run does not refresh.")
    return {"task": task, "attempt": str(parse_attempt(attempt))}


def inputs_for(workflow, attempt, env):
    if workflow == SHORT_WORKFLOW:
        return short_dispatch_inputs(
            env.get("GUARD_SLUG", ""),
            env.get("GUARD_PUBLISH_RUN", ""),
            env.get("GUARD_YOUTUBE_URL", ""),
            env.get("GUARD_ARTIFACT_RUN", ""),
            attempt,
        )
    if workflow == ARTICLE_WORKFLOW:
        return article_dispatch_inputs(
            env.get("INPUT_SLUG", ""),
            env.get("INPUT_DRY_RUN", ""),
            env.get("INPUT_CHECK_AUTH", ""),
            env.get("BEFORE", ""),
            env.get("AFTER", ""),
            attempt,
        )
    if workflow == REAUTH_WORKFLOW:
        return reauth_dispatch_inputs(env.get("GUARD_TASK", ""), attempt)
    raise SystemExit(f"::error::Unknown X workflow {workflow}. This run does not refresh.")


def execute(workflow, secret_updated_at, run_created_at, attempt, dispatch, env=None):
    """Return use or redispatch. Raise SystemExit on give-up, before any refresh."""
    env = os.environ if env is None else env
    try:
        stale = snapshot_stale(secret_updated_at, run_created_at)
    except ValueError as exc:
        raise SystemExit(
            f"::error::Could not compare X token timestamps ({exc}). This run does not refresh."
        ) from exc
    action = decide(stale, attempt)
    if action == "use":
        return "use"
    if action == "give-up":
        raise SystemExit(
            "::error::X_REFRESH_TOKEN was updated after this run was created, and the "
            "re-dispatch limit was reached. This run does not refresh."
        )
    dispatch(workflow, inputs_for(workflow, parse_attempt(attempt) + 1, env))
    return "redispatch"


def repository():
    return os.environ.get("GITHUB_REPOSITORY", "").strip()


def actions_token():
    return os.environ.get("GH_TOKEN", "").strip() or os.environ.get("GITHUB_TOKEN", "").strip()


def secrets_token():
    return os.environ.get("GH_SECRETS_TOKEN", "").strip()


def mask(value):
    if value and os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true":
        print(f"::add-mask::{value}", flush=True)


def write_output(key, value):
    print(f"{key}={value}")
    path = os.environ.get("GITHUB_OUTPUT", "")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"{key}={value}\n")


def github_json(method, url, token, payload=None):
    """GitHub REST call. Returns (status, parsed JSON or None). The token is not logged."""
    data = None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "trendingtesla-x-token-guard",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            status = resp.status
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read().decode("utf-8", "replace")
        except Exception:
            raw = ""
    except urllib.error.URLError:
        return 0, None
    if not raw:
        return status, None
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, None


def secret_updated_at(repo, token):
    """Return updated_at, or None when the API will not show secret metadata."""
    status, data = github_json(
        "GET", f"{API}/repos/{repo}/actions/secrets/X_REFRESH_TOKEN", token)
    updated = data.get("updated_at") if isinstance(data, dict) else ""
    if status == 200 and updated:
        return str(updated)
    if status in (401, 403, 404):
        return None
    raise SystemExit(
        "::error::Could not read X_REFRESH_TOKEN updated_at "
        f"(HTTP {status}). This run does not refresh."
    )


def completed_runs(repo, token):
    """Recent completed runs of workflows that rotate X_REFRESH_TOKEN."""
    found = []
    for workflow in TOKEN_WORKFLOWS:
        status, data = github_json(
            "GET",
            f"{API}/repos/{repo}/actions/workflows/{workflow}/runs?status=completed&per_page=5",
            token,
        )
        if status == 404 and workflow == SHORT_WORKFLOW:
            continue
        if status != 200 or not isinstance(data, dict):
            raise SystemExit(
                "::error::Could not list completed X workflow runs "
                f"(HTTP {status}). This run does not refresh."
            )
        found.extend(data.get("workflow_runs") or [])
    return found


def run_created_at(repo, token, run_id):
    if not once_video.RUN_ID.fullmatch(str(run_id or "")):
        raise SystemExit("::error::This run has no numeric id. This run does not refresh.")
    status, data = github_json("GET", f"{API}/repos/{repo}/actions/runs/{run_id}", token)
    created = data.get("created_at") if isinstance(data, dict) else ""
    if status != 200 or not created:
        raise SystemExit(
            "::error::Could not read this run's created_at "
            f"(HTTP {status}). This run does not refresh."
        )
    return str(created)


def dispatch_workflow(repo, token, workflow, inputs):
    status, _data = github_json(
        "POST",
        f"{API}/repos/{repo}/actions/workflows/{workflow}/dispatches",
        token,
        {"ref": "main", "inputs": inputs},
    )
    if status not in (204, 200, 201):
        raise SystemExit(
            f"::error::Could not dispatch {workflow} (HTTP {status}). This run does not refresh."
        )
    return status


def guard(workflow):
    repo = repository()
    secret = secrets_token()
    action = actions_token()
    run_id = os.environ.get("GITHUB_RUN_ID", "").strip()
    if not repo or not secret or not action or not run_id:
        raise SystemExit(
            "::error::Missing GitHub repository, run id, GH_SECRETS_TOKEN, or the workflow token. "
            "This run does not refresh."
        )
    mask(secret)
    mask(action)
    created = run_created_at(repo, action, run_id)
    updated = secret_updated_at(repo, secret)
    if updated is None:
        print("::notice::X_REFRESH_TOKEN updated_at is not readable. Comparing completed X workflow runs.")
        stale = completion_stale(completed_runs(repo, action), created)
        # execute() compares timestamps. Equal counts as stale, so a fresh
        # fallback uses a stamp strictly before this run.
        secret_stamp = "9999-01-01T00:00:00Z" if stale else "1970-01-01T00:00:00Z"
        stamp_label = "a completed X workflow" if stale else "no later X workflow"
    else:
        secret_stamp = updated
        stamp_label = updated
    attempt = parse_attempt(os.environ.get("GUARD_ATTEMPT") or os.environ.get("INPUT_ATTEMPT") or "0")

    def dispatch(name, inputs):
        dispatch_workflow(repo, action, name, inputs)

    try:
        result = execute(workflow, secret_stamp, created, attempt, dispatch)
    except SystemExit:
        write_output("stale", "1")
        raise
    if result == "redispatch":
        write_output("stale", "1")
        print(
            f"::notice::X token snapshot is stale ({stamp_label} versus this run's "
            f"created_at {created}). Dispatched a new run. This run does not refresh."
        )
        return 0
    write_output("stale", "0")
    print(
        f"::notice::X token snapshot is current ({stamp_label}, run created_at {created}). "
        "This run may refresh."
    )
    return 0


def dispatch_short(args):
    repo = repository()
    token = actions_token()
    if not repo or not token:
        raise SystemExit("::error::Missing GITHUB_REPOSITORY or the workflow token. The X workflow was not started.")
    mask(token)
    inputs = short_dispatch_inputs(args.slug, args.publish_run, args.youtube_url, args.artifact_run, "0")
    dispatch_workflow(repo, token, SHORT_WORKFLOW, inputs)
    print(f"::notice::Started a fresh X run for {args.slug}.")
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description="Dispatch X work onto a fresh secret snapshot.")
    parser.add_argument("--workflow", default="")
    parser.add_argument("--dispatch-short", action="store_true")
    parser.add_argument("--slug", default="")
    parser.add_argument("--publish-run", default="")
    parser.add_argument("--youtube-url", default="")
    parser.add_argument("--artifact-run", default="")
    args = parser.parse_args(argv[1:])
    if args.dispatch_short:
        return dispatch_short(args)
    if args.workflow not in (SHORT_WORKFLOW, ARTICLE_WORKFLOW, REAUTH_WORKFLOW):
        raise SystemExit("usage: python3 tools/x_token_guard.py --workflow <x-post.yml|short-x.yml|x-reauth.yml>")
    return guard(args.workflow)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
            sys.exit(1)
        raise
