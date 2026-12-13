import io
import json
import os
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest import mock

from ci import release_guard as guard

GREEN = [{"name": "check / required", "conclusion": "success", "app": {"id": 15368}}]
SHA = "a" * 40


class TestProblems(unittest.TestCase):
    def test_a_good_release_has_no_problems(self):
        self.assertEqual([], guard.problems("v1.2.3", "1.2.3", True, GREEN, False))

    def test_each_refusal(self):
        red = [dict(GREEN[0], conclusion="failure")]
        running = [dict(GREEN[0], conclusion=None)]
        other_app = [dict(GREEN[0], app={"id": 1})]
        other_name = [dict(GREEN[0], name="required")]
        for args in (("v1.2.4", "1.2.3", True, GREEN, False),
                     ("1.2.3", "1.2.3", True, GREEN, False),
                     ("v", "", True, GREEN, False),
                     ("v1.2.3", "1.2.3", False, GREEN, False),
                     ("v1.2.3", "1.2.3", True, [], False),
                     ("v1.2.3", "1.2.3", True, red, False),
                     ("v1.2.3", "1.2.3", True, running, False),
                     ("v1.2.3", "1.2.3", True, GREEN + red, False),
                     ("v1.2.3", "1.2.3", True, other_app, False),
                     ("v1.2.3", "1.2.3", True, other_name, False),
                     ("v1.2.3", "1.2.3", True, GREEN, True)):
            with self.subTest(args=args):
                self.assertEqual(1, len(guard.problems(*args)))


class TestCommand(unittest.TestCase):
    """The lookups, with `git`, `gh` and `make` replaced."""

    def _run(self, **changes):
        answers = {"make": (0, "1.2.3\n", ""), "git": (0, "b" * 40 + "\n" + SHA + "\n", ""),
                   "checks": (0, json.dumps({"total_count": 1, "check_runs": GREEN}), ""),
                   "releases": (1, "", "gh: Not Found (HTTP 404)")}
        answers.update(changes)
        self.asked = []

        def run(argv, **options):
            key = argv[0] if argv[0] != "gh" else (
                "checks" if any("check-runs" in part for part in argv) else "releases")
            self.asked.append((key, list(argv), options.get("env")))
            code, out, err = answers[key]
            return subprocess.CompletedProcess(argv, code, out, err)

        said = io.StringIO()
        environment = {"TAG": "v1.2.3", "SHA": SHA, "REPOSITORY": "o/r",
                       "DEFAULT_BRANCH": "trunk", "GH_TOKEN": "t", "GITHUB_TOKEN": "t"}
        with mock.patch.dict(os.environ, environment), redirect_stdout(said), \
                mock.patch.object(guard.subprocess, "run", side_effect=run):
            code = guard.main()
        return code, said.getvalue()

    def test_a_good_release(self):
        self.assertEqual(0, self._run()[0])
        asked = {key: argv for key, argv, _env in self.asked}
        # The full name: `origin/trunk` alone could be a tag.
        self.assertEqual(["git", "rev-list", "--first-parent", "refs/remotes/origin/trunk"],
                         asked["git"])
        self.assertIn("repos/o/r/commits/%s/check-runs" % SHA, asked["checks"])
        self.assertIn("check_name=check / required", asked["checks"])
        self.assertEqual(["gh", "api", "repos/o/r/releases/tags/v1.2.3"], asked["releases"])

    def test_the_repositorys_own_code_runs_last_and_without_the_token(self):
        self._run()
        self.assertEqual("make", self.asked[-1][0])
        environment = self.asked[-1][2]
        self.assertNotIn("GH_TOKEN", environment)
        self.assertNotIn("GITHUB_TOKEN", environment)
        self.assertIn("PATH", environment)
        for changes in ({"git": (0, "b" * 40, "")}, {"checks": (1, "", "")},
                        {"releases": (0, "{}", "")}):
            with self.subTest(changes=changes):
                self._run(**changes)
                self.assertNotIn("make", [key for key, _argv, _env in self.asked])

    def test_what_is_refused(self):
        many = json.dumps({"total_count": 2, "check_runs": GREEN})
        for changes in ({"make": (2, "", "no rule")}, {"make": (0, "1.2.4\n", "")},
                        {"git": (0, "", "")}, {"git": (0, "b" * 40, "")},
                        {"git": (128, SHA, "fatal")},
                        {"checks": (1, "", "HTTP 500")}, {"checks": (0, "not json", "")},
                        {"checks": (0, "{}", "")}, {"checks": (0, many, "")},
                        {"releases": (0, "{}", "")}, {"releases": (1, "", "HTTP 502")},
                        {"releases": (1, "", "")}):
            with self.subTest(changes=changes):
                code, said = self._run(**changes)
                self.assertEqual(1, code, said)
                self.assertIn("::error::", said)


if __name__ == "__main__":
    unittest.main()
