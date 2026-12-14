"""The rules every workflow here keeps, read from the files themselves."""

import os
import pathlib
import re
import subprocess
import tempfile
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
        self.assertEqual({"list", "run", "sealed", "workflows"}, set(required["needs"]))
        self.assertEqual({"list", "run", "sealed", "workflows", "required"}, set(self.jobs))
        self.assertNotIn("name", required)

    def test_nothing_is_allowed_to_fail_quietly(self):
        text = (WORKFLOWS / "check.yml").read_text(encoding="utf-8")
        self.assertNotIn("continue-on-error", text)
        self.assertNotIn("|| true", text)
        self.assertEqual("false", self.jobs["run"]["strategy"]["fail-fast"])

    def test_its_scripts_come_from_its_own_commit(self):
        for job in ("list", "sealed", "workflows", "required"):
            with self.subTest(job=job):
                own = [step["with"] for step in self.jobs[job]["steps"]
                       if "workflow_sha" in str(step.get("with"))]
                self.assertEqual(1, len(own))
                self.assertEqual("${{ job.workflow_repository }}", own[0]["repository"])
                self.assertEqual("${{ job.workflow_sha }}", own[0]["ref"])


def step(workflow, job, name):
    found = [entry for entry in load(workflow)["jobs"][job]["steps"] if entry["name"] == name]
    assert len(found) == 1, (workflow, job, name, len(found))
    return found[0]


class TestTheDecidingSteps(unittest.TestCase):
    """Word for word. A change to any of these can turn a red run green, so it has to be
    made here as well, on purpose."""

    STEPS = {
        ("check.yml", "list", "Read the list"): (
            "python3 ci/plan.py",
            {"CHECKS": "${{ inputs.checks }}", "PYTHON": "${{ inputs.python }}"}),
        ("check.yml", "run", "make setup"): ("make setup", None),
        ("check.yml", "run", "Run the check"): ('make "$CHECK"', {"CHECK": "${{ matrix.check }}"}),
        ("check.yml", "sealed", "Frozen files must be as they were"): (
            'python3 -I ../shared/ci/sealed.py --base "$BEFORE" --ref "$REF" '
            '--pr-head "$PR_HEAD" --pr-base "$PR_BASE" --default-ref "$DEFAULT_REF"', {
                "BEFORE": "${{ github.event.before }}",
                "PR_HEAD": "${{ github.event.pull_request.head.sha }}",
                "PR_BASE": "${{ github.event.pull_request.base.sha }}",
                "REF": "${{ github.ref }}",
                "DEFAULT_REF": ("refs/remotes/origin/${{ github.event.repository.default_branch"
                                " || github.ref_name }}")}),
        ("check.yml", "workflows", "Look for mistakes (actionlint)"): ("actionlint", None),
        ("check.yml", "workflows", "Look for security problems (zizmor)"): (
            "zizmor --offline --min-severity medium .github/workflows/", None),
        ("check.yml", "required", "Every check must have passed"): (
            "python3 ci/verdict.py", {"NEEDS": "${{ toJSON(needs) }}"}),
        ("release.yml", "build", "This release must have earned it"): (
            "python3 ../shared/ci/release_guard.py", {
                "GH_TOKEN": "${{ github.token }}", "TAG": "${{ github.ref_name }}",
                "SHA": "${{ github.sha }}", "REPOSITORY": "${{ github.repository }}",
                "DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}"}),
        ("release.yml", "build", "Build the files"): ("make setup\nmake dist\n", None),
        ("release.yml", "build", "Write the checksums"): (
            "sha256sum -- * > ../SHA256SUMS\nmv ../SHA256SUMS SHA256SUMS\ncat SHA256SUMS\n", None),
        ("release.yml", "publish", "The tag must still name the commit that passed"): (
            'now="$(gh api "repos/$GH_REPO/commits/refs/tags/$TAG" --jq .sha)"\n'
            'if [ "$now" != "$GITHUB_SHA" ]; then\n'
            '  echo "::error::$TAG was moved while it was being released"\n'
            "  exit 1\nfi\n",
            {"GH_TOKEN": "${{ github.token }}", "GH_REPO": "${{ github.repository }}",
             "TAG": "${{ github.ref_name }}"}),
        ("release.yml", "publish", "Check and publish them"): (
            "(cd dist && sha256sum --strict --check SHA256SUMS)\n"
            'gh release create "$TAG" --verify-tag --generate-notes --title "$TAG" dist/*\n',
            {"GH_TOKEN": "${{ github.token }}", "GH_REPO": "${{ github.repository }}",
             "TAG": "${{ github.ref_name }}"}),
    }

    def test_each_says_exactly_this(self):
        for (workflow, job, name), (run, env) in self.STEPS.items():
            with self.subTest(workflow=workflow, job=job, step=name):
                found = step(workflow, job, name)
                self.assertEqual(run, found["run"])
                self.assertEqual(env, found.get("env"))
                self.assertLessEqual(set(found), {"name", "id", "run", "env", "working-directory"})

    def test_the_matrix_and_the_output_are_joined(self):
        jobs = load("check.yml")["jobs"]
        self.assertEqual({"matrix": "${{ steps.plan.outputs.matrix }}"}, jobs["list"]["outputs"])
        self.assertNotIn("if", jobs["sealed"])
        self.assertEqual("list", jobs["sealed"]["needs"])
        history = step("check.yml", "sealed", "Get the code, with its history")["with"]
        self.assertEqual("0", history["fetch-depth"])
        self.assertEqual({"include": "${{ fromJSON(needs.list.outputs.matrix) }}"},
                         jobs["run"]["strategy"]["matrix"])
        self.assertEqual("plan", step("check.yml", "list", "Read the list")["id"])
        self.assertEqual("${{ matrix.label }}", jobs["run"]["name"])
        for job in ("list", "run", "sealed", "workflows"):
            self.assertNotIn("if", jobs[job])

    def test_the_order(self):
        names = [entry["name"] for entry in load("check.yml")["jobs"]["run"]["steps"]]
        self.assertEqual(["make setup", "Run the check"], names[-2:])
        self.assertLess(names.index("The check must be a real target"), names.index("make setup"))
        names = [entry["name"] for entry in load("release.yml")["jobs"]["build"]["steps"]]
        self.assertLess(names.index("This release must have earned it"),
                        names.index("Build the files"))
        names = [entry["name"] for entry in load("release.yml")["jobs"]["publish"]["steps"]]
        self.assertEqual(["The tag must still name the commit that passed",
                          "Check and publish them"], names[-2:])


