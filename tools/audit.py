"""Report how each repository's GitHub settings and files compare with the standard.

It only reads. It asks GitHub, through the `gh` sign-in in use, for the repositories of
the three accounts, so a new one shows up by itself. What the sign-in may not see is
reported as "could not see", never as fine.
"""

import base64
import json
import re
import subprocess

import yaml

from ci import plan as checks_plan

SOCIETY = "The-Beamish-Society"
SOURCE = SOCIETY + "/.github"
OWNERS = (SOCIETY, "psyberone", "panopticon-scanner")
#: This account keeps its own, stricter rules; one repository of it follows the standard.
ONLY = {"panopticon-scanner": ("ocrdb",)}
SETTINGS_ONLY = (SOCIETY + "/bursarbuddy",)

REQUIRED = "check / required"
GITHUB_ACTIONS = 15368
UNSEEN = "could not see"
OK = "ok"
OWN = "./.github/workflows/check.yml"
PINNED = re.compile(re.escape(SOURCE) + r"/\.github/workflows/check\.yml@([0-9a-f]{40})")


def in_scope(repo, plan):
    """`plan` is the owner's GitHub plan, or None when it could not be seen."""
    owner, name = repo["full_name"].split("/")
    if repo["archived"] or repo["fork"]:
        return False
    if owner in ONLY and name not in ONLY[owner]:
        return False
    return not (repo["private"] and plan == "free")


def _said(value, problem):
    return UNSEEN if value is None else OK if value else "missing: " + problem


def ci_problem(text, is_source=False):
    """What is unexpected in a repository's CI file, or None. The source repository
    calls its own copy of the workflow."""
    try:
        document = yaml.load(text, Loader=yaml.BaseLoader)
    except yaml.YAMLError:
        return "the file cannot be read"
    if not isinstance(document, dict) or set(document) != {"name", "on", "permissions", "jobs"}:
        return "more or less than the expected parts"
    if document["on"] != {"pull_request": "", "push": {"branches": ["main"]}}:
        return "it does not run on every pull request and on main"
    if document["permissions"] != {"contents": "read"}:
        return "its permissions are not read-only"
    jobs = document["jobs"]
    if not isinstance(jobs, dict) or set(jobs) != {"check"} or not isinstance(jobs["check"], dict):
        return "it has a job besides check"
    if not set(jobs["check"]) <= {"uses", "with"}:
        return "its job does more than call the shared workflow"
    inputs = jobs["check"].get("with")
    if not isinstance(inputs, dict) or "checks" not in inputs or not set(inputs) <= {
            "checks", "python", "node", "timeout-minutes"}:
        return "its job gives something unexpected to the shared workflow"
    used = str(jobs["check"].get("uses"))
    if not (used == OWN if is_source else PINNED.fullmatch(used)):
        return "it does not call the shared workflow at a full commit"
    try:
        words = {job["check"] for job in checks_plan.build(
            str(inputs["checks"]), str(inputs.get("python", "[]")))}
    except ValueError as problem:
        return "its list would be refused: %s" % problem
    return "it runs deep instead of the ordinary checks" if words == {checks_plan.ALONE} else None


def deep_problem(text):
    """What is wrong with a repository's `deep.yml`, or None. Its one job is called
    `deep`: called `check`, it would report `check / required` for checks it never ran."""
    try:
        document = yaml.load(text, Loader=yaml.BaseLoader)
    except yaml.YAMLError:
        return "the file cannot be read"
    jobs = document.get("jobs") if isinstance(document, dict) else None
    if not isinstance(jobs, dict) or set(jobs) != {"deep"} or not isinstance(jobs["deep"], dict) \
            or "name" in jobs["deep"]:
        return "its one job must be called deep, with no other name"
    return None


