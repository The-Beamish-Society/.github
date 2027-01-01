# One approved source archive

A trial recorded the checksums of files under active development. Version 1.1.1
permits one specific list to point at an immutable copy of each input. The
original files must remain unchanged in the migration. Only a later change
can edit a live file, and only if no other list seals it.

## Approval

The shared checker binds its approval to the numeric GitHub repository ID,
the repository-relative list path and the exact bytes of the original list.
The three values are separated by single NUL bytes, with no extra terminator.
The SHA-256 digest of this sequence is `ARCHIVE_APPROVAL` in `ci/sealed.py`.
This keeps repository details out of the public standard. The digest is a
public identifier. Approval comes from review and release of the shared code.
The release test pins that value independently of the synthetic approvals.

The checker reads the caller's [repository ID from GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/variables).
It accepts no approval from the caller's files, workflow inputs or exceptions
list. Missing or different IDs leave ordinary sealing in force. Maintainers
with access to the original repository can independently reproduce the digest.
Set `LIST` to the path, `BASE` to the original commit and `GITHUB_REPOSITORY_ID`
to the ID from GitHub, then run the following from that repository.

```sh
python3 -I - "$GITHUB_REPOSITORY_ID" "$LIST" "$BASE" <<'PY'
import hashlib, subprocess, sys
repo, path, commit = sys.argv[1:]
data = subprocess.check_output(["git", "show", commit + ":" + path])
print(hashlib.sha256(b"\0".join([repo.encode(), path.encode(), data])).hexdigest())
PY
```

## Acceptance checks

- The list stays in place and keeps its mode. Only the original canonical
  lines are eligible. Each line contains 64 lowercase hexadecimal digits,
  two spaces and a root-relative path using only `[a-zA-Z0-9_./-]`. Every
  line ends in a single LF, including the last. Empty components, `.`, `..`
  and repeated paths fail. The rewrite keeps all hashes and their order
  and adds the list directory and `snapshot/` before each original name.
- The snapshot directory must be new. It must contain exactly those copies.
  Every copy must be a regular file with the original Git object and mode.
  Each original must match its checksum. Ambiguous paths fail.
- Every original file is still checked against the base. The checker keeps
  enforcing every other seal. A successful migration prints `archived` and
  the list path in the `check / sealed` job log. A failed comparison never
  reports a successful archive. The new list has different bytes, so the approval cannot
  be reused on the migrated base. The new list and copies are sealed normally.

When the log says `no matching archive approval`, check the caller ID, list
path and original bytes against the approved digest. When those match, a
refusal identifies the failed condition, such as an existing snapshot,
a changed copy mode or an unexpected inventory. File errors refer to the
line in the original list. Named Git refs are resolved once per comparison
so the inventory checks use the same commits as the file checks.

Run `make setup` and `make check`. For the focused tests run
`.venv/bin/python -B -m unittest -v tests.test_archive tests.test_sealed`.
They use temporary Git repositories and a synthetic approval. They cover
the handover, later edits, wrong callers, list edits, missing and altered
copies, links, modes, extra files, other seals and invalid original hashes.

The owner merges the shared change, waits for the required check on the
merge and tags the release. The caller pins that release's exact commit
in a dedicated migration PR. Verify the migration and the later live edit
as separate comparisons. The approval can be retired in a future release
once the caller has merged the migration and verified its default branch.
