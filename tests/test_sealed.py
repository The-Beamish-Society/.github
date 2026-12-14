"""`sealed`: frozen evidence is exactly as it was, read against the base commit."""

import hashlib
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

from ci import sealed

ROOT = pathlib.Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Repo:
    """A throwaway git repository: write files, commit, and ask the checker."""

    def __init__(self, folder):
        self.root = pathlib.Path(folder)
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
             *args], cwd=self.root, check=True, capture_output=True, text=True).stdout

    def write(self, path, data):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))

    def listing(self, path, names, star=False):
        """A sha256sum list at `path` naming `names`, relative to the list's folder."""
        folder = pathlib.PurePosixPath(path).parent
        lines = []
        for name in names:
            data = (self.root / folder / name).read_bytes()
            lines.append("%s %s%s\n" % (digest(data), "*" if star else " ", name))
        self.write(path, "".join(lines))

    def commit(self, message="c"):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def check(self, base, exceptions=None):
        """Commit what is on disk, as a pull request would, then check that commit."""
        head = self.commit("the change")
        return sealed.problems(self.root, base, head=head,
                               exceptions_path=exceptions or sealed.EXCEPTIONS)


class TestSealed(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = Repo(self.folder.name)
        self.repo.write("round1/data.csv", "a,b\n1,2\n")
        self.repo.write("round1/notes.md", "frozen\n")
        self.repo.listing("round1/PACKET.sha256", ["data.csv", "notes.md"])
        self.repo.write("README.md", "free to edit\n")
        self.base = self.repo.commit("evidence")

    def tearDown(self):
        self.folder.cleanup()

    def assertClean(self):
        self.assertEqual([], self.repo.check(self.base))

    def assertFails(self, *fragments):
        found = self.repo.check(self.base)
        self.assertTrue(found, "expected a problem")
        text = "\n".join(found)
        for fragment in fragments:
            self.assertIn(fragment, text)

    def test_an_untouched_tree_passes(self):
        self.assertClean()

    def test_an_unsealed_file_may_change(self):
        self.repo.write("README.md", "edited\n")
        self.assertClean()

    def test_a_sealed_file_changed_fails(self):
        self.repo.write("round1/data.csv", "a,b\n1,3\n")
        self.assertFails("round1/data.csv", "changed")

    def test_a_sealed_file_and_its_list_changed_together_fails(self):
        self.repo.write("round1/data.csv", "a,b\n9,9\n")
        self.repo.listing("round1/PACKET.sha256", ["data.csv", "notes.md"])
        self.assertFails("round1/data.csv", "round1/PACKET.sha256")

    def test_a_sealed_file_deleted_fails(self):
        (self.repo.root / "round1/notes.md").unlink()
        self.assertFails("round1/notes.md", "missing")

    def test_a_sealed_file_moved_fails(self):
        (self.repo.root / "round1/notes.md").rename(self.repo.root / "round1/notes-v2.md")
        self.assertFails("round1/notes.md", "missing")

    def test_a_sealed_file_replaced_by_a_link_fails(self):
        target = self.repo.root / "round1/notes.md"
        copy = self.repo.root / "elsewhere.md"
        copy.write_bytes(target.read_bytes())
        target.unlink()
        os.symlink(copy, target)
        self.assertFails("round1/notes.md", "link")

    def test_a_sealed_folder_replaced_by_a_link_fails(self):
        folder = self.repo.root / "round1"
        copy = self.repo.root / "copy-of-round1"
        folder.rename(copy)
        os.symlink("copy-of-round1", folder)
        self.assertFails("round1/data.csv", "missing")

    def test_only_the_committed_change_counts_not_the_disk(self):
        head = self.repo.commit("unchanged")
        self.repo.write("round1/data.csv", "edited on disk only\n")
        self.assertEqual([], sealed.problems(self.repo.root, self.base, head=head))

    def test_a_list_changed_fails(self):
        path = self.repo.root / "round1/PACKET.sha256"
        path.write_text(path.read_text(encoding="utf-8") + "# note\n", encoding="utf-8")
        self.assertFails("round1/PACKET.sha256", "changed")

    def test_a_list_deleted_fails(self):
        (self.repo.root / "round1/PACKET.sha256").unlink()
        self.assertFails("round1/PACKET.sha256", "missing")

    def test_a_list_named_SHA256SUMS_is_sealed_too(self):
        self.repo.write("round2/out.txt", "result\n")
        self.repo.listing("round2/SHA256SUMS", ["out.txt"])
        self.base = self.repo.commit("round 2")
        self.repo.write("round2/out.txt", "other\n")
        self.assertFails("round2/out.txt")

    def test_a_star_line_is_read(self):
        self.repo.write("round2/bin.dat", b"\x00\x01")
        self.repo.listing("round2/BIN.sha256", ["bin.dat"], star=True)
        self.base = self.repo.commit("binary")
        self.assertClean()
        self.repo.write("round2/bin.dat", b"\x00\x02")
        self.assertFails("round2/bin.dat")

    def test_a_new_file_and_a_new_list_are_allowed(self):
        self.repo.write("round3/new.csv", "x\n")
        self.repo.listing("round3/NEW.sha256", ["new.csv"])
        self.assertClean()

    def test_a_new_list_that_does_not_verify_fails(self):
        self.repo.write("round3/new.csv", "x\n")
        self.repo.listing("round3/NEW.sha256", ["new.csv"])
        self.repo.write("round3/new.csv", "y\n")
        self.assertFails("round3/NEW.sha256", "round3/new.csv")

    def test_a_list_that_cannot_be_checked_fails_by_name(self):
        self.repo.write("round2/PART.sha256", "%s  input-not-here.bin\n" % digest(b"gone"))
        self.base = self.repo.commit("a list naming a file kept elsewhere")
        self.assertFails("round2/PART.sha256", "input-not-here.bin")

    def test_a_list_whose_hash_never_matched_fails_by_name(self):
        self.repo.write("round2/x.txt", "x\n")
        self.repo.write("round2/BAD.sha256", "%s  x.txt\n" % digest(b"not x"))
        self.base = self.repo.commit("an old mismatch")
        self.assertFails("round2/BAD.sha256", "x.txt")

    def test_a_list_on_the_exceptions_list_is_passed_over_with_its_reason(self):
        self.repo.write("round2/PART.sha256", "%s  input-not-here.bin\n" % digest(b"gone"))
        self.repo.write(".github/sealed-exceptions.txt",
                        "# owner-approved\n"
                        "round2/PART.sha256  # inputs kept outside the repository\n")
        self.base = self.repo.commit("excepted")
        self.assertClean()

    def test_an_exception_never_lets_a_sealed_file_change(self):
        self.repo.write("round2/kept.txt", "k\n")
        self.repo.write("round2/PART.sha256", "%s  kept.txt\n%s  gone.bin\n"
                        % (digest(b"k\n"), digest(b"gone")))
        self.repo.write(".github/sealed-exceptions.txt", "round2/PART.sha256\n")
        self.base = self.repo.commit("excepted")
        self.repo.write("round2/kept.txt", "changed\n")
        self.assertFails("round2/kept.txt")

    def test_the_exceptions_list_is_read_from_the_base_not_the_change(self):
        self.repo.write("round1/data.csv", "tampered\n")
        self.repo.write(".github/sealed-exceptions.txt", "round1/PACKET.sha256\n")
        self.assertFails("round1/data.csv")
        self.repo.write("round2/PART.sha256", "%s  gone.bin\n" % digest(b"gone"))
        self.repo.write("round1/data.csv", "a,b\n1,2\n")
        self.base = self.repo.commit("a new list, excepted in the same change")
        # The list arrived in the same commit as the exception, so it is new and must verify.
        found = self.repo.check(self.repo.git("rev-parse", "HEAD~1").strip())
        self.assertTrue([line for line in found if "round2/PART.sha256" in line], found)

    def test_an_exception_that_names_no_list_fails(self):
        self.repo.write(".github/sealed-exceptions.txt", "round9/NOPE.sha256\n")
        self.base = self.repo.commit("a stale exception")
        self.assertFails("round9/NOPE.sha256", "no such list")

    def test_a_path_outside_the_repository_cannot_be_checked(self):
        self.repo.write("round2/ESC.sha256", "%s  ../../etc/hosts\n" % digest(b"x"))
        self.base = self.repo.commit("escape")
        self.assertFails("round2/ESC.sha256", "../../etc/hosts")

    def test_an_unreadable_line_is_named(self):
        self.repo.write("round2/ODD.sha256", "this is not a checksum line\n")
        self.base = self.repo.commit("odd")
        self.assertFails("round2/ODD.sha256", "line 1")

    def test_a_list_naming_a_link_cannot_be_checked(self):
        self.repo.write("round2/y.txt", "data")
        os.symlink("y.txt", self.repo.root / "round2/x.txt")
        self.repo.write("round2/SHA256SUMS", "%s  x.txt\n" % digest(b"data"))
        self.base = self.repo.commit("a list naming a link")
        self.assertFails("round2/SHA256SUMS", "x.txt", "link")

    def except_list(self, list_path, text):
        self.repo.write(list_path, text)
        self.repo.write(".github/sealed-exceptions.txt", list_path + "\n")
        self.base = self.repo.commit("excepted list")

    def test_an_unreadable_line_is_never_excused(self):
        self.repo.write("round2/other.txt", "o\n")
        self.except_list("round2/SHA256SUMS", " %s  other.txt\n" % digest(b"o\n"))
        self.assertFails("round2/SHA256SUMS", "line 1")

    def test_a_bom_does_not_hide_the_first_line(self):
        self.repo.write("round2/a.txt", "a\n")
        self.except_list("round2/SHA256SUMS",
                         "\ufeff%s  a.txt\n%s  gone.bin\n" % (digest(b"a\n"), digest(b"g")))
        self.repo.write("round2/a.txt", "tampered\n")
        self.assertFails("round2/a.txt")

    def test_a_gnu_escaped_name_is_read_and_sealed(self):
        self.repo.write("round2/a\\b.txt", "a\n")
        self.except_list("round2/SHA256SUMS",
                         "\\%s  a\\\\b.txt\n%s  gone.bin\n" % (digest(b"a\n"), digest(b"g")))
        self.repo.write("round2/a\\b.txt", "tampered\n")
        self.assertFails("round2/a\\b.txt")

    def test_a_bsd_style_line_is_read_and_sealed(self):
        self.repo.write("round2/a.txt", "a\n")
        self.except_list("round2/SHA256SUMS",
                         "SHA256 (a.txt) = %s\n%s  gone.bin\n" % (digest(b"a\n"), digest(b"g")))
        self.repo.write("round2/a.txt", "tampered\n")
        self.assertFails("round2/a.txt")

    def test_a_name_found_in_the_folder_and_at_the_root_seals_both(self):
        self.repo.write("x.txt", "root\n")
        self.repo.write("a/x.txt", "folder\n")
        self.except_list("a/SHA256SUMS", "%s  x.txt\n" % digest(b"root\n"))
        self.repo.write("x.txt", "tampered\n")
        self.assertFails("x.txt")

    def test_an_odd_line_break_inside_a_name_does_not_split_the_line(self):
        name = "a\u2028b.txt"
        self.repo.write("round2/" + name, "a\n")
        self.except_list("round2/SHA256SUMS", "%s  %s\n%s  gone.bin\n"
                         % (digest(b"a\n"), name, digest(b"g")))
        self.repo.write("round2/" + name, "tampered\n")
        self.assertFails("round2/" + name)

    def test_a_file_name_that_is_not_utf8_is_named_not_a_crash(self):
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.repo.root,
                              input=b"z", capture_output=True, check=True).stdout.decode().strip()
        subprocess.run([b"git", b"update-index", b"--add", b"--cacheinfo",
                        b"100644," + blob.encode() + b",round1/n\xe9.bin"],
                       cwd=self.repo.root, check=True)
        self.repo.git("commit", "-q", "-m", "odd name")
        head = self.repo.git("rev-parse", "HEAD").strip()
        self.assertEqual([], sealed.problems(self.repo.root, self.base, head=head))

    def test_a_base_of_all_zeros_says_there_is_nothing_to_compare_with(self):
        with self.assertRaisesRegex(sealed.UsageError, "nothing to compare"):
            self.repo.check("0" * 40)

    def test_an_unknown_escape_is_never_excused(self):
        self.except_list("round2/SHA256SUMS", "\\%s  a\\rb\n" % digest(b"v"))
        self.assertFails("round2/SHA256SUMS", "line 1")

    def test_a_missing_name_with_a_control_character_is_never_excused(self):
        self.except_list("round2/SHA256SUMS", "%s  x\x01y\n" % digest(b"v"))
        self.assertFails("round2/SHA256SUMS", "cannot be read safely")

    def test_a_name_ending_in_a_carriage_return_is_found(self):
        self.repo.write("round2/x\r", "v")
        self.except_list("round2/SHA256SUMS", "%s  x\r\n" % digest(b"v"))
        self.repo.write("round2/x\r", "t")
        found = self.repo.check(self.base)
        self.assertTrue([line for line in found if "round2/x" in line], found)


