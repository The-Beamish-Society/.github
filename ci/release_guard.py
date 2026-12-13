"""Refuse a release that did not earn it.

The tag must match the version, the commit must be on the main branch and have passed
`check / required`, and nothing may be published under the tag yet. Anything that
cannot be looked up is a refusal.
"""

import json
import os
import subprocess

REQUIRED = "check / required"
GITHUB_ACTIONS = 15368


def problems(tag, version, on_main, check_runs, release_exists):
    """What is wrong with this release, one sentence each."""
    found = []
    if not version or tag != "v" + version:
        found.append("the tag is %s and the version is %s" % (tag, version or "missing"))
    if not on_main:
        found.append("the tagged commit is not on the main branch")
    verdicts = [run.get("conclusion") for run in check_runs
                if run.get("name") == REQUIRED
                and (run.get("app") or {}).get("id") == GITHUB_ACTIONS]
    if not verdicts or any(verdict != "success" for verdict in verdicts):
        found.append("%s has not passed on this commit: %s"
                     % (REQUIRED, ", ".join(str(v) for v in verdicts) or "it never ran"))
    if release_exists:
        found.append("%s is already published, and a published file is never replaced" % tag)
    return found


def _run(*argv, env=None):
    return subprocess.run(argv, capture_output=True, text=True, check=False, env=env)


def _version():
    """The repository's own answer. Its code never sees the token."""
    env = {name: value for name, value in os.environ.items()
           if name not in ("GH_TOKEN", "GITHUB_TOKEN")}
    done = _run("make", "--silent", "--no-print-directory", "version", env=env)
    return done.stdout.strip() if done.returncode == 0 else ""


def _on_main(sha, branch):
    """Whether `sha` was itself a state of the main branch, not only merged into it.
    The branch has its full name, because a tag may be called `origin/main`."""
    done = _run("git", "rev-list", "--first-parent", "refs/remotes/origin/" + branch)
    return done.returncode == 0 and sha in done.stdout.split()


def _check_runs(repository, sha):
    done = _run("gh", "api", "--method", "GET",
                "repos/%s/commits/%s/check-runs" % (repository, sha),
                "-f", "check_name=" + REQUIRED, "-f", "per_page=100")
    if done.returncode != 0:
        raise ValueError("the checks on this commit could not be read")
    answer = json.loads(done.stdout)
    runs = answer.get("check_runs") if isinstance(answer, dict) else None
    if not isinstance(runs, list) or answer.get("total_count") != len(runs):
        raise ValueError("the checks on this commit could not be read in full")
    return runs


def _release_exists(repository, tag):
    done = _run("gh", "api", "repos/%s/releases/tags/%s" % (repository, tag))
    if done.returncode == 0:
        return True
    if "HTTP 404" in done.stderr:
        return False
    raise ValueError("whether %s is already published could not be read" % tag)


def main():
    tag, sha = os.environ["TAG"], os.environ["SHA"]
    repository = os.environ["REPOSITORY"]
    try:
        looked_up = (_on_main(sha, os.environ.get("DEFAULT_BRANCH", "main")),
                     _check_runs(repository, sha), _release_exists(repository, tag))
        # Asking for the version runs the tagged code, so everything else comes first.
        found = problems(tag, tag[1:], *looked_up) or problems(tag, _version(), *looked_up)
    except ValueError as problem:
        found = [str(problem)]
    for problem in found:
        print("::error::" + " ".join(problem.split()))
    if not found:
        print("%s may be released." % tag)
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
