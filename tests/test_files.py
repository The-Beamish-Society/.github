"""The rule, the pages and the examples say the same thing as the workflows."""

import json
import pathlib
import re
import unittest

import yaml

from ci import plan, release_guard
from tools import audit

ROOT = pathlib.Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


class TestTheRule(unittest.TestCase):
    def setUp(self):
        self.rule = json.loads(read("settings/org-ruleset.json"))

    def test_it_is_on_and_nobody_is_exempt(self):
        self.assertEqual("active", self.rule["enforcement"])
        self.assertEqual([], self.rule["bypass_actors"])
        self.assertEqual(["~DEFAULT_BRANCH"], self.rule["conditions"]["ref_name"]["include"])
        self.assertEqual([".github", "imitation-krab"],
                         self.rule["conditions"]["repository_name"]["include"])

    def test_the_report_accepts_it(self):
        rules = [dict(rule, ruleset_id=1) for rule in self.rule["rules"]]
        lines = dict(audit._rules({"rules": rules, "bypass": {1: []}}, with_check=True))
        self.assertEqual({"ok"}, set(lines.values()))

    def test_its_details(self):
        found = {rule["type"]: rule.get("parameters") for rule in self.rule["rules"]}
        self.assertEqual({"deletion", "non_fast_forward", "pull_request",
                          "required_status_checks"}, set(found))
        self.assertEqual(0, found["pull_request"]["required_approving_review_count"])
        self.assertEqual({"merge", "squash", "rebase"},
                         set(found["pull_request"]["allowed_merge_methods"]))
        self.assertFalse(found["required_status_checks"]["strict_required_status_checks_policy"])
        self.assertEqual([{"context": release_guard.REQUIRED,
                           "integration_id": release_guard.GITHUB_ACTIONS}],
                         found["required_status_checks"]["required_status_checks"])
        self.assertEqual((release_guard.REQUIRED, release_guard.GITHUB_ACTIONS),
                         (audit.REQUIRED, audit.GITHUB_ACTIONS))


class TestTheGuide(unittest.TestCase):
    def test_its_ci_file_is_one_the_report_accepts(self):
        examples = re.findall(r"```yaml\n(.*?)```", read("docs/ADOPTING.md"), re.S)
        self.assertEqual(2, len(examples))
        ci = examples[0].replace("<40-character commit>", "d" * 40)
        self.assertIsNone(audit.ci_problem(ci))
        given = yaml.safe_load(ci)["jobs"]["check"]["with"]
        self.assertEqual(3, len(plan.build(given["checks"], given["python"])))
        self.assertEqual({"contents": "write", "checks": "read"},
                         yaml.safe_load(examples[1])["jobs"]["release"]["permissions"])


class TestThePages(unittest.TestCase):
    def test_shard_policy_in_the_guide_and_copyable_agent_instructions(self):
        guide, = re.findall(r"^### When to split a test suite\n(.*?)(?=^#{1,3} |\Z)",
                            read("docs/ADOPTING.md"), re.M | re.S)
        template, = re.findall(r"```markdown\n(.*?)\n```", read("docs/AGENTS-template.md"), re.S)
        # Compare just the policy, ignoring wrapping. Checking isolated sentences
        # let a contradictory exception slip in after the timeout rule.
        timing = (
            "Time each CI shard including fixtures. Exclude queue time, checkout and `make setup`. "
            "Compare runs on the same kind of runner and runtime version. "
            "When a suite or shard regularly takes 10 minutes or more, split or rebalance it. "
            "Unequal splits are fine. The 10-minute threshold is advisory. "
            "Set a 15-minute timeout per shard. A timeout fails the required check."
        )
        matrix = (
            "Run every shard inside `make test`. Only `test` runs on every listed Python version."
        )
        expected = (
            f"Treat an unsplit suite as one shard. {timing} "
            "Use measured runtimes to leave room below 10 minutes. Moving slow integration tests "
            "into a four-minute shard might leave eight minutes of unit tests. "
            f"{matrix} "
            "Adding `test-integration` to `checks` would run it only on the last version. "
            "Run the full suite exactly once per required configuration. "
            "Have `make test` fail if any shard fails or goes missing. "
            "The shared workflow's `timeout-minutes` covers the whole job, including setup. "
            "Allow time for all shards, especially if they run in sequence. "
            "The job timeout cannot enforce individual shard limits. "
            "Set those in the repository's test runner."
        )
        self.assertEqual(" ".join(guide.split()), expected)
        paragraphs = [" ".join(p.split()) for p in template.split("\n\n")]
        self.assertIn(f"{timing} {matrix}", paragraphs)

    def test_shard_instructions_match_the_shared_workflow(self):
        jobs = plan.build('["lint", "test", "test-integration"]', '["3.11", "3.15"]')
        self.assertEqual([("test", "3.11"), ("test", "3.15"), ("test-integration", "3.15")],
                         [(j["check"], j["python"]) for j in jobs if j["check"] != "lint"])

    def test_links_between_files_lead_somewhere(self):
        for page in [*ROOT.glob("*.md"), *ROOT.glob("docs/*.md")]:
            for target in re.findall(r"\]\(([^)#]+)\)", page.read_text(encoding="utf-8")):
                if "://" not in target and not target.startswith("mailto:"):
                    with self.subTest(page=page.name, target=target):
                        self.assertTrue((page.parent / target).exists())

    def test_every_issue_form_reads(self):
        for form in (ROOT / ".github" / "ISSUE_TEMPLATE").glob("*.yml"):
            with self.subTest(form=form.name):
                self.assertLessEqual({"name", "description", "body"},
                                     set(yaml.safe_load(form.read_text(encoding="utf-8"))))


