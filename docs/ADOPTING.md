# Adopting the standard

The standard is a floor. A repository keeps every stricter rule and every extra check it has.

## 1. A Makefile

Give what the repository already does the common names. A target may call a script, `npm` or
anything else.

```make
.DEFAULT_GOAL := help
.PHONY: help setup lint test check

help: ## What you can run here
	@awk -F ':.*## ' '/^[a-z-]+:.*## / { printf "make %-8s %s\n", $$1, $$2 }' Makefile

setup: ## Get ready from a clean checkout
	python3 -m venv .venv
	.venv/bin/python -m pip install --quiet -r requirements-dev.txt

lint: ## Style and obvious mistakes
	.venv/bin/python -m ruff check .

test: ## The tests
	.venv/bin/python -m unittest discover -s tests

check: lint test ## Everything CI runs through make
```

- `setup` must work from a clean checkout, on a person's computer as well as in CI.
- A repository with nothing to lint or test yet says so in that target and succeeds.
- List every target in `.PHONY`. Without it, a file or folder called `test` stops `make test`
  from running, and it still succeeds. CI refuses a check that would run nothing.

## 2. `.github/workflows/ci.yml`

Copy this, and use the commit of the [newest release](https://github.com/The-Beamish-Society/.github/releases/latest).

```yaml
name: ci

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  check:
    uses: The-Beamish-Society/.github/.github/workflows/check.yml@<40-character commit>  # v1.0.0
    with:
      checks: '["lint", "test"]'
      python: '["3.11", "3.15"]'
```

- `checks` must hold `lint` and `test`. Every other word is a Makefile target of that name.
- `python` is optional. `test` runs on every version, and the rest run on the last.
  [Which versions](#which-python-versions) says what to list.
- `node` (one version) and `timeout-minutes` (20 unless you say otherwise) are optional.
- Keep the job's name, `check`. The rule looks for `check / required`.
- `check / workflows` is added by itself. It reads the repository's workflow files for
  mistakes (actionlint) and security problems (zizmor).
- The shared workflow takes no secrets. A check that needs one keeps its own workflow file,
  and that repository's rule requires it as well.

Add `github-actions` to `.github/dependabot.yml`, so that new versions of the shared workflow
arrive as pull requests.

### When to split a test suite

Treat an unsplit suite as one shard. Time each CI shard including fixtures. Exclude queue
time, checkout and `make setup`. Compare runs on the same kind of runner and runtime version.

When a suite or shard regularly takes 10 minutes or more, split or rebalance it.
Unequal splits are fine. The 10-minute threshold is advisory. Set a 15-minute timeout
per shard. A timeout fails the required check.

Use measured runtimes to leave room below 10 minutes. Moving slow integration tests
into a four-minute shard might leave eight minutes of unit tests.

Run every shard inside `make test`. Only `test` runs on every listed Python version.
Adding `test-integration` to `checks` would run it only on the last version. Run the full
suite exactly once per required configuration. Have `make test` fail if any shard fails
or goes missing.

The shared workflow's `timeout-minutes` covers the whole job, including setup. Allow
time for all shards, especially if they run in sequence. The job timeout cannot enforce
individual shard limits. Set those in the repository's test runner.

### Which Python versions

List the two ends: the oldest version the repository says it supports (`requires-python`,
or what its README promises) and the newest stable release. Code breaks at the ends: new
syntax fails on the oldest, a removed API fails on the newest. A version in between almost
never fails alone, so it adds time and catches little.

- **Installed by other people** (a package, a tool, a catalog): the two ends.
- **A published library with no dependencies, where a run is cheap:** every version from the
  oldest to the newest is fine.
- **Ships its own pinned runtime** (a container image, a fixed Node): that one version only.
  What the image runs is the only version that matters.

When a new Python is released (each October), move the newest end to it once
`actions/setup-python` offers it. Do not list a version before its final release in a
required check.

## 3. The layers that fit

| Word | What a pass proves |
|---|---|
| `package` | It builds, installs into a clean environment without the source, and starts |
| `image` | The Docker image builds and passes a basic check. Nothing is published |
| `web` | The production build works and the page loads |
| `sealed` | Frozen evidence is exactly as it was |

A layer should test what people will receive, not the source tree.

`sealed` is the one word that does not run your Makefile. The shared workflow runs its own
`ci/sealed.py`, from the commit you pin, in a job of its own (`check / sealed`), for every
repository. Sealing is a property of the base, not of any workflow file: every `*.sha256` or
`SHA256SUMS` list on the base is sealed, so a pull request has no word to drop. A repository
with no lists passes. List `sealed` in `checks` to say that you rely on it. It compares the
change's commit with a base it has proved, by git object, never the files on disk:
- Every list on the base is sealed, with every file it names that is in the repository. A
  name is read from the list's folder and from the repository root; both are sealed when both
  exist.
- A sealed file or list that changed, moved, went missing or became a link fails, even when a
  file and its list change together. The [one approved archive migration](SEAL-MIGRATION.md)
  can change one specific list to point at byte-identical copies. Every source file remains
  frozen throughout that migration.
- New files and new lists are allowed, but a new list must verify.
- A list on the base that cannot be checked fails by name, unless the base's
  `.github/sealed-exceptions.txt` names it (one path a line, `#` for a comment). Only the
  base's copy counts, and an exception never lets a sealed file change.

A list's lines may be GNU (`<hash>  name`, `\` for an escaped name) or BSD (`SHA256 (name) =
<hash>`). A line that cannot be read, an unknown escape, a name that is a link, or a missing
name with a backslash or a control character fails even on an excepted list.

The base: for a pull request, GitHub's merge parent, once the merge is shown to be that pull
request's. For a push to the default branch, the commit before it, once it is behind the push
(a rewritten history fails); its own first push is compared with nothing, so every list in it
must verify. For a push to any other branch, and where the event gives no base (a manual or
scheduled run, a merge queue), where the commit meets the default branch. A pull request into
a branch other than the default one is compared with that branch, so only the pull request
into the default branch, and the push to it, prove the default branch keeps its seals.

One limit no script can close: a pull request can edit its own workflow file (pin an older
shared version, or replace the job that reports `check / required`), and GitHub reads the
required check from the pull request's own workflow. A repository that relies on `sealed`
needs a person to review every change under `.github/workflows/` before it merges.

For historical trials, copy the measured inputs into a dedicated snapshot directory before
creating the checksum list. Use repository-relative paths to the copies. Check that the
names do not also resolve against the list's directory. A checksum list naming a live
source file prevents later edits to that file.

For a local `make sealed`, run the pinned script against the branch point with
`python3 -I sealed.py --base "$(git merge-base origin/main HEAD)"`.
To reproduce the [approved archive comparison](SEAL-MIGRATION.md) locally, set
`GITHUB_REPOSITORY_ID` to the caller's numeric ID from GitHub. Actions supplies it
automatically. An absent or different ID leaves the original list frozen.

Slow checks, such as mutation testing, go in a target called `deep`. It runs from its own
`.github/workflows/deep.yml`, nightly and by hand, with `checks: '["deep"]'`. Call that job
`deep`, not `check`: otherwise it would report `check / required` for checks it never ran.

## 4. Files

A README that says what the repository is, its status, and that `make check` verifies it. A
LICENSE, if it is public. The security, contributing and conduct pages come from here, unless
the repository is outside The Beamish Society or needs its own.

An `AGENTS.md`, tracked, for any agent that works on the repository: what it is, that
`make setup` then `make check` is the one gate, how a change lands (a pull request, the
required check, who merges), and the repository's own hard rules. It is public and short: no
secrets, private project names or anything a reader of the repository should not see. Private
notes stay in files git ignores. Claude Code reads `CLAUDE.md`, so a repository that wants it
adds a `CLAUDE.md` holding the one line `@AGENTS.md`. [AGENTS-template.md](AGENTS-template.md)
is a starting point.

### PR signature

Use the [standard signature](../CONTRIBUTING.md#pr-signature) at the end of agent-assisted
pull request descriptions. If your repository has its own template, include the instructions
from the [shared PR template](../.github/pull_request_template.md). Builders who supply the
description directly include the signature themselves.

## 5. Settings

- `main` changes only through a pull request with `check / required` green, from GitHub
  Actions. No force push, no deletion, and nobody is exempt.
- Merged branches are deleted.
- Workflow tokens are read-only, and Actions must be pinned to a full commit.
- Dependency alerts are on. A public repository also has secret scanning, push protection and
  private vulnerability reports.

`make audit`, here, shows what is missing. No one sign-in sees every account's private
repositories and settings, and it says "could not see" for the rest.

## Releases

Add `version` (prints the version, and nothing else) and `dist` (writes the files to publish
into a new `dist/`) to the Makefile, and `.github/workflows/publish.yml`:

```yaml
name: publish

on:
  push:
    tags: ["v*"]

permissions:
  contents: read

jobs:
  release:
    permissions:
      contents: write
      checks: read
    uses: The-Beamish-Society/.github/.github/workflows/release.yml@<40-character commit>  # v1.0.0
    with:
      python: "3.11"
```

A tag `v1.2.3` is refused unless the version is 1.2.3, the commit is on the main branch and
passed `check / required`, and nothing is published under that tag. A published file is never
replaced: release a new version instead.
