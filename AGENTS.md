# The Beamish Society: shared files and checks

The Society's `.github` repository: the shared CI workflow every adopted repository calls
(`.github/workflows/check.yml`, with `ci/plan.py`, `ci/verdict.py` and `ci/sealed.py`), the
release workflow, the shared community pages, and the standard itself (`docs/ADOPTING.md`).

## Checking a change

Run `make setup` once, then `make check`: ruff, zizmor on the workflows, and the tests. `make
audit` compares every repository's GitHub settings with the standard; it only reads. `make
help` lists the rest.

## How a change lands

A pull request to `main` whose `check / required` passes; the owner merges it. Nobody pushes to `main` directly.
End agent-assisted PR descriptions with the [PR signature](CONTRIBUTING.md#pr-signature).

## Rules for this repository

- Callers pin the shared workflow by commit, so a change reaches them only as a new version:
  bump `VERSION`, merge, wait for `main`'s CI on the merge to finish, then the owner tags it.
- Never loosen a check quietly. A rule a check enforces is changed in its tests on purpose.
- Nothing here holds a secret, and the shared workflow takes none.
