"""The rules every workflow here keeps, read from the files themselves."""

import pathlib
import re
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def load(name):
    with open(WORKFLOWS / name, encoding="utf-8") as fh:
        # BaseLoader: every value stays the text it was written as, and `on` stays a key.
        return yaml.load(fh, Loader=yaml.BaseLoader)


def every_workflow():
    return {path.name: load(path.name) for path in sorted(WORKFLOWS.glob("*.y*ml"))}


def steps(workflow):
    return [step for job in workflow["jobs"].values() for step in job.get("steps", [])]


class TestEveryWorkflow(unittest.TestCase):
    def test_there_are_workflows(self):
        self.assertLessEqual({"check.yml", "ci.yml", "release.yml"}, set(every_workflow()))

    def test_everything_used_is_pinned(self):
        for name, workflow in every_workflow().items():
            used = [job["uses"] for job in workflow["jobs"].values() if "uses" in job]
            used += [step["uses"] for step in steps(workflow) if "uses" in step]
            for reference in used:
                with self.subTest(workflow=name, uses=reference):
                    self.assertRegex(reference, r"^(\./|[\w.-]+/[\w./-]+@[0-9a-f]{40}$)")

    def test_every_job_has_a_limit_and_the_one_runner(self):
        for name, workflow in every_workflow().items():
            for job_name, job in workflow["jobs"].items():
                if "uses" in job:
                    continue
                with self.subTest(workflow=name, job=job_name):
                    self.assertIn("timeout-minutes", job)
                    self.assertEqual("ubuntu-24.04", job["runs-on"])

    def test_no_checkout_keeps_a_credential(self):
        for name, workflow in every_workflow().items():
            for step in steps(workflow):
                if step.get("uses", "").startswith("actions/checkout@"):
                    with self.subTest(workflow=name):
                        self.assertEqual("false", step["with"]["persist-credentials"])

    def test_no_script_holds_an_expression(self):
        # A value pasted into a script can be a command; one in the environment cannot.
        for name, workflow in every_workflow().items():
            for step in steps(workflow):
                with self.subTest(workflow=name, step=step.get("name")):
                    self.assertNotIn("${{", step.get("run", ""))


class TestTheSharedCheck(unittest.TestCase):
    def setUp(self):
        self.workflow = load("check.yml")
        self.jobs = self.workflow["jobs"]

    def test_it_takes_no_secret_and_reads_only(self):
        self.assertEqual({"contents": "read"}, self.workflow["permissions"])
        self.assertNotIn("secrets", (WORKFLOWS / "check.yml").read_text(encoding="utf-8"))
        for job in self.jobs.values():
            self.assertNotIn("permissions", job)

    def test_its_inputs(self):
        inputs = self.workflow["on"]["workflow_call"]["inputs"]
        self.assertEqual({"checks", "python", "node", "timeout-minutes"}, set(inputs))
        self.assertEqual("true", inputs["checks"]["required"])
        self.assertEqual("[]", inputs["python"]["default"])

    def test_required_always_runs_and_sees_every_other_job(self):
        required = self.jobs["required"]
        self.assertEqual("always()", re.sub(r"^\$\{\{\s*|\s*\}\}$", "", required["if"]))
        self.assertEqual({"list", "run", "workflows"}, set(required["needs"]))
        self.assertEqual({"list", "run", "workflows", "required"}, set(self.jobs))
        self.assertNotIn("name", required)

    def test_nothing_is_allowed_to_fail_quietly(self):
        text = (WORKFLOWS / "check.yml").read_text(encoding="utf-8")
        self.assertNotIn("continue-on-error", text)
        self.assertNotIn("|| true", text)
        self.assertEqual("false", self.jobs["run"]["strategy"]["fail-fast"])

    def test_its_scripts_come_from_its_own_commit(self):
        for job in ("list", "workflows", "required"):
            with self.subTest(job=job):
                own = [step["with"] for step in self.jobs[job]["steps"]
                       if "workflow_sha" in str(step.get("with"))]
                self.assertEqual(1, len(own))
                self.assertEqual("${{ job.workflow_repository }}", own[0]["repository"])
                self.assertEqual("${{ job.workflow_sha }}", own[0]["ref"])


class TestTheRelease(unittest.TestCase):
    def setUp(self):
        self.jobs = load("release.yml")["jobs"]

    def test_only_publish_can_write(self):
        self.assertEqual({"contents": "read"}, load("release.yml")["permissions"])
        self.assertEqual({"contents": "read", "checks": "read"}, self.jobs["build"]["permissions"])
        self.assertEqual({"contents": "write"}, self.jobs["publish"]["permissions"])

    def test_publish_runs_no_code_from_the_repository(self):
        publish = self.jobs["publish"]
        self.assertEqual("build", publish["needs"])
        self.assertNotIn("checkout", str(publish))
        self.assertNotIn("make ", " ".join(step.get("run", "") for step in publish["steps"]))

    def test_a_published_file_is_never_replaced(self):
        for path in WORKFLOWS.glob("*.yml"):
            text = path.read_text(encoding="utf-8")
            for words in ("--clobber", "gh release upload", "gh release edit"):
                with self.subTest(path=path.name, words=words):
                    self.assertNotIn(words, text)


if __name__ == "__main__":
    unittest.main()
