"""Turn a repository's list of checks into the jobs to run.

A wrong list stops the run and says what is wrong. It never drops a word quietly,
because a check that was never run would otherwise look like one that passed.
"""

import json
import os
import re

WORD = re.compile(r"[a-z][a-z0-9-]*")
PYTHON = re.compile(r"3\.[0-9]+")
MINIMUM = ("lint", "test")
ALONE = "deep"
#: Runs in its own job, from the shared commit, never through the repository's Makefile.
SHARED = "sealed"
#: Names that mean something else, on the pull request page or in the Makefile.
RESERVED = frozenset(("list", "workflows", "required", "help", "setup", "check", "version", "dist"))


def _texts(text, what):
    try:
        values = json.loads(text)
    except ValueError:
        raise ValueError("%s is not a JSON list: %r" % (what, text)) from None
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ValueError("%s must be a JSON list of words: %r" % (what, text))
    if len(set(values)) != len(values):
        raise ValueError("%s names something twice: %r" % (what, values))
    return values


def build(checks, python):
    """One entry per job. `test` runs on every Python, every other check on the last."""
    words = _texts(checks, "checks")
    versions = _texts(python, "python")
    for word in words:
        if not WORD.fullmatch(word):
            raise ValueError("not a check's name: %r" % word)
        if word in RESERVED:
            raise ValueError("%r is reserved and cannot be a check" % word)
    for version in versions:
        if not PYTHON.fullmatch(version):
            raise ValueError("not a Python version: %r" % version)
    if ALONE in words and words != [ALONE]:
        raise ValueError("%r runs alone, from its own workflow file" % ALONE)
    missing = [word for word in MINIMUM if word not in words]
    if missing and words != [ALONE]:
        raise ValueError("every repository runs lint and test; missing %s in %r"
                         % (" and ".join(missing), words))
    last = versions[-1] if versions else ""
    jobs = []
    for word in words:
        if word == SHARED:
            continue
        if word == "test" and len(versions) > 1:
            jobs += [{"check": word, "label": "test (%s)" % version, "python": version}
                     for version in versions]
        else:
            jobs.append({"check": word, "label": word, "python": last})
    return jobs


def main():
    try:
        checks = os.environ.get("CHECKS", "")
        jobs = build(checks, os.environ.get("PYTHON", ""))
        sealed = SHARED in json.loads(checks)
    except ValueError as problem:
        print("::error::" + " ".join(str(problem).split()))
        return 1
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write("matrix=%s\n" % json.dumps(jobs))
    if sealed:
        print("sealed, from the shared commit")
    for job in jobs:
        print("make %s%s" % (job["check"], " on Python " + job["python"] if job["python"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
