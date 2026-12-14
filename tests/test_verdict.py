import io
import json
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

from ci import verdict


def needs(sealed="success", **results):
    """What GitHub's toJSON(needs) gives. `sealed`: the sealed job's result (None: absent)."""
    found = {job: {"result": result, "outputs": {}} for job, result in results.items()}
    if sealed is not None:
        found["sealed"] = {"result": sealed, "outputs": {}}
    return json.dumps(found)


class TestProblems(unittest.TestCase):
    def test_only_three_successes_pass(self):
        self.assertEqual([], verdict.problems(needs(list="success", run="success",
                                                    workflows="success")))
        for bad in ("failure", "cancelled", "skipped", "", "neutral"):
            for job in ("list", "run", "workflows"):
                results = {"list": "success", "run": "success", "workflows": "success", job: bad}
                with self.subTest(job=job, bad=bad):
                    found = verdict.problems(needs(**results))
                    self.assertEqual(1, len(found))
                    self.assertIn(job, found[0])

    def test_sealed_always_runs_and_must_pass(self):
        ok = {"list": "success", "run": "success", "workflows": "success"}
        self.assertEqual([], verdict.problems(needs(sealed="success", **ok)))
        for result in ("skipped", "failure", "cancelled", None):
            with self.subTest(result=result):
                got = verdict.problems(needs(sealed=result, **ok))
                self.assertEqual(1, len(got), got)
                self.assertIn("sealed", got[0])

    def test_a_missing_job_or_unreadable_text_fails(self):
        for text in ("", "{}", "[]", "null", "not json", '{"list": 1}',
                     needs(run="success", workflows="success")):
            with self.subTest(text=text):
                self.assertTrue(verdict.problems(text))

    def test_the_command(self):
        for text, want in ((needs(list="success", run="success", workflows="success"), 0),
                           (needs(list="success", run="skipped", workflows="success"), 1)):
            said = io.StringIO()
            with mock.patch.dict(os.environ, {"NEEDS": text}), redirect_stdout(said):
                self.assertEqual(want, verdict.main())
            self.assertEqual(bool(want), "::error::" in said.getvalue())
        with mock.patch.dict(os.environ), redirect_stdout(io.StringIO()):
            os.environ.pop("NEEDS", None)
            self.assertEqual(1, verdict.main())


if __name__ == "__main__":
    unittest.main()
