import unittest

from tools import audit

PIN = "b" * 40
CI = """
name: ci
on:
  pull_request:
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  check:
    uses: The-Beamish-Society/.github/.github/workflows/check.yml@%s  # v1.0.0
    with:
      checks: '["lint", "test"]'
""" % PIN


def rules(app=15368, context="check / required", approvals=0):
    return [
        {"type": "deletion", "ruleset_id": 7},
        {"type": "non_fast_forward", "ruleset_id": 7},
        {"type": "pull_request", "ruleset_id": 7,
         "parameters": {"required_approving_review_count": approvals}},
        {"type": "required_status_checks", "ruleset_id": 7, "parameters": {
            "required_status_checks": [{"context": context, "integration_id": app}],
            "strict_required_status_checks_policy": False}},
    ]


def good(**changes):
    facts = {"name": "o/r", "public": True, "inherits_pages": False, "newest": PIN,
             "rules": rules(), "bypass": {7: []}, "token": "read", "pinned_actions": True,
             "alerts": True, "secret_scanning": True, "push_protection": True,
             "private_reports": True,
             "delete_branch": True, "ci": CI, "makefile": "check:", "readme": "r",
             "license": "l", "security": "s", "deep": None, "has_deep": False}
    facts.update(changes)
    return facts


def said(facts):
    return dict(audit.judge(facts))


class TestJudge(unittest.TestCase):
    def test_everything_right_is_all_ok(self):
        self.assertEqual({"ok"}, set(said(good()).values()))

    def test_what_cannot_be_seen_is_never_ok(self):
        seen = ("rules", "bypass", "token", "pinned_actions", "alerts", "secret_scanning",
                "push_protection", "private_reports", "delete_branch", "ci", "makefile", "readme",
                "license", "security", "newest")
        for fact in seen:
            with self.subTest(fact=fact):
                got = said(good(**{fact: None}))
                unseen = [line for line in got.values() if line == audit.UNSEEN]
                self.assertTrue(unseen, got)
                self.assertFalse([line for line in got.values() if line.startswith("missing")], got)
        # One of two rules' bypass lists hidden is hidden.
        self.assertIn(audit.UNSEEN, said(good(bypass={7: None})).values())
        self.assertIn(audit.UNSEEN, said(good(bypass={})).values())

    def test_what_is_wrong_is_missing(self):
        for changes in (
                {"rules": []}, {"rules": rules(app=1)}, {"rules": rules(app=None)},
                {"rules": rules(context="required")}, {"rules": rules()[1:]},
                {"rules": rules()[:1] + rules()[2:]}, {"rules": rules()[:2] + rules()[3:]},
                {"bypass": {7: [{"actor_type": "OrganizationAdmin"}]}},
                {"token": "write"}, {"pinned_actions": False}, {"alerts": False},
                {"secret_scanning": False}, {"push_protection": False}, {"delete_branch": False},
                {"private_reports": False},
                {"ci": ""}, {"makefile": ""}, {"readme": ""}, {"license": ""}, {"security": ""}):
            with self.subTest(changes=changes):
                got = said(good(**changes))
                self.assertTrue([line for line in got.values() if line.startswith("missing")], got)

    def test_the_ci_file_holds_only_the_expected_lines(self):
        for text in (CI.replace(PIN, "v1"), CI.replace(PIN, "main"),
                     CI.replace("contents", "actions"),
                     CI + "      checks2: x\n", CI + "  other:\n    runs-on: x\n",
                     CI.replace("pull_request:", "pull_request:\n    paths: [a]"),
                     CI.replace("The-Beamish-Society", "someone-else"),
                     CI.replace("check:\n", "check:\n    if: false\n"), "not: [yaml", "just text"):
            with self.subTest(text=text[:200]):
                self.assertTrue(said(good(ci=text))["CI file"].startswith("missing"))

    def test_the_source_repository_calls_its_own_copy(self):
        with open(".github/workflows/ci.yml", encoding="utf-8") as fh:
            own = fh.read()
        got = said(good(name=audit.SOURCE, ci=own))
        self.assertEqual("ok", got["CI file"])
        self.assertNotIn("CI version", got)
        self.assertTrue(said(good(ci=own))["CI file"].startswith("missing"))
        self.assertTrue(said(good(name=audit.SOURCE))["CI file"].startswith("missing"))

    def test_an_older_pin_is_said(self):
        self.assertIn("newer", said(good(newest="c" * 40))["CI version"])

    def test_a_private_repository_needs_no_license_or_secret_scanning(self):
        got = said(good(public=False, license="", secret_scanning=False, push_protection=False))
        self.assertEqual({"ok"}, set(got.values()))

    def test_the_society_supplies_the_security_page(self):
        self.assertEqual("ok", said(good(inherits_pages=True, security=""))["security page"])

    def test_the_last_deep_run(self):
        self.assertNotIn("last deep run", said(good()))
        self.assertEqual(audit.UNSEEN, said(good(has_deep=True))["last deep run"])
        self.assertIn("2026-12-01", said(good(has_deep=True, deep="2026-12-01"))["last deep run"])

    def test_settings_only_asks_for_no_check_or_file(self):
        got = said(good(settings_only=True, ci="", makefile="", license="",
                        rules=rules()[:3], alerts=False))
        self.assertEqual({"ok"}, set(got.values()))
        self.assertNotIn("CI file", got)


class TestScope(unittest.TestCase):
    def _repo(self, name, **changes):
        owner = name.split("/")[0]
        repo = {"full_name": name, "owner": {"login": owner}, "archived": False, "fork": False,
                "private": False}
        repo.update(changes)
        return repo

    def test_who_is_in_scope(self):
        for name, changes, plan, want in (
                ("psyberone/a", {}, "pro", True), ("psyberone/a", {"archived": True}, "pro", False),
                ("psyberone/a", {"fork": True}, "pro", False),
                ("psyberone/a", {"private": True}, "pro", True),
                ("psyberone/a", {"private": True}, "free", False),
                ("psyberone/a", {"private": True}, None, True),
                ("panopticon-scanner/ocrdb", {}, "free", True),
                ("panopticon-scanner/panopticon", {}, "free", False),
                ("The-Beamish-Society/x", {"private": True}, "team", True)):
            with self.subTest(name=name, changes=changes, plan=plan):
                self.assertEqual(want, audit.in_scope(self._repo(name, **changes), plan))


if __name__ == "__main__":
    unittest.main()
