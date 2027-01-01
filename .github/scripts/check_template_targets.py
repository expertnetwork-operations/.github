#!/usr/bin/env python3
"""Check that every repository still has the labels, and the organization the issue types, the templates apply.

GitHub silently drops a label a repository does not have and an issue type the organization does not have, so an
issue filed from a template arrives unlabelled or untyped with no error. This script reads the default templates in
.github/ISSUE_TEMPLATE, then asks the GitHub API:

  * for each organization repository that uses these defaults (not archived, no ISSUE_TEMPLATE folder of its own in .github/, the root or docs/),
    whether it has every label a template applies;
  * whether the organization has every issue type a template sets.

It exits 1 when something is missing, 0 when everything is there, and 0 with a warning when the token cannot read
what it needs (the missing access is printed and written to the job summary, so nobody mistakes it for a pass).
A rate limit (403 or 429 with x-ratelimit-remaining: 0 or retry-after), a 5xx or a request that times out is retried
with back-off and then reported as a problem (exit 1), never as missing access.

Environment: GH_TOKEN (an organization App token; GITHUB_TOKEN cannot list or read other repositories),
ORG (default: the owner of GITHUB_REPOSITORY), REPOS (optional, space or comma separated: check only these).
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "ISSUE_TEMPLATE"
TIMEOUT = 20  # seconds for one request
ATTEMPTS = 3  # tries for a rate-limited, 5xx or timed-out request
MAX_WAIT = 60  # longest back-off between tries, in seconds
# Where GitHub looks for a repository's own issue templates; one there replaces these defaults.
OWN_TEMPLATE_DIRS = (".github/ISSUE_TEMPLATE", "ISSUE_TEMPLATE", "docs/ISSUE_TEMPLATE")


class NoAccess(Exception):
    """The token may not read this resource."""


class GitHubError(Exception):
    """GitHub rate-limited, failed (5xx) or did not answer, even after retries: the check could not run."""


def _rate_limited(error):
    """True when an HTTPError is GitHub's primary or secondary rate limit rather than missing access."""
    if error.code not in (403, 429):
        return False
    headers = error.headers or {}
    return (error.code == 429 or headers.get("x-ratelimit-remaining") == "0"
            or headers.get("retry-after") is not None)


def _wait(error, attempt):
    """Seconds to wait before the next try: retry-after, else until x-ratelimit-reset, else exponential."""
    headers = getattr(error, "headers", None) or {}
    try:
        if headers.get("retry-after") is not None:
            return min(max(float(headers["retry-after"]), 0), MAX_WAIT)
        if headers.get("x-ratelimit-reset") is not None:
            return min(max(float(headers["x-ratelimit-reset"]) - time.time(), 1), MAX_WAIT)
    except ValueError:
        pass
    return min(2 ** attempt, MAX_WAIT)


def _scalar(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value.strip()


def _list(value):
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    return [_scalar(v) for v in value.split(",") if _scalar(v)]


def parse_template(text, is_markdown):
    """Return (labels, type) from a template's top-level keys (a Markdown template's front matter)."""
    lines = text.splitlines()
    if is_markdown:
        if not lines or lines[0].strip() != "---":
            return [], None
        end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), len(lines))
        lines = lines[1:end]
    labels, issue_type = [], None
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^(labels|type):\s*(.*?)\s*(#.*)?$", line)
        if m:
            key, value = m.group(1), m.group(2)
            if key == "type":
                issue_type = _scalar(value) or None
            elif value:
                labels = _list(value)
            else:  # block list on the following indented "- x" lines
                labels = []
                while i + 1 < len(lines) and re.match(r"^\s+-\s*", lines[i + 1]):
                    i += 1
                    labels.append(_scalar(re.sub(r"^\s+-\s*", "", lines[i])))
        i += 1
    return labels, issue_type


def read_templates(directory=TEMPLATE_DIR):
    """Return {label: [template files]} and {issue type: [template files]} for the templates in directory."""
    labels, types = {}, {}
    for path in sorted(directory.iterdir()):
        if path.name == "config.yml" or path.suffix not in (".md", ".yml", ".yaml"):
            continue
        found_labels, found_type = parse_template(path.read_text(encoding="utf-8"), path.suffix == ".md")
        for label in found_labels:
            labels.setdefault(label, []).append(path.name)
        if found_type:
            types.setdefault(found_type, []).append(path.name)
    return labels, types


def github_get(path, token, urlopen=urllib.request.urlopen, sleep=time.sleep):
    """GET every page of an API path; raise NoAccess on 401/403, return None on 404.

    A rate limit, a 5xx or a timeout is retried ATTEMPTS times with back-off, then raises GitHubError."""
    url = path if path.startswith("http") else f"{API}{path}"
    results = []
    while url:
        request = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "check-template-targets",
        })
        for attempt in range(ATTEMPTS):
            try:
                with urlopen(request, timeout=TIMEOUT) as response:
                    body = json.load(response)
                    link = response.headers.get("Link", "")
                break
            except urllib.error.HTTPError as error:
                if _rate_limited(error):
                    failure = f"rate limited ({error.code}) on {path}"
                elif error.code >= 500:
                    failure = f"GitHub error {error.code} on {path}"
                elif error.code in (401, 403):
                    raise NoAccess(f"{error.code} on {path}") from None
                elif error.code == 404:
                    return None
                else:
                    raise GitHubError(f"unexpected {error.code} on {path}") from None
                last = error
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                failure = f"no answer on {path} ({getattr(error, 'reason', error)})"
                last = error
            if attempt + 1 < ATTEMPTS:
                sleep(_wait(last, attempt))
        else:
            raise GitHubError(f"{failure}, after {ATTEMPTS} tries")
        if not isinstance(body, list):
            return body
        results.extend(body)
        m = re.search(r'<([^>]+)>;\s*rel="next"', link)
        url = m.group(1) if m else None
    return results