class TestAlwaysOn(unittest.TestCase):
    """Sealing is a property of the base: every checksum list on it is sealed, whatever any
    workflow file says, so there is no word for a pull request to drop."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = Repo(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def test_a_repository_without_lists_passes(self):
        self.repo.write("README.md", "r\n")
        base = self.repo.commit("no lists")
        self.repo.write("README.md", "edited\n")
        found, summary = sealed.check(self.repo.root, base, head=self.repo.commit("edit"))
        self.assertEqual([], found)
        self.assertIn("0 lists", summary)

    def test_no_workflow_text_can_turn_it_off(self):
        self.repo.write("a/x.txt", "x\n")
        self.repo.listing("a/X.sha256", ["x.txt"])
        self.repo.write(".github/workflows/ci.yml", "      checks: '[\"lint\", \"test\"]'\n")
        base = self.repo.commit("lists, and a ci.yml that never names sealed")
        self.repo.write("a/x.txt", "tampered\n")
        found, _ = sealed.check(self.repo.root, base, head=self.repo.commit("tamper"))
        self.assertTrue(found)

    def test_without_a_usable_base_check_refuses_rather_than_guess(self):
        self.repo.commit("empty")
        for base in ("", "0" * 40):
            with self.subTest(base=base), self.assertRaises(sealed.UsageError):
                sealed.check(self.repo.root, base)


class TestThePullRequestBase(unittest.TestCase):
    """On a pull request the base is HEAD^1 only when HEAD is GitHub's merge of the pull
    request's head into the base."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = Repo(self.folder.name)
        self.repo.write("a/x.txt", "x\n")
        self.repo.listing("a/X.sha256", ["x.txt"])
        self.base = self.repo.commit("main")
        self.repo.git("checkout", "-q", "-b", "feature")
        self.repo.write("b.txt", "b\n")
        self.head = self.repo.commit("feature")
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--no-ff", "-m", "merge", "feature")

    def tearDown(self):
        self.folder.cleanup()

    def test_the_real_merge_is_accepted(self):
        self.assertEqual(self.base, sealed.pull_request_base(self.repo.root, self.head, self.base))

    def test_a_head_that_is_not_the_merge_is_refused(self):
        with self.assertRaises(sealed.UsageError):
            sealed.pull_request_base(self.repo.root, self.base, self.base)
        self.repo.git("checkout", "-q", "feature")
        with self.assertRaises(sealed.UsageError):
            sealed.pull_request_base(self.repo.root, self.head, self.base)

    def test_a_base_that_is_not_behind_the_first_parent_is_refused(self):
        with self.assertRaises(sealed.UsageError):
            sealed.pull_request_base(self.repo.root, self.head, self.head)


