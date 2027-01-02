# AGENTS.md template

Copy the block below into the repository's `AGENTS.md` and replace each line in angle
brackets. Leave the signature placeholders for the PR author to fill in per change.
Keep it short. An agent reads all of it before every task. Everything in it is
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

End agent-assisted PR descriptions with this signature, including when using the CLI.

`Designed by Humans, Built with <AGENT - MODEL>, Reviewed by <AGENT - MODEL>.`

Use confirmed names only. Separate agent and model with a space. While awaiting review, write
`Designed by Humans, Built with <AGENT - MODEL>. Review pending.` Update it after review.

## Rules for this repository

- <Each rule that a change must never break, one line each: files that must not change,
  data that stays private, commands that must not run.>
```