class TestACheckMustBeARealTarget(unittest.TestCase):
    """`make web` beside a folder called `web`, and no such target, says there is nothing
    to do and succeeds. The step before it has to refuse that."""

    def _ask(self, makefile, files=(), folders=()):
        script = step("check.yml", "run", "The check must be a real target")
        self.assertEqual({"CHECK": "${{ matrix.check }}"}, script["env"])
        with tempfile.TemporaryDirectory() as directory:
            for name in folders:
                os.mkdir(os.path.join(directory, name))
            for name in files:
                pathlib.Path(directory, name).write_text("exit 1\n", encoding="utf-8")
            pathlib.Path(directory, "Makefile").write_text(makefile, encoding="utf-8")
            done = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script["run"]],
                                  cwd=directory, env=dict(os.environ, CHECK="web"),
                                  capture_output=True, text=True, check=False)
        return done.returncode, done.stdout

    SETUP = ".PHONY: setup\nsetup:\n\techo ready\n"

    def test_a_real_target_is_accepted(self):
        real = ["web:\n\techo hi\n", ".PHONY: web\nweb:\n\techo hi\n",
                ".PHONY: web inner\nweb: inner\ninner:\n\techo hi\n"]
        version = subprocess.run(["make", "--version"], capture_output=True, text=True, check=True)
        if "GNU Make 3" not in version.stdout:
            # A Mac's own make answers 2 here. CI's answers 1, like for any other target.
            real.append(".PHONY: web\nweb:\n\t@$(MAKE) inner\ninner:\n\techo hi\n")
        for rest in real:
            with self.subTest(rest=rest):
                code, said = self._ask(self.SETUP + rest)
                self.assertEqual(0, code, said)

    def test_what_would_run_nothing_is_refused_by_name(self):
        for rest, files, folders in (("", (), ()), ("", (), ("web",)), ("", ("web",), ()),
                                     ("", ("web.sh",), ()), (".PHONY: web\n", (), ()),
                                     (".PHONY: web\n", (), ("web",)),
                                     ("web:\n\techo hi\n", (), ("web",))):
            with self.subTest(rest=rest, files=files, folders=folders):
                code, said = self._ask(self.SETUP + rest, files, folders)
                self.assertEqual(1, code)
                self.assertIn("::error::", said)
                self.assertIn("make web", said)

    def test_setup_must_be_real_as_well(self):
        code, said = self._ask(".PHONY: web\nweb:\n\techo hi\n", (), ("setup",))
        self.assertEqual(1, code)
        self.assertIn("make setup", said)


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