def _rules(facts, with_check):
    rules = facts["rules"]
    if rules is None:
        return [("rule on main", UNSEEN)]
    kinds = {rule["type"] for rule in rules}
    missing = [said for kind, said in (("pull_request", "pull requests only"),
                                       ("non_fast_forward", "no force push"),
                                       ("deletion", "no deletion")) if kind not in kinds]
    if with_check:
        required = [check for rule in rules if rule["type"] == "required_status_checks"
                    for check in rule["parameters"]["required_status_checks"]]
        if not any(check.get("context") == REQUIRED
                   and check.get("integration_id") == GITHUB_ACTIONS for check in required):
            missing.append("%s from GitHub Actions" % REQUIRED)
    lines = [("rule on main", "missing: " + ", ".join(missing) if missing else OK)]
    bypass = facts["bypass"]
    lists = [(bypass or {}).get(number) for number in {rule["ruleset_id"] for rule in rules}]
    if any(lists):
        lines.append(("nobody exempt", "missing: someone may go around the rule"))
    elif rules:
        lines.append(("nobody exempt", UNSEEN if None in lists else OK))
    return lines


def judge(facts):
    """Pairs of a setting and `ok`, `missing: ...`, `could not see` or a note."""
    settings_only = facts.get("settings_only", False)
    lines = _rules(facts, with_check=not settings_only)
    lines.append(("merged branches deleted", _said(facts["delete_branch"], "turned off")))
    if settings_only:
        return lines
    text = facts["ci"]
    problem = ci_problem(text, facts["name"] == SOURCE) if text else None
    lines.append(("CI file", UNSEEN if text is None else
                  "missing: " + (problem or "no ci.yml") if problem or not text else OK))
    pin = PINNED.search(text or "")
    if pin:
        newest = facts["newest"]
        lines.append(("CI version", UNSEEN if newest is None else
                      OK if pin.group(1) == newest else "a newer one is out"))
    lines += [
        ("Makefile", _said(facts["makefile"], "no Makefile")),
        ("README", _said(facts["readme"], "no README")),
        ("security page", OK if facts["inherits_pages"] else
         _said(facts["security"], "no SECURITY.md")),
        ("AGENTS.md", _said(facts["agents"], "no AGENTS.md")),
        ("read-only token", _said(None if facts["token"] is None else facts["token"] == "read",
                                  "workflows may write by default")),
        ("pinned Actions", _said(facts["pinned_actions"], "not required")),
        ("dependency alerts", _said(facts["alerts"], "turned off")),
    ]
    if facts["public"]:
        lines += [("license", _said(facts["license"], "no LICENSE")),
                  ("secret scanning", _said(facts["secret_scanning"], "turned off")),
                  ("push protection", _said(facts["push_protection"], "turned off")),
                  ("private reports", _said(facts["private_reports"], "turned off"))]
    deep = facts["deep_file"]
    if deep is None:
        lines.append(("deep file", UNSEEN))
    elif deep:
        problem = deep_problem(deep)
        lines += [("deep file", "missing: " + problem if problem else OK),
                  ("last deep run", facts["deep"] or UNSEEN)]
    return lines


# --- Reading GitHub. Every request is a GET. ---------------------------------------


def get(path):
    """(answer, status). The answer is None unless GitHub said yes; "" is an empty yes."""
    done = subprocess.run(["gh", "api", "--method", "GET", path],
                          capture_output=True, text=True, check=False)
    if done.returncode == 0:
        try:
            return (json.loads(done.stdout) if done.stdout.strip() else ""), 200
        except ValueError:
            return None, 0
    status = re.search(r"HTTP (\d{3})", done.stderr)
    return None, int(status.group(1)) if status else 0


def _file(name, *paths):
    for path in paths:
        answer, status = get("repos/%s/contents/%s" % (name, path))
        if answer:
            return base64.b64decode(answer.get("content", "")).decode("utf-8", "replace") or " "
        if status != 404:
            return None
    return ""


def _switch(answer, key):
    part = (answer.get("security_and_analysis") or {}).get(key)
    return None if part is None else part.get("status") == "enabled"