class TestPRSignature(unittest.TestCase):
    pending = "Designed by Humans, Built with <AGENT - MODEL>. Review pending."
    reviewed = "Designed by Humans, Built with <AGENT - MODEL>, Reviewed by <AGENT - MODEL>."

    @staticmethod
    def paragraphs(text):
        # Check whole instructions, including who acts and when, ignoring line wrapping.
        return [" ".join(part.split()) for part in text.split("\n\n")]

    def test_template_keeps_unfilled_credits_in_a_comment(self):
        raw = read(".github/pull_request_template.md")
        visible = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
        self.assertEqual(3, visible.count("- [ ]"))
        self.assertNotRegex(visible, r"Designed by Humans|Built with|Reviewed by|<AGENT")
        comments = re.findall(r"<!--(.*?)-->", raw, re.S)
        forms = self.pending + "\n" + self.reviewed
        matches = [comment for comment in comments if forms in comment]
        self.assertEqual(len(matches), 1)
        comment = matches[0]
        self.assertEqual(" ".join(comment.split()), (
            "For an agent-assisted PR, copy one of the two lines inside this comment. "
            "Paste it on a new line after the closing comment marker. "
            f"Text inside this comment is hidden. {self.pending} {self.reviewed} "
            "Fill in confirmed names only. Replace each placeholder with the agent and model "
            "separated by a space. Update the credit when the current change has been reviewed."
        ))

    def test_guide_examples_follow_the_two_forms(self):
        text = read("CONTRIBUTING.md")
        self.assertIn(f"`{self.reviewed}`", self.paragraphs(text))
        builder = "Codex GPT-6.3 Astra"
        examples = re.findall(r"^> (Designed by Humans, .*)$", text, re.M)
        self.assertEqual(examples, [
            self.reviewed.replace("<AGENT - MODEL>", "{}", 2).format(builder, "Claude Opus 5.5"),
            self.pending.replace("<AGENT - MODEL>", builder),
        ])

    def test_repositories_point_to_the_signature_at_the_end_of_the_pr(self):
        self.assertIn("### PR signature", read("CONTRIBUTING.md").splitlines())
        self.assertIn(
            "End agent-assisted PR descriptions with the "
            "[PR signature](CONTRIBUTING.md#pr-signature).",
            read("AGENTS.md").splitlines(),
        )
        self.assertIn(
            "Use the [standard signature](../CONTRIBUTING.md#pr-signature) at the end of "
            "agent-assisted pull request descriptions. If your repository has its own template, "
            "include the instructions from the "
            "[shared PR template](../.github/pull_request_template.md). "
            "Builders who supply the description directly include the signature themselves.",
            self.paragraphs(read("docs/ADOPTING.md")),
        )

    def test_instructions_for_credit_and_reassessment(self):
        guide = self.paragraphs(read("CONTRIBUTING.md"))
        self.assertIn(
            "End an agent-assisted pull request description with this line, even when you "
            "supply the description from the command line.", guide)
        self.assertIn(
            "Replace each `<AGENT - MODEL>` with the agent name, a space and the model name. "
            "List multiple contributors with “and”. If you cannot confirm a model, give the "
            "agent name alone. Use “Humans” for a role performed entirely by people.", guide)
        self.assertIn(
            "While review is outstanding, use the shorter form below. Update it when review "
            "finishes. If a new revision needs another review, return to the pending wording. "
            "Reviewer credit records who reviewed the change. The verdict stays in the review "
            "record.", guide)

    def test_copyable_agent_instructions_support_both_forms(self):
        page = read("docs/AGENTS-template.md")
        self.assertIn("Leave the signature placeholders for the PR author to fill in per change.",
                      page)
        block, = re.findall(r"```markdown\n(.*?)\n```", page, re.S)
        instructions = self.paragraphs(block)
        self.assertIn(
            "End agent-assisted PR descriptions with this signature, including when using the CLI.",
            instructions)
        self.assertIn(f"`{self.reviewed}`", instructions)
        self.assertIn(
            "Use confirmed names only. Separate agent and model with a space. "
            f"While awaiting review, write `{self.pending}` Update it after review.", instructions)


if __name__ == "__main__":
    unittest.main()
