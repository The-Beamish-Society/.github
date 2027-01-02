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

    def test_template_keeps_unfilled_credits_in_a_comment(self):
        raw = read(".github/pull_request_template.md")
        visible = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
        self.assertEqual(3, visible.count("- [ ]"))
        self.assertNotRegex(visible, r"Designed by Humans|Built with|Reviewed by|<AGENT")
        self.assertIn("Paste it on a new line after the closing comment marker.", raw)
        self.assertIn("Fill in confirmed names only.", raw)
        self.assertIn("agent and model separated by a space.", " ".join(raw.split()))
        self.assertIn("Update the credit when the current change has been reviewed.", raw)
        self.assertIn(self.pending + "\n" + self.reviewed, raw)

    def test_guide_examples_follow_the_two_forms(self):
        text = read("CONTRIBUTING.md")
        self.assertIn(self.reviewed, text)
        self.assertIn("### PR signature\n", text)
        adoption = read("docs/ADOPTING.md")
        self.assertIn("../CONTRIBUTING.md#pr-signature", adoption)
        self.assertIn("../.github/pull_request_template.md", adoption)
        self.assertIn("CONTRIBUTING.md#pr-signature", read("AGENTS.md"))
        builder = "Codex GPT-6.3 Astra"
        examples = re.findall(r"^> (Designed by Humans, .*)$", text, re.M)
        self.assertCountEqual(examples, [
            self.reviewed.replace("<AGENT - MODEL>", "{}", 2).format(builder, "Claude Opus 5.5"),
            self.pending.replace("<AGENT - MODEL>", builder),
        ])

    def test_instructions_for_credit_and_reassessment(self):
        guide = " ".join(read("CONTRIBUTING.md").split())
        for instruction in (
            "even when you supply the description from the command line.",
            "with the agent name, a space and the model name.",
            "List multiple contributors with “and”.",
            "If you cannot confirm a model, give the agent name alone.",
            "Use “Humans” for a role performed entirely by people.",
            "The verdict stays in the review record.",
            "If a new revision needs another review, return to the pending wording.",
        ):
            self.assertIn(instruction, guide)

    def test_copyable_agent_instructions_support_both_forms(self):
        page = read("docs/AGENTS-template.md")
        self.assertIn("Leave the signature placeholders for the PR author to fill in per change.",
                      page)
        block, = re.findall(r"```markdown\n(.*?)\n```", page, re.S)
        self.assertIn(self.pending, block)
        self.assertIn(self.reviewed, block)
        self.assertIn("Use confirmed names only.", block)
        self.assertIn("Separate agent and model with a space.", block)
        self.assertIn("Update it after review.", block)
        self.assertIn("including when using the CLI.", block)


if __name__ == "__main__":
    unittest.main()
