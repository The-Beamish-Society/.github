"""`sealed`: frozen evidence is exactly as it was.

It compares two commits, never the files on disk: the change (`--head`, HEAD by default)
with a base it has proved (`choose_base`). It runs for every repository: every checksum list
on the base (a file named `*.sha256` or `SHA256SUMS`) is
sealed, and so is every file it names that is in the repository. A sealed file or list that
changed (by git object and mode), moved, went missing or became a link fails, even when a
file and its list were changed together. New files and new lists are allowed; a new list
must verify. A list on the base that cannot be checked (a named file not in the repository,
an old mismatch, a line that is not a checksum) fails by name, unless the base's own
exceptions list names it. Only the base's exceptions list counts, so a change cannot excuse
itself, and an exception never lets a sealed file change. A single independently
approved source list may be repointed to exact copies in a new snapshot directory.
The migration still checks every original file against the base.

In CI the shared workflow runs this file from its own pinned commit, never the repository's
copy. Standard library only. It only reads.

    python3 -I sealed.py --base <commit>                          a push, or by hand
    python3 -I sealed.py --pr-head <sha> --pr-base <sha>          a pull request
"""

import argparse
import hashlib
import os
import posixpath
import re
import subprocess
import sys

EXCEPTIONS = ".github/sealed-exceptions.txt"
# The shared release approves one repository, list path and exact previous list.
# See docs/SEAL-MIGRATION.md. There is no caller-supplied list of approvals.
ARCHIVE_APPROVAL = "197f539f244222c3a4922f8fd13f130d9eeb7d6c14ced2265a7c739fd00d0337"
LINE = re.compile(r"([0-9a-fA-F]{64}) [ *](.+)")
BSD = re.compile(r"SHA256 \((.+)\) = ([0-9a-fA-F]{64})")
LINK = "120000"


class UsageError(Exception):
    pass


def _decode(data):
    """Text from git, keeping any byte that is not UTF-8 (a path git allows) instead of failing."""
    return data.decode("utf-8", "surrogateescape")


def _git(root, *args, text=True):
    done = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=root,
                          capture_output=True, check=False)
    if done.returncode:
        raise UsageError("git %s: %s" % (" ".join(args[:2]), _decode(done.stderr).strip()))
    return _decode(done.stdout) if text else done.stdout


def is_list(path):
    name = posixpath.basename(path)
    return name.endswith(".sha256") or name == "SHA256SUMS"


def _tree(root, base):
    """path -> (mode, object id) for every file in the base commit."""
    out = _git(root, "ls-tree", "-r", "-z", base)
    tree = {}
    for entry in out.split("\0"):
        if not entry:
            continue
        head, path = entry.split("\t", 1)
        mode, kind, oid = head.split()
        if kind == "blob":
            tree[path] = (mode, oid)
    return tree


def _blob(root, oid):
    return _git(root, "cat-file", "blob", oid, text=False)


def _unescape(name):
    """A GNU sha256sum name from a line that begins with a backslash, or None when it holds
    an escape other than `\\\\` and `\\n`."""
    out, i = [], 0
    while i < len(name):
        if name[i] == "\\":
            if i + 1 >= len(name) or name[i + 1] not in "\\n":
                return None
            out.append("\n" if name[i + 1] == "n" else "\\")
            i += 2
        else:
            out.append(name[i])
            i += 1
    return "".join(out)


def _entries(data):
    """(line number, digest, name) for each checksum line, and the numbers of unreadable ones.
    Lines are split on newlines only. A byte-order mark, GNU escapes and BSD-style lines are
    read."""
    good, bad = [], []
    text = _decode(data)
    if text.startswith("\ufeff"):
        text = text[1:]
    for number, line in enumerate(text.split("\n"), 1):
        carriage = line.endswith("\r")
        line = line[:-1] if carriage else line
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        escaped = line.startswith("\\")
        body = line[1:] if escaped else line
        match, bsd = LINE.fullmatch(body), BSD.fullmatch(body)
        if match:
            want, name = match.group(1), match.group(2)
        elif bsd:
            want, name = bsd.group(2), bsd.group(1)
        else:
            bad.append(number)
            continue
        if escaped:
            name = _unescape(name)
            if name is None:
                bad.append(number)
                continue
        # A name may itself end in a carriage return; both spellings are looked for.
        good.append((number, want.lower(), [name, name + "\r"] if carriage else [name]))
    return good, bad


def _unsafe(name):
    """A name whose spelling the list's format may have changed: never excused when missing."""
    return "\\" in name or any(ord(char) < 32 or ord(char) == 127 for char in name)


