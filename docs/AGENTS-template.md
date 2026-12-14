# AGENTS.md template

Copy the block below into the repository's `AGENTS.md` and replace each line in angle
brackets. Keep it short: an agent reads all of it before every task. Everything in it is
public, so it holds no secrets, no private project names and nothing a reader of the
repository should not see. Private notes go in a file git ignores.

```markdown
# <Repository name>

<One or two sentences: what this repository is and who it is for.>

## Checking a change

Run `make setup` once, then `make check`. It runs what CI's required check runs, and a change
is ready only when it passes. `make help` lists the other words. <Anything `make check` does
not cover, such as a slow check that runs only in CI, and how to run it.>

## How a change lands

A pull request to `main`. <The required check's name>, and <who merges>. Nobody pushes to
`main` directly.

## Rules for this repository

- <Each rule that a change must never break, one line each: files that must not change,
  data that stays private, commands that must not run.>
```