def check(org, wanted_labels, wanted_types, get, only_repos=None):
    """Return (problems, no_access, notes). get(path) is github_get bound to a token."""
    problems, no_access, notes = [], [], []

    try:
        org_types = get(f"/orgs/{org}/issue-types")
    except NoAccess as error:
        org_types = None
        no_access.append(f"organization issue types ({error})")
    except GitHubError as error:
        org_types = None
        problems.append(f"organization issue types not checked: {error}")
    if org_types is not None:
        have = {t["name"] for t in org_types if t.get("is_enabled", True)}
        for issue_type, files in sorted(wanted_types.items()):
            if issue_type not in have:
                problems.append(f"organization {org} has no issue type '{issue_type}' (set by {', '.join(files)})")

    if only_repos:
        repos = [{"name": name, "archived": False} for name in only_repos]
    else:
        try:
            repos = get(f"/orgs/{org}/repos?per_page=100&type=all") or []
        except NoAccess as error:
            repos = []
            no_access.append(f"organization repository list ({error})")
        except GitHubError as error:
            repos = []
            problems.append(f"organization repository list not checked: {error}")

    for repo in sorted(repos, key=lambda r: r["name"]):
        name = repo["name"]
        if repo.get("archived"):
            notes.append(f"{name}: archived, skipped")
            continue
        quoted = urllib.parse.quote(name)
        try:
            if name != ".github" and any(
                get(f"/repos/{org}/{quoted}/contents/{folder}") is not None for folder in OWN_TEMPLATE_DIRS
            ):
                notes.append(f"{name}: has its own issue templates, skipped")
                continue
            labels = get(f"/repos/{org}/{quoted}/labels?per_page=100")
        except NoAccess as error:
            no_access.append(f"{name} ({error})")
            continue
        except GitHubError as error:
            problems.append(f"{name}: not checked: {error}")
            continue
        if labels is None:
            problems.append(f"{name}: repository not found")
            continue
        have = {label["name"].lower() for label in labels}
        for label, files in sorted(wanted_labels.items()):
            if label.lower() not in have:
                problems.append(f"{name}: no label '{label}' (applied by {', '.join(files)})")
        notes.append(f"{name}: checked")
    return problems, no_access, notes


def main():
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    org = os.environ.get("ORG") or os.environ.get("GITHUB_REPOSITORY", "/").split("/")[0]
    only = [r for r in re.split(r"[\s,]+", os.environ.get("REPOS", "")) if r]
    if not token or not org:
        print("GH_TOKEN and ORG (or GITHUB_REPOSITORY) are required", file=sys.stderr)
        return 2

    wanted_labels, wanted_types = read_templates()
    print(f"Labels the templates apply: {sorted(wanted_labels) or 'none'}")
    print(f"Issue types the templates set: {sorted(wanted_types) or 'none'}")

    problems, no_access, notes = check(org, wanted_labels, wanted_types,
                                       lambda path: github_get(path, token), only)
    for note in notes:
        print(note)
    for item in no_access:
        print(f"::warning::Missing access, not checked: {item}")
    for problem in problems:
        print(f"::error::{problem}")

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as out:
            out.write("## Labels and issue types the templates rely on\n\n")
            out.write("".join(f"- Missing: {p}\n" for p in problems))
            out.write("".join(f"- Not checked (missing access): {a}\n" for a in no_access))
            if not problems and not no_access:
                out.write("Every repository has the labels and the organization has the issue types.\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
