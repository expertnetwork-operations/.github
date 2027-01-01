import email.message
import io
import json
import unittest
import urllib.error
from pathlib import Path

import check_template_targets as c

# Small fixed templates, so editing the real ones in .github/ISSUE_TEMPLATE never breaks these tests.
FIXTURES = Path(__file__).resolve().parent / "fixtures"

TYPES = [{"name": n, "is_enabled": True} for n in ("Bug", "Task", "Feature", "Epic", "Initiative")]


def fake_api(repo_labels, types=TYPES, own_templates=(), template_dir=".github/ISSUE_TEMPLATE"):
    def get(path):
        if path.startswith("/orgs/acme/issue-types"):
            return types
        if path.startswith("/orgs/acme/repos"):
            return [{"name": n, "archived": False} for n in repo_labels]
        repo = path.split("/")[3]
        if "/contents/" in path:
            folder = path.split("/contents/", 1)[1]
            return [{}] if repo in own_templates and folder == template_dir else None
        if "/labels" in path:
            return None if repo not in repo_labels else [{"name": n} for n in repo_labels[repo]]
        raise AssertionError(path)
    return get


class TemplateTargets(unittest.TestCase):
    def setUp(self):
        self.labels, self.types = c.read_templates(directory=FIXTURES)

    def test_templates_are_read(self):
        self.assertEqual(self.labels, {"needs-triage": ["bug.md", "feature.yml"]})
        self.assertEqual(self.types, {"Bug": ["bug.md"], "Feature": ["feature.yml"], "Initiative": ["initiative.yml"]})

    def test_live_templates_parse(self):
        labels, types = c.read_templates()
        self.assertTrue(types, "no template in .github/ISSUE_TEMPLATE sets an issue type")
        for found in (labels, types):
            for name, files in found.items():
                self.assertTrue(name.strip() and files, (name, files))

    def test_passes_when_everything_is_there(self):
        problems, no_access, _ = c.check("acme", self.labels, self.types,
                                         fake_api({"app": ["needs-triage", "bug"], "web": ["Needs-Triage"]}))
        self.assertEqual((problems, no_access), ([], []))

    def test_fails_for_a_repo_without_needs_triage(self):
        problems, _, _ = c.check("acme", self.labels, self.types, fake_api({"app": ["needs-triage"], "new": ["bug"]}))
        self.assertEqual(problems, ["new: no label 'needs-triage' (applied by bug.md, feature.yml)"])

    def test_fails_when_pointed_at_one_repo_without_needs_triage(self):
        problems, _, _ = c.check("acme", self.labels, self.types, fake_api({"new": []}), only_repos=["new"])
        self.assertEqual(len(problems), 1)

    def test_fails_for_a_missing_issue_type(self):
        problems, _, _ = c.check("acme", self.labels, self.types,
                                 fake_api({"app": ["needs-triage"]}, types=TYPES[:-1]))
        self.assertEqual(problems, ["organization acme has no issue type 'Initiative' (set by initiative.yml)"])

    def test_skips_repo_with_its_own_templates(self):
        problems, _, notes = c.check("acme", self.labels, self.types, fake_api({"own": []}, own_templates=("own",)))
        self.assertEqual(problems, [])
        self.assertIn("own: has its own issue templates, skipped", notes)

    def test_skips_repo_with_templates_in_docs(self):
        for folder in ("docs/ISSUE_TEMPLATE", "ISSUE_TEMPLATE"):
            problems, _, notes = c.check("acme", self.labels, self.types,
                                         fake_api({"own": []}, own_templates=("own",), template_dir=folder))
            self.assertEqual(problems, [], folder)
            self.assertIn("own: has its own issue templates, skipped", notes)

    def test_missing_access_is_recorded_not_failed(self):
        def get(path):
            raise c.NoAccess("403")
        problems, no_access, _ = c.check("acme", self.labels, self.types, get)
        self.assertEqual(problems, [])
        self.assertEqual(len(no_access), 2)

    def test_parses_block_and_quoted_labels(self):
        self.assertEqual(c.parse_template('name: x\nlabels:\n  - "a b"\n  - c\ntype: Bug\n', False), (["a b", "c"], "Bug"))
        self.assertEqual(c.parse_template("---\nlabels: x, 'y'\n---\nlabels: no\n", True), (["x", "y"], None))


def http_error(code, **headers):
    hdrs = email.message.Message()
    for key, value in headers.items():
        hdrs[key.replace("_", "-")] = value
    return urllib.error.HTTPError("https://api.github.com/x", code, "error", hdrs, io.BytesIO(b"{}"))


class FakeResponse(io.BytesIO):
    headers = {}


def fake_urlopen(*outcomes):
    """urlopen that raises or returns each outcome in turn; records the timeout of every call."""
    calls = []

    def urlopen(request, timeout=None):
        calls.append(timeout)
        outcome = outcomes[min(len(calls), len(outcomes)) - 1]
        if isinstance(outcome, BaseException):
            raise outcome
        return FakeResponse(json.dumps(outcome).encode())
    urlopen.calls = calls
    return urlopen


class GitHubGet(unittest.TestCase):
    def setUp(self):
        self.labels, self.types = c.read_templates()
        self.sleeps = []

    def get(self, urlopen):
        return lambda path: c.github_get(path, "token", urlopen=urlopen, sleep=self.sleeps.append)

    def test_rate_limit_is_not_missing_access(self):
        urlopen = fake_urlopen(http_error(403, x_ratelimit_remaining="0", x_ratelimit_reset="0"))
        problems, no_access, _ = c.check("acme", self.labels, self.types, self.get(urlopen))
        self.assertEqual(no_access, [])
        self.assertEqual(len(problems), 2)
        self.assertIn("rate limited (403)", problems[0])
        self.assertEqual(len(urlopen.calls), 2 * c.ATTEMPTS)
        self.assertEqual(len(self.sleeps), 2 * (c.ATTEMPTS - 1))

    def test_rate_limit_is_retried_then_succeeds(self):
        urlopen = fake_urlopen(http_error(429, retry_after="5"), [{"name": "a"}])
        self.assertEqual(self.get(urlopen)("/x"), [{"name": "a"}])
        self.assertEqual(self.sleeps, [5.0])

    def test_plain_403_is_still_missing_access(self):
        with self.assertRaises(c.NoAccess):
            self.get(fake_urlopen(http_error(403, x_ratelimit_remaining="4999")))("/x")

    def test_server_error_is_a_problem(self):
        problems, no_access, _ = c.check("acme", self.labels, self.types, self.get(fake_urlopen(http_error(502))),
                                         only_repos=["app"])
        self.assertEqual(no_access, [])
        self.assertTrue(problems and all("GitHub error 502" in p for p in problems))

    def test_requests_have_a_timeout_and_a_hang_is_a_problem(self):
        urlopen = fake_urlopen(TimeoutError("timed out"))
        with self.assertRaises(c.GitHubError):
            self.get(urlopen)("/x")
        self.assertEqual(urlopen.calls, [c.TIMEOUT] * c.ATTEMPTS)


if __name__ == "__main__":
    unittest.main()
