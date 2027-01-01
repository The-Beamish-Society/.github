"""A reviewed source snapshot preserves every original object and its checksum."""

import os
import tempfile
import unittest
from unittest.mock import patch

from ci import sealed
from tests.test_sealed import Repo, digest

LIST = "docs/trial/sources.sha256"
PREFIX = "docs/trial/snapshot/"
FILES = {"src/reader.py": b"first\n", "tools/run": b"second\n"}


def manifest(files, prefix=""):
    return "".join(f"{digest(data)}  {prefix}{name}\n" for name, data in files.items())


def approval(data, name=LIST):
    return digest(b"12345\0" + name.encode() + b"\0" + data.encode())


class TestReleaseApproval(unittest.TestCase):
    def test_reviewed_fingerprint(self):
        self.assertEqual(sealed.ARCHIVE_APPROVAL,
                         "197f539f244222c3a4922f8fd13f130d9eeb7d6c14ced2265a7c739fd00d0337")


class TestArchive(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, GITHUB_REPOSITORY_ID="12345"))
        self.original = manifest(FILES)
        self.moved = manifest(FILES, PREFIX)
        self.allow(self.original)
        self.write_files("")
        self.repo.write(LIST, self.original)
        self.repo.write("other/record", "fixed\n")
        self.repo.listing("other/SHA256SUMS", ["record"])
        self.base = self.repo.commit()

    def allow(self, data, name=LIST):
        self.enterContext(patch.object(sealed, "ARCHIVE_APPROVAL", approval(data, name)))

    def write_files(self, prefix):
        for name, data in FILES.items():
            self.repo.write(prefix + name, data)
        (self.repo.root / prefix / "tools/run").chmod(0o755)

    def move(self):
        self.write_files(PREFIX)
        self.repo.write(LIST, self.moved)
        return self.repo.commit()

    def rejected(self, head, base=None, *, reason=None):
        problems, summary = sealed.check(self.repo.root, base or self.base, head)
        self.assertTrue(problems, "Unexpected change passed the seal")
        self.assertNotIn("archived " + LIST, summary)
        if reason:
            self.assertIn(reason, "\n".join(problems))

    def link(self, path, target):
        # Store a Git symlink without requiring permission to create host links.
        self.repo.write(path, target)
        oid = self.repo.git("hash-object", "-w", path).strip()
        self.repo.git("update-index", "--add", "--cacheinfo", "120000", oid, path)
        self.repo.git("commit", "-q", "-m", "link")
        self.assertTrue(self.repo.git("ls-tree", "HEAD", "--", path).startswith("120000 "))
        return "HEAD"

    def test_moving_refs_do_not_change_the_inventory(self):
        moved = self.move()
        self.repo.write(PREFIX + "extra", "unlisted")
        extra = self.repo.commit()
        self.repo.git("branch", "before", self.base)
        self.repo.git("branch", "after", moved)
        read_tree = sealed._tree

        def advance(root, rev):
            files = read_tree(root, rev)
            if LIST in files and PREFIX + "tools/run" in files:
                self.repo.git("branch", "-f", "before", moved)
                self.repo.git("branch", "-f", "after", extra)
            return files

        with patch.object(sealed, "_tree", side_effect=advance):
            self.assertEqual([], sealed.problems(self.repo.root, "before", "after"))
        self.assertEqual(self.repo.git("rev-parse", "before").strip(), moved)
        self.assertEqual(self.repo.git("rev-parse", "after").strip(), extra)

    def test_snapshot_handover(self):
        moved = self.move()
        problems, summary = sealed.check(self.repo.root, self.base, moved)
        self.assertEqual(problems, [])
        self.assertIn("archived " + LIST, summary)
        self.assertEqual([], sealed.problems(self.repo.root, sealed.EMPTY_TREE, moved))
        self.repo.write("src/reader.py", "the next version")
        later = self.repo.commit()
        self.assertEqual([], sealed.problems(self.repo.root, moved, later))
        self.rejected(later)  # The migration cannot itself change a live source.
        self.repo.write(PREFIX + "src/reader.py", "changed")
        self.rejected(self.repo.commit(), moved)
        self.repo.write(PREFIX + "src/reader.py", FILES["src/reader.py"])
        self.repo.write(LIST, self.original)
        self.rejected(self.repo.commit(), moved)

    def test_caller_cannot_choose_the_approval(self):
        moved = self.move()
        for repo_id in ("", "12346", "012345", "12345 "):
            with self.subTest(repo_id=repo_id), patch.dict(
                    os.environ, GITHUB_REPOSITORY_ID=repo_id):
                self.rejected(moved, reason="no matching archive approval")
        with patch.dict(os.environ):
            os.environ.pop("GITHUB_REPOSITORY_ID")
            self.rejected(moved, reason="no matching archive approval")
        self.allow(self.original, "elsewhere/sources.sha256")
        self.rejected(moved)
        self.allow(self.original + "\n")
        self.rejected(moved)
        self.repo.write(sealed.EXCEPTIONS, LIST + "\n")
        self.rejected(self.repo.commit())

    def test_only_the_exact_manifest_rewrite_is_permitted(self):
        self.move()
        first, second = self.moved.splitlines(keepends=True)
        for bad in (first, first + first, second + first, self.moved + "\n",
                    self.moved.replace(PREFIX, "snapshot/"), self.moved.replace("  ", " *"),
                    self.moved.replace(first[:64], "0" * 64)):
            with self.subTest(bad=bad):
                self.repo.write(LIST, bad)
                self.rejected(self.repo.commit(), reason="exact list rewrite")
        self.repo.write(LIST, self.moved)
        (self.repo.root / LIST).chmod(0o755)
        self.rejected(self.repo.commit(), reason="list mode")

    def test_missing_different_executable_and_linked_copies_fail(self):
        self.move()
        target = self.repo.root / PREFIX / "tools/run"
        target.unlink()
        self.rejected(self.repo.commit(), reason="missing or ambiguous copy")
        target.write_bytes(FILES["tools/run"])
        target.chmod(0o644)
        self.rejected(self.repo.commit(), reason="copy mode")
        target.chmod(0o755)
        target.write_bytes(b"other\n")
        self.rejected(self.repo.commit(), reason="copy contents")
        self.rejected(self.link(PREFIX + "tools/run", "tools/run"), reason="copy mode")

    def test_no_other_seal_is_relaxed(self):
        self.move()
        self.repo.write("other/record", "changed")
        self.rejected(self.repo.commit())
        self.repo.write("other/record", "fixed\n")
        self.repo.write("other/SHA256SUMS", "")
        self.rejected(self.repo.commit())

    def test_archive_must_be_new_and_complete(self):
        self.repo.write(PREFIX + "src/reader.py", FILES["src/reader.py"])
        already = self.repo.commit()
        self.rejected(self.move(), already, reason="snapshot already exists")
        self.repo.write(PREFIX + "extra", "outside the list")
        self.rejected(self.repo.commit(), reason="snapshot inventory")

    def test_unlisted_submodule_in_the_snapshot_fails(self):
        self.move()
        self.repo.git("update-index", "--add", "--cacheinfo", "160000", self.base,
                      PREFIX + "submodule")
        self.repo.git("commit", "-q", "-m", "extra gitlink")
        self.rejected("HEAD", reason="snapshot inventory")

    def test_canonical_rewrite_cannot_repair_an_ineligible_original(self):
        first = self.original[:64]
        for before in (self.original.replace("  ", " *"), self.original.rstrip("\n"),
                       self.original.replace(first, first.upper()),
                       self.original.replace("reader.py", "my reader.py")):
            with self.subTest(before=before):
                self.repo.write(LIST, before)
                base = self.repo.commit()
                self.allow(before)
                # A canonical target isolates eligibility from the exact-rewrite rule.
                self.rejected(self.move(), base, reason="noncanonical original")
                self.repo.git("checkout", "-q", "--detach", self.base)

    def test_even_an_approved_list_must_be_canonical(self):
        for before in (self.original + "\n", self.original.replace("  ", " *"),
                       self.original * 2, self.original.replace("src/", "src/../src/"),
                       self.original.replace("src/", "src//")):
            with self.subTest(before=before):
                self.repo.write(LIST, before)
                base = self.repo.commit()
                self.allow(before)
                moved = before.replace("  ", "  " + PREFIX).replace(" *", " *" + PREFIX)
                self.assertNotEqual(moved, before)
                self.repo.write(LIST, moved)
                self.write_files(PREFIX)
                self.rejected(self.repo.commit(), base)
                self.repo.git("checkout", "-q", "--detach", self.base)

    def test_cannot_remove_or_link_the_manifest(self):
        self.move()
        target = self.repo.root / LIST
        target.unlink()
        self.rejected(self.repo.commit(), reason="missing list")
        self.repo.write("other-list", self.moved)
        self.rejected(self.link(LIST, "other-list"), reason="list mode")

    def test_no_ambiguous_resolutions(self):
        self.repo.write("docs/trial/src/reader.py", FILES["src/reader.py"])
        shadowed = self.repo.commit()
        self.rejected(self.move(), shadowed, reason="missing or ambiguous original")
        (self.repo.root / "docs/trial/src/reader.py").unlink()
        self.repo.write("docs/trial/" + PREFIX + "tools/run", FILES["tools/run"])
        self.rejected(self.repo.commit(), reason="missing or ambiguous copy")

    def test_exception_cannot_substitute_for_a_good_hash(self):
        self.repo.write("src/reader.py", "different")
        self.repo.write(sealed.EXCEPTIONS, LIST + "\n")
        bad_base = self.repo.commit()
        self.move()
        self.repo.write(PREFIX + "src/reader.py", "different")
        self.rejected(self.repo.commit(), bad_base, reason="original checksum")
