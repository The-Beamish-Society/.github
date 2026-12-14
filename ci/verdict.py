"""Decide the one check GitHub enforces: every job succeeded, or this fails."""

import json
import os

JOBS = ("list", "run", "sealed", "workflows")


def problems(needs):
    """What stops a merge, one sentence each. `needs` is GitHub's `toJSON(needs)`."""
    try:
        results = json.loads(needs)
    except ValueError:
        results = None
    if not isinstance(results, dict):
        return ["the results of the other jobs could not be read"]
    found = []
    for job in JOBS:
        entry = results.get(job)
        result = entry.get("result") if isinstance(entry, dict) else None
        if result != "success":
            found.append("%s: %s" % (job, result or "no result"))
    return found


def main():
    found = problems(os.environ.get("NEEDS", ""))
    for problem in found:
        print("::error::" + " ".join(problem.split()))
    if not found:
        print("Every check passed.")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