class TestThePushBase(unittest.TestCase):
    def test_a_base_that_is_not_behind_the_push_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Repo(folder)
            repo.write("a/x.txt", "x\n")
            repo.listing("a/X.sha256", ["x.txt"])
            first = repo.commit("one")
            repo.git("checkout", "-q", "--orphan", "other")
            repo.write("b.txt", "b\n")
            other = repo.commit("unrelated")
            repo.git("checkout", "-q", "main")
            with self.assertRaisesRegex(sealed.UsageError, "not behind"):
                sealed.push_base(repo.root, other)
            self.assertEqual(first, sealed.push_base(repo.root, first))


class TestTheCommand(unittest.TestCase):
    def run_it(self, root, *args):
        return subprocess.run([sys.executable, "-I", str(ROOT / "ci" / "sealed.py"), *args],
                              cwd=root, capture_output=True, text=True, check=False)

    def test_a_first_push_cannot_excuse_its_own_lists(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Repo(folder)
            repo.write("a/PART.sha256", "%s  kept-elsewhere.bin\n" % digest(b"gone"))
            repo.write(".github/sealed-exceptions.txt", "a/PART.sha256\n")
            repo.commit("first push, excusing itself")
            done = self.run_it(folder, "--base", "0" * 40, "--default-ref", "refs/heads/main",
                               "--ref", "refs/heads/main")
            self.assertEqual(1, done.returncode, done.stdout)
            self.assertIn("a/PART.sha256", done.stdout)

    def test_a_new_branch_is_compared_with_where_it_meets_the_default_branch(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Repo(folder)
            repo.write("a/x.txt", "x\n")
            repo.listing("a/X.sha256", ["x.txt"])
            repo.commit("main")
            repo.git("checkout", "-q", "-b", "new")
            repo.write("a/x.txt", "rewritten\n")
            repo.listing("a/X.sha256", ["x.txt"])
            laundered = repo.commit("file and list changed together on a new branch")
            done = self.run_it(folder, "--base", "0" * 40, "--default-ref", "refs/heads/main",
                               "--ref", "refs/heads/new")
            self.assertEqual(1, done.returncode, done.stdout)
            self.assertIn("a/x.txt", done.stdout)
            self.assertEqual(2, self.run_it(folder, "--base", "0" * 40).returncode)
            self.assertEqual(2, self.run_it(folder, "--default-ref", "main").returncode)
            # A later push to that branch: the commit before it already holds the change, but a
            # branch other than the default one is compared with where it meets the default.
            repo.write("c.txt", "c\n")
            repo.commit("an innocent next push")
            done = self.run_it(folder, "--base", laundered, "--default-ref", "refs/heads/main",
                               "--ref", "refs/heads/new")
            self.assertEqual(1, done.returncode, done.stdout)
            # Pushed to the default branch itself, the commit before is the base.
            done = self.run_it(folder, "--base", laundered, "--default-ref", "refs/heads/main",
                               "--ref", "refs/heads/main")
            self.assertEqual(0, done.returncode, done.stdout)

    def test_exit_codes_and_messages(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Repo(folder)
            repo.write("a/x.txt", "x\n")
            repo.listing("a/X.sha256", ["x.txt"])
            base = repo.commit()
            done = self.run_it(folder, "--base", base)
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertIn("1 list", done.stdout)
            repo.write("a/x.txt", "y\n")
            repo.commit("change")
            done = self.run_it(folder, "--base", base)
            self.assertEqual(1, done.returncode)
            self.assertIn("::error::", done.stdout)
            self.assertIn("a/x.txt", done.stdout)
            self.assertEqual(2, self.run_it(folder).returncode)
            self.assertEqual(2, self.run_it(folder, "--base", "").returncode)
            # A first push of the default branch: compared with nothing, so its new list must
            # verify, and here it does not (x.txt changed after its list was written).
            self.assertEqual(1, self.run_it(folder, "--base", "0" * 40, "--ref", "refs/heads/main",
                                            "--default-ref", "refs/heads/main").returncode)
            # No base from the event: the default branch's merge-base is used.
            self.assertEqual(2, self.run_it(folder, "--default-ref", "refs/heads/nope").returncode)
            no_branch = self.run_it(folder, "--default-ref", "refs/remotes/origin/")
            self.assertEqual(2, no_branch.returncode)
            repo.git("checkout", "-q", "-b", "side", base)
            repo.write("a/x.txt", "changed on a side branch\n")
            repo.commit("side")
            done = self.run_it(folder, "--default-ref", "refs/heads/main", "--base", "0" * 40,
                               "--ref", "refs/heads/side")
            self.assertEqual(1, done.returncode, done.stdout)
            repo.git("checkout", "-q", "main")
            repo.git("reset", "-q", "--hard", base)
            done = self.run_it(folder, "--default-ref", "refs/heads/main")
            self.assertEqual(0, done.returncode, done.stdout)


if __name__ == "__main__":
    unittest.main()