#: git's empty tree: the base of a branch's first push, so every list in it is new and must verify.
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def _usable(root, rev):
    """Whether `rev` names a commit that can be compared with (never all zeros)."""
    if not rev or not re.fullmatch(r"[0-9a-zA-Z_./^~-]+", rev) or re.fullmatch(r"0+", rev):
        return False
    done = subprocess.run(["git", "cat-file", "-e", rev + "^{commit}"], cwd=root,
                          capture_output=True, check=False)
    return done.returncode == 0


def default_base(root, ref, head="HEAD"):
    """Where `head` meets the default branch: the base for a run whose event gives none (a
    manual or scheduled run, a merge queue) and for a branch's first push. `ref` is a full ref
    name (refs/remotes/origin/main), so a branch or tag of the same short name cannot stand in."""
    if not re.fullmatch(r"refs/[0-9A-Za-z._/-]*[0-9A-Za-z._-]", ref or "") or ref.endswith("/"):
        raise UsageError("no base from the event, and no full default-branch ref (%r)" % ref)
    done = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "--end-of-options",
                           ref + "^{commit}"], cwd=root, capture_output=True, check=False)
    if done.returncode != 0:
        raise UsageError("no base from the event, and the default branch %r cannot be read" % ref)
    return _git(root, "merge-base", ref, head).strip()


def push_base(root, before, head="HEAD"):
    """`before`, once it is shown to be behind `head`: a rewritten history has no base to trust."""
    if not _usable(root, before):
        raise UsageError("no usable base commit: a branch's first push, or an unknown commit, "
                         "has nothing to compare with")
    done = subprocess.run(["git", "merge-base", "--is-ancestor", before, head], cwd=root,
                          capture_output=True, check=False)
    if done.returncode != 0:
        raise UsageError("the commit before the push is not behind it (a rewritten history)")
    return before