def read(repo, newest):
    name, branch = repo["full_name"], repo["default_branch"]
    detail = get("repos/%s" % name)[0] or {}
    rules = get("repos/%s/rules/branches/%s?per_page=100" % (name, branch))[0]
    bypass = {}
    for number in {rule["ruleset_id"] for rule in rules or []}:
        rule = get("repos/%s/rulesets/%s" % (name, number))[0] or {}
        bypass[number] = rule.get("bypass_actors")
    token = get("repos/%s/actions/permissions/workflow" % name)[0] or {}
    actions = get("repos/%s/actions/permissions" % name)[0] or {}
    alerts, status = get("repos/%s/vulnerability-alerts" % name)
    administers = (detail.get("permissions") or {}).get("admin")
    reports = get("repos/%s/private-vulnerability-reporting" % name)[0] or {}
    deep = _file(name, ".github/workflows/deep.yml")
    runs = get("repos/%s/actions/workflows/deep.yml/runs?status=completed&per_page=1" % name)[0] \
        if deep else None
    last = (runs or {}).get("workflow_runs") or []
    return {
        "name": name, "public": not repo["private"], "newest": newest,
        "inherits_pages": name.startswith(SOCIETY + "/"), "settings_only": name in SETTINGS_ONLY,
        "rules": rules, "bypass": bypass, "token": token.get("default_workflow_permissions"),
        "pinned_actions": actions.get("sha_pinning_required"),
        # GitHub answers 404 both for "off" and for "you may not ask".
        "alerts": True if alerts is not None else False if status == 404 and administers else None,
        "secret_scanning": _switch(detail, "secret_scanning"),
        "push_protection": _switch(detail, "secret_scanning_push_protection"),
        "private_reports": reports.get("enabled"),
        "delete_branch": detail.get("delete_branch_on_merge"),
        "ci": _file(name, ".github/workflows/ci.yml"), "makefile": _file(name, "Makefile"),
        "readme": _file(name, "README.md", "README"),
        "license": _file(name, "LICENSE", "LICENSE.md"),
        "security": _file(name, "SECURITY.md", ".github/SECURITY.md", "docs/SECURITY.md"),
        "agents": _file(name, "AGENTS.md"),
        "deep_file": deep,
        "deep": "%s, %s" % (last[0]["created_at"][:10], last[0]["conclusion"]) if last else None}


def _repositories(owner, login):
    """Every repository of `owner` the sign-in can see, or None."""
    path = ("user/repos?affiliation=owner" if owner == login
            else "orgs/%s/repos?type=all" % owner)
    found, page = [], 1
    while True:
        answer, status = get("%s&per_page=100&page=%d" % (path, page))
        if status == 404 and path.startswith("orgs/"):
            path = "users/%s/repos?type=owner" % owner
            continue
        if not isinstance(answer, list):
            return None
        found += answer
        if len(answer) < 100:
            return found
        page += 1


def _sees_all(owner, login):
    """Whether the sign-in would be shown every private repository of `owner`."""
    if owner == login:
        return True
    return (get("user/memberships/orgs/%s" % owner)[0] or {}).get("role") == "admin"


def _newest():
    release = get("repos/%s/releases/latest" % SOURCE)[0]
    commit = get("repos/%s/commits/%s" % (SOURCE, release["tag_name"]))[0] if release else None
    return commit["sha"] if commit else None


def main():
    user = get("user")[0]
    if not user:
        print("Sign in first: gh auth login")
        return 1
    print("Signed in as %s. Nothing is changed by this report.\n" % user["login"])
    newest, unread = _newest(), []
    for owner in OWNERS:
        account = user if owner == user["login"] else get("orgs/%s" % owner)[0] or {}
        plan = (account.get("plan") or {}).get("name")
        repositories = _repositories(owner, user["login"])
        if repositories is None:
            unread.append(owner)
            continue
        for repo in sorted(repositories, key=lambda repo: repo["full_name"].lower()):
            if not in_scope(repo, plan):
                continue
            lines = judge(read(repo, newest))
            wrong = [line for line in lines if line[1] != OK]
            print("%s: %s" % (repo["full_name"],
                              "ok" if not wrong else "%d of %d ok" % (len(lines) - len(wrong),
                                                                      len(lines))))
            for setting, said in wrong:
                print("    %-24s %s" % (setting, said))
        if owner in ONLY:
            seen = {repo["full_name"] for repo in repositories}
            for name in ONLY[owner]:
                if "%s/%s" % (owner, name) not in seen:
                    print("%s/%s: %s" % (owner, name, UNSEEN))
        elif not _sees_all(owner, user["login"]):
            print("%s: it may have private repositories this sign-in %s" % (owner, UNSEEN))
    for owner in unread:
        print("%s: %s its repositories" % (owner, UNSEEN))
    return 1 if unread else 0


if __name__ == "__main__":
    raise SystemExit(main())
