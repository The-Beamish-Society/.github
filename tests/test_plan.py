import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from ci import plan


class TestBuild(unittest.TestCase):
    def test_test_runs_on_every_python_and_the_rest_on_the_last(self):
        got = plan.build('["lint", "test", "package"]', '["3.11", "3.14"]')
        self.assertEqual(
            [("lint", "lint", "3.14"), ("test", "test (3.11)", "3.11"),
             ("test", "test (3.14)", "3.14"), ("package", "package", "3.14")],
            [(e["check"], e["label"], e["python"]) for e in got])

    def test_one_python_or_none_keeps_the_plain_name(self):
        for python, want in (('["3.14"]', "3.14"), ("[]", "")):
            got = plan.build('["lint", "test"]', python)
            self.assertEqual(["lint", "test"], [e["label"] for e in got])
            self.assertEqual({want}, {e["python"] for e in got})

    def test_deep_stands_alone(self):
        self.assertEqual(["deep"], [e["label"] for e in plan.build('["deep"]', "[]")])

    def test_what_is_refused(self):
        for checks in ("", "[]", "lint", '{"lint": 1}', '["lint"]', '["test"]',
                       '["lint", "test", "test"]', '["lint", "test", "deep"]',
                       '["lint", "test", "Bad Name"]', '["lint", "test", "x; rm"]',
                       '["lint", "test", "x\\n"]', '["lint", "test", "-f"]',
                       '["lint", "test", 3]', '["lint", "test", "required"]',
                       '["lint", "test", "workflows"]', '["lint", "test", "list"]',
                       '["lint", "test", "setup"]', '["lint", "test", "check"]'):
            with self.subTest(checks=checks), self.assertRaises(ValueError):
                plan.build(checks, "[]")

    def test_a_python_that_is_not_a_version_is_refused(self):
        for python in ("", "3.14", "[3.14]", '["3.x"]', '["3.14", "3.14"]', '["2.7"]'):
            with self.subTest(python=python), self.assertRaises(ValueError):
                plan.build('["lint", "test"]', python)

    def test_a_typo_for_a_required_word_is_named(self):
        with self.assertRaises(ValueError) as caught:
            plan.build('["lint", "tset"]', "[]")
        self.assertIn("test", str(caught.exception))
        self.assertIn("tset", str(caught.exception))


class TestCommand(unittest.TestCase):
    def _run(self, checks):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "out")
            said = io.StringIO()
            with mock.patch.dict(os.environ, {"CHECKS": checks, "PYTHON": "[]",
                                              "GITHUB_OUTPUT": path}), redirect_stdout(said):
                code = plan.main()
            written = ""
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    written = fh.read()
        return code, said.getvalue(), written

    def test_it_writes_the_matrix(self):
        code, _said, written = self._run('["lint", "test"]')
        self.assertEqual(0, code)
        self.assertEqual('matrix=[{"check": "lint", "label": "lint", "python": ""}, '
                         '{"check": "test", "label": "test", "python": ""}]\n', written)

    def test_sealed_runs_in_its_own_job_not_through_make(self):
        code, said, written = self._run('["lint", "test", "sealed"]')
        self.assertEqual(0, code)
        self.assertEqual('matrix=[{"check": "lint", "label": "lint", "python": ""}, '
                         '{"check": "test", "label": "test", "python": ""}]\n', written)
        self.assertIn("sealed, from the shared commit", said)
        self.assertEqual(["lint", "test"],
                         [job["check"] for job in plan.build('["lint", "test", "sealed"]', "[]")])

    def test_a_refusal_is_one_error_line_and_writes_nothing(self):
        code, said, written = self._run('["lint", "test", "a\\nb"]')
        self.assertEqual(1, code)
        self.assertEqual("", written)
        self.assertTrue(said.startswith("::error::"), said)
        self.assertEqual(1, len(said.splitlines()))


if __name__ == "__main__":
    unittest.main()