def pull_request_base(root, pr_head, pr_base):
    """HEAD^1, once HEAD is shown to be GitHub's merge of `pr_head` into a base at or after
    `pr_base`. Raises UsageError otherwise, so a pull request cannot choose its own base."""
    for name, rev in (("pull request head", pr_head), ("pull request base", pr_base)):
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", rev or ""):
            raise UsageError("no %s commit given" % name)
    parents = _git(root, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
    if len(parents) != 2 or parents[1] != pr_head:
        raise UsageError("HEAD is not GitHub's merge of the pull request's head")
    done = subprocess.run(["git", "merge-base", "--is-ancestor", pr_base, parents[0]], cwd=root,
                          capture_output=True, check=False)
    if done.returncode != 0:
        raise UsageError("the merge's first parent is not at or after the pull request's base")
    return parents[0]


def _resolve(list_path, name, known):
    """Every repository path a list's line may name: from the list's folder and from the root.
    Each that exists is returned, so both are sealed when both exist. Empty when none does, or
    when the name would leave the repository."""
    found = []
    for candidate in (posixpath.join(posixpath.dirname(list_path), name), name):
        normal = posixpath.normpath(candidate)
        if normal.startswith("../") or normal == ".." or posixpath.isabs(normal):
            continue
        if normal in known and normal not in found:
            found.append(normal)
    return found


REGULAR = ("100644", "100755")


def _as_it_was(head, path, mode, oid):
    """Why the change's `path` is not what the base held, or None. Both are git objects, so
    a link anywhere in the path, or a checkout filter, cannot make a changed file look the same."""
    now = head.get(path)
    if now is None:
        return "is missing (deleted, moved, or under a folder that is now a link)"
    if now[0] == LINK and mode != LINK:
        return "is now a link"
    if now != (mode, oid):
        return "changed" if now[1] != oid else "changed its mode (%s to %s)" % (mode, now[0])
    return None


def _exceptions(root, tree, base_lists, path):
    if path not in tree:
        return set(), []
    text = _decode(_blob(root, tree[path][1]))
    names, stale = set(), []
    for line in text.split("\n"):
        path = line.split("#", 1)[0].strip()
        if not path:
            continue
        names.add(path)
        if path not in base_lists:
            stale.append("%s: the exceptions list names it, but there is no such list on the base"
                         % path)
    return names, stale


def _archive_refusal(root, base, head, tree, now, path, data):
    """Return None only for the approved, lossless transition. Otherwise explain the failure."""
    caller = os.environ.get("GITHUB_REPOSITORY_ID", "")
    # A missing or malformed Actions identity must never qualify, even in a test fixture.
    if not re.fullmatch(r"[1-9][0-9]*", caller):
        return "no matching archive approval"
    identity = caller.encode() + b"\0" + os.fsencode(path) + b"\0" + data
    if hashlib.sha256(identity).hexdigest() != ARCHIVE_APPROVAL:
        return "no matching archive approval"
    mode = tree[path][0]
    if path not in now:
        return "missing list"
    # A link has a blob too. Equal bytes alone do not establish a regular file.
    if mode not in REGULAR or now[path][0] != mode:
        return "list mode changed or not a regular file"
    folder = posixpath.join(posixpath.dirname(path), "snapshot")
    if _git(root, "ls-tree", "-z", base, "--", folder):
        return "snapshot already exists on the base"

    copies = set()
    expected = bytearray()
    for number, line in enumerate(data.splitlines(keepends=True), 1):
        match = re.fullmatch(rb"([0-9a-f]{64})  ([a-zA-Z0-9_./-]+)\n", line)
        if not match:
            return "noncanonical original at line %d" % number
        checksum, name = match[1], match[2].decode("ascii")
        copy = folder + "/" + name
        # Reject aliases before normalisation can turn them into eligible paths.
        if any(part in ("", ".", "..") for part in name.split("/")) or copy in copies:
            return "invalid or duplicate original path at line %d" % number
        if _resolve(path, name, tree) != [name]:
            return "missing or ambiguous original at line %d" % number
        if _resolve(path, copy, now) != [copy]:
            return "missing or ambiguous copy at line %d" % number
        original = tree[name]
        # Report the original's type here as well as in the ordinary seal check.
        if original[0] not in REGULAR:
            return "original is not a regular file at line %d" % number
        if now[copy][0] != original[0]:
            return "copy mode differs at line %d" % number
        if now[copy][1] != original[1]:
            return "copy contents differ at line %d" % number
        if hashlib.sha256(_blob(root, original[1])).hexdigest().encode() != checksum:
            return "original checksum mismatch at line %d" % number
        copies.add(copy)
        expected.extend(checksum + b"  " + os.fsencode(copy) + b"\n")

    # Include gitlinks in the inventory. An empty list cannot authorise an archive.
    paths = _git(root, "ls-tree", "-rz", "--name-only", head, "--", folder)
    if not copies or set(paths.split("\0")[:-1]) != copies:
        return "snapshot inventory differs from the original list"
    if _blob(root, now[path][1]) != expected:
        return "expected the exact list rewrite"
    return None


def _revision(root, name, rev):
    """Resolve a moving ref once, so the inventory and blob checks see the same commit."""
    if rev == EMPTY_TREE and name == "base":
        return rev
    if not rev or not re.fullmatch(r"[0-9a-zA-Z_./^~-]+", rev):
        raise UsageError("no %s commit given" % name)
    if re.fullmatch(r"0+", rev):
        raise UsageError("the %s is all zeros: a branch's first push has nothing to compare "
                         "with" % name)
    return _git(root, "rev-parse", "--verify", "--end-of-options", rev + "^{commit}").strip()


def check(root, base, head="HEAD", exceptions_path=EXCEPTIONS):
    """(problems, summary): the commit `head` against `base`. Raises UsageError when either
    cannot be read. A base with no checksum lists has nothing sealed, and passes."""
    base = _revision(root, "base", base)
    head = _revision(root, "head", head)
    tree = _tree(root, base)
    now = _tree(root, head)
    base_lists = sorted(path for path in tree if is_list(path))
    excepted, problems = _exceptions(root, tree, set(base_lists), exceptions_path)
    sealed_files, passed_over, archived = set(), [], []
    for list_path in base_lists:
        mode, oid = tree[list_path]
        data = _blob(root, oid)
        why = _as_it_was(now, list_path, mode, oid)
        if why:
            refusal = _archive_refusal(root, base, head, tree, now, list_path, data)
            if refusal is None:
                archived.append(list_path)
            else:
                problems.append("%s: a sealed checksum list %s (%s)" % (list_path, why, refusal))
        entries, bad = _entries(data)
        # Never excused: a line that cannot be read may name a file that would go unsealed, and
        # a link seals only itself, not what it points to.
        hard = ["line %d is not a checksum line" % number for number in bad]
        unverifiable = []
        for _, want, names in entries:
            name = names[0]
            paths = [path for spelling in names for path in _resolve(list_path, spelling, tree)]
            if not paths:
                if any(_unsafe(spelling) for spelling in names):
                    hard.append("names %r, which cannot be read safely" % name)
                else:
                    unverifiable.append("names %s, which is not in the repository" % name)
                continue
            matched = False
            for path in paths:
                file_mode, file_oid = tree[path]
                sealed_files.add(path)
                why = _as_it_was(now, path, file_mode, file_oid)
                if why:
                    problems.append("%s: a sealed file (in %s) %s" % (path, list_path, why))
                if file_mode not in REGULAR:
                    hard.append("names %s, which is a link or not a plain file" % path)
                elif hashlib.sha256(_blob(root, file_oid)).hexdigest() == want:
                    matched = True
            if not matched:
                unverifiable.append("%s does not match its checksum" % name)
        problems += ["%s: cannot be checked: %s" % (list_path, reason) for reason in hard]
        if unverifiable:
            if list_path in excepted:
                passed_over.append(list_path)
            else:
                problems += ["%s: cannot be checked: %s" % (list_path, reason)
                             for reason in unverifiable]
    known = set(base_lists)
    new_lists = sorted(path for path in now if is_list(path) and path not in known)
    for list_path in new_lists:
        mode, oid = now[list_path]
        if mode not in REGULAR:
            problems.append("%s: a new checksum list that is not a plain file" % list_path)
            continue
        entries, bad = _entries(_blob(root, oid))
        reasons = ["line %d is not a checksum line" % number for number in bad]
        for _, want, names in entries:
            name = names[0]
            paths = [path for spelling in names for path in _resolve(list_path, spelling, now)
                     if now[path][0] in REGULAR]
            if not paths:
                reasons.append("%s is not a file in the repository" % name)
            elif not any(hashlib.sha256(_blob(root, now[path][1])).hexdigest() == want
                         for path in paths):
                reasons.append("%s (%s) does not match its checksum" % (name, ", ".join(paths)))
        problems += ["%s: a new checksum list must verify: %s" % (list_path, reason)
                     for reason in reasons]
    summary = ("%d list%s sealed on the base, %d sealed file%s, %d new list%s; passed over "
               "on the owner's exceptions list: %s" % (
                   len(base_lists), "" if len(base_lists) == 1 else "s",
                   len(sealed_files), "" if len(sealed_files) == 1 else "s",
                   len(new_lists), "" if len(new_lists) == 1 else "s",
                   ", ".join(passed_over) or "none"))
    if archived and not problems:
        summary += ". " + ", ".join("archived " + p for p in archived)
    return problems, summary


def problems(root, base, head="HEAD", exceptions_path=EXCEPTIONS):
    return check(root, base, head, exceptions_path)[0]


def _branch(ref):
    for prefix in ("refs/remotes/origin/", "refs/heads/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def choose_base(root, args):
    """The base this run may trust:
    - a pull request: GitHub's merge parent, once proved (`pull_request_base`);
    - a push to the default branch: the commit before, once it is behind the push; the
      default branch's first push: the empty tree, so every list must verify;
    - a push to any other branch: where it meets the default branch, so a branch cannot
      build its own baseline one push at a time;
    - no base from the event (manual, scheduled, merge queue): where HEAD meets the
      default branch;
    - by hand, `--base` with no `--ref`: that commit, once it is behind HEAD."""
    if args.pr_head or args.pr_base:
        return pull_request_base(root, args.pr_head, args.pr_base)
    if not args.base:
        return default_base(root, args.default_ref, args.head)
    if args.ref and _branch(args.ref) != _branch(args.default_ref):
        return default_base(root, args.default_ref, args.head)
    if re.fullmatch(r"0+", args.base):
        base = default_base(root, args.default_ref, args.head)
        head = _git(root, "rev-parse", "--verify", args.head + "^{commit}").strip()
        return EMPTY_TREE if base == head else base
    return push_base(root, args.base, args.head)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="", help="the commit to compare with (a push)")
    parser.add_argument("--head", default="HEAD", help="the commit to check (default HEAD)")
    parser.add_argument("--pr-head", default="", help="a pull request's head commit")
    parser.add_argument("--pr-base", default="", help="a pull request's base commit")
    parser.add_argument("--default-ref", default="",
                        help="the default branch, as a full ref (refs/remotes/origin/main)")
    parser.add_argument("--ref", default="",
                        help="the ref a push went to (refs/heads/...); none: --base as given")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 2 if stop.code else 0
    sys.stdout.reconfigure(errors="backslashreplace")
    try:
        root = os.getcwd()
        base = choose_base(root, args)
        found, summary = check(root, base, args.head)
    except UsageError as problem:
        print("::error::sealed: %s" % problem)
        return 2
    for problem in found:
        print("::error::" + " ".join(problem.split()))
    print(summary)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
