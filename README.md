# The Beamish Society's repository standard

The same few commands and the same few checks in every repository, so that nobody has to
learn each one, whether they are a person, an agent or a CI server.

```console
make          # what you can run here
make setup    # get ready from a clean checkout
make check    # everything CI will check
```

A pull request shows the same words:

```
✓ check / lint
✓ check / test (3.11)
✓ check / test (3.14)
✓ check / package
✓ check / workflows
✓ check / required      the one that must be green to merge
```

If `check / lint` is red, run `make lint`.

## What is here

| | |
|---|---|
| [`docs/ADOPTING.md`](docs/ADOPTING.md) | How a repository adopts the standard |
| [`.github/workflows/check.yml`](.github/workflows/check.yml) | The shared checks |
| [`.github/workflows/release.yml`](.github/workflows/release.yml) | The shared release |
| [`ci/`](ci) | The decisions those two make, as small tested scripts |
| [`tools/audit.py`](tools/audit.py) | `make audit`: compares GitHub settings with the standard, and changes nothing |
| [`settings/org-ruleset.json`](settings/org-ruleset.json) | The rule that stops a red merge |
| [`SECURITY.md`](SECURITY.md), [`CONTRIBUTING.md`](CONTRIBUTING.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) | The pages GitHub shows for every repository here without its own |

## Status

Version 1. In use here first, and in other repositories one at a time.

## What a green check does not promise

A pull request can change its own `ci.yml`. The rule proves that a check with the right name
passed, not that the file behind it is untouched. A reviewer sees the change, and
`make audit` compares each file with what it should hold.

MIT licensed.
