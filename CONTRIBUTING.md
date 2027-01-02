# Contributing

Thank you for helping. A repository with its own `CONTRIBUTING.md` follows that one; this
page is for all the others.

## Before you start

- Search the open issues first.
- For anything larger than a small fix, open an issue and agree on the idea before you write it.
- Never put passwords, tokens or other people's private data in an issue, a log or a commit.
- Report a security problem privately. [SECURITY.md](SECURITY.md) says how.

## Making a change

```console
make          # what you can run here
make setup    # get ready from a clean checkout
make check    # everything CI will check
```

1. Make a branch, and keep the change to one thing.
2. Add or change a test that fails without your change.
3. Run `make check`.
4. Open a pull request that says what changed, why, and how you checked it.

The pull request page shows the same names as your terminal. If `check / lint` is red,
`make lint` shows you why. Nobody can merge while `check / required` is red.

## Working with an AI agent

That is welcome. You are responsible for what you submit. Read it and run it.

### PR signature

End an agent-assisted pull request description with this line, even when you supply the
description from the command line.

`Designed by Humans, Built with <AGENT - MODEL>, Reviewed by <AGENT - MODEL>.`

Here is an example after review.

> Designed by Humans, Built with Codex GPT-6.3 Astra, Reviewed by Claude Opus 5.5.

Replace each `<AGENT - MODEL>` with the agent name, a space and the model name.
List multiple contributors with “and”.
If you cannot confirm a model, give the agent name alone. Use “Humans” for a role
performed entirely by people.

While review is outstanding, use the shorter form below. Update it when review finishes.
If a new revision needs another review, return to the pending wording. Reviewer credit
records who reviewed the change. The verdict stays in the review record.

> Designed by Humans, Built with Codex GPT-6.3 Astra. Review pending.

Everyone here follows the [Code of Conduct](CODE_OF_CONDUCT.md).
