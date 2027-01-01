#!/usr/bin/env python3
"""Check the organization's issue templates and links.

GitHub gives no error when an issue form is invalid: the form silently disappears from the
issue chooser in every repository that uses these defaults, and a bad config.yml drops the
contact links. This script fails loudly instead.

  python3 .github/scripts/check-templates.py            # templates and links
  python3 .github/scripts/check-templates.py --no-links # templates only (offline)
  python3 .github/scripts/check-templates.py --no-links --templates DIR  # check another folder

Exit status 0 when everything passes, 1 when anything is wrong.
"""
import glob
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TEMPLATE_DIR = os.path.join(ROOT, ".github", "ISSUE_TEMPLATE")
ISSUE_TYPES = {"Task", "Bug", "Feature", "Initiative", "Epic"}
FORM_ITEM_TYPES = {"markdown", "textarea", "input", "dropdown", "checkboxes"}
# Fixed files, plus every issue template and the pull request template (link_files()): a dead
# link in a template reaches every new issue and pull request in the organization.
LINK_FILES = ["README.md", "SECURITY.md", "profile/README.md", ".github/pull_request_template.md"]
# github.com links are checked only where they are public: the organization page and this
# repository. Everything else in the organization (and its sibling) is private and 404s.
PUBLIC_GITHUB = re.compile(r"^https://github\.com/expertnetwork-operations(/\.github(/.*)?)?/?$")

# The Initiative form's "Target quarter" dropdown: the current UTC quarter first, then the
# following quarters in order, QUARTERS_OFFERED in all, then "Later". The weekly scheduled CI
# run fails on the first Monday of a new quarter until someone refreshes the list.
QUARTER_FIELD_ID = "quarter"
QUARTERS_OFFERED = 8
QUARTER_RE = re.compile(r"(\d{4}) Q([1-4])")

errors = []


def err(path, msg):
    errors.append(f"{os.path.relpath(path, ROOT)}: {msg}")


def check_type(path, value):
    if value is not None and value not in ISSUE_TYPES:
        err(path, f'type "{value}" is not an organization issue type ({", ".join(sorted(ISSUE_TYPES))})')


def quarter_label(year, q):
    return f"{year} Q{q}"


def expected_quarters(today):
    year, q = today.year, (today.month - 1) // 3 + 1
    labels = []
    for _ in range(QUARTERS_OFFERED):
        labels.append(quarter_label(year, q))
        year, q = (year + 1, 1) if q == 4 else (year, q + 1)
    return labels + ["Later"]


def check_quarter_options(path, where, options, today):
    options = [str(o) for o in options]
    expected = expected_quarters(today)
    if options == expected:
        return
    if not options or options[-1] != "Later":
        err(path, f'{where} (Target quarter) must end with "Later"')
    quarters = options[:-1] if options and options[-1] == "Later" else options
    bad = [o for o in quarters if not QUARTER_RE.fullmatch(o)]
    if bad:
        err(path, f'{where} (Target quarter) has options that are not "YYYY Qn": {", ".join(bad)}')
        return
    if quarters and quarters[0] != expected[0]:
        err(path, f'{where} (Target quarter) starts at {quarters[0]}, but the current UTC quarter is '
                  f'{expected[0]}: drop the quarters that have ended and add new ones at the end')
    for a, b in zip(quarters, quarters[1:]):
        y, q = map(int, QUARTER_RE.fullmatch(a).groups())
        nxt = quarter_label(y + 1, 1) if q == 4 else quarter_label(y, q + 1)
        if b != nxt:
            err(path, f'{where} (Target quarter) goes from {a} to {b}; quarters must be consecutive')
            break
    if len(quarters) != QUARTERS_OFFERED:
        err(path, f'{where} (Target quarter) offers {len(quarters)} quarters, not {QUARTERS_OFFERED}, '
                  f'before "Later"')


def check_options(path, where, kind, options):
    """GitHub drops the whole form when options break these rules."""
    if not isinstance(options, list) or not options:
        err(path, f'{where} ({kind}) has no "attributes.options" list')
        return
    seen = set()
    for j, opt in enumerate(options):
        at = f"{where} ({kind}) options[{j}]"
        if kind == "checkboxes":
            if not isinstance(opt, dict) or not isinstance(opt.get("label"), str) or not opt["label"].strip():
                err(path, f'{at} must be a mapping with a "label" (- label: ...), not {opt!r}')
                continue
            if "required" in opt and not isinstance(opt["required"], bool):
                err(path, f'{at} "required" must be true or false')
        else:
            if not isinstance(opt, str) or not opt.strip():
                err(path, f"{at} must be a non-empty string, not {opt!r}")
                continue
            if opt in seen:
                err(path, f'{at} "{opt}" is listed twice (dropdown options must be unique)')
            seen.add(opt)


def check_form(path, today=None):
    if today is None:
        today = datetime.now(timezone.utc).date()
    try:
        with open(path, encoding="utf-8") as f:
            doc = yaml.safe_load(f)
    except yaml.YAMLError as e:
        err(path, f"YAML does not parse: {e}")
        return
    if not isinstance(doc, dict):
        err(path, "is not a YAML mapping")
        return
    for key in ("name", "description"):
        if not isinstance(doc.get(key), str) or not doc[key].strip():
            err(path, f'missing or empty "{key}"')
    check_type(path, doc.get("type"))
    labels = doc.get("labels")
    if labels is not None and not isinstance(labels, str) and not (
            isinstance(labels, list) and all(isinstance(x, str) and x.strip() for x in labels)):
        err(path, '"labels" must be a string or a list of strings')
    body = doc.get("body")
    if not isinstance(body, list) or not body:
        err(path, 'missing or empty "body"')
        return
    ids = set()
    has_input = False
    for i, item in enumerate(body):
        where = f"body[{i}]"
        if not isinstance(item, dict):
            err(path, f"{where} is not a mapping")
            continue
        kind = item.get("type")
        if kind not in FORM_ITEM_TYPES:
            err(path, f'{where} has type "{kind}", not one of {", ".join(sorted(FORM_ITEM_TYPES))}')
            continue
        attrs = item.get("attributes")
        if not isinstance(attrs, dict):
            err(path, f'{where} has no "attributes"')
            attrs = {}
        if kind == "markdown":
            if not attrs.get("value"):
                err(path, f'{where} (markdown) has no "attributes.value"')
        else:
            has_input = True
            if not attrs.get("label"):
                err(path, f'{where} ({kind}) has no "attributes.label"')
            if kind in ("dropdown", "checkboxes"):
                check_options(path, where, kind, attrs.get("options"))
                opts = attrs.get("options")
                if kind == "dropdown" and item.get("id") == QUARTER_FIELD_ID and isinstance(opts, list) and opts:
                    check_quarter_options(path, where, opts, today)
        item_id = item.get("id")
        if item_id is not None:
            if not re.fullmatch(r"[A-Za-z0-9_-]+", str(item_id)):
                err(path, f'{where} id "{item_id}" may only use letters, digits, "-" and "_"')
            if item_id in ids:
                err(path, f'{where} id "{item_id}" is used twice')
            ids.add(item_id)
    if not has_input:
        err(path, "body has no field a person can fill in (only markdown)")


def check_markdown(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if not m:
        err(path, "has no front matter (--- name/about ---)")
        return
    try:
        meta = yaml.safe_load(m.group(1))
    except yaml.YAMLError as e:
        err(path, f"front matter does not parse: {e}")
        return
    if not isinstance(meta, dict):
        err(path, "front matter is not a mapping")
        return
    for key in ("name", "about"):
        if not isinstance(meta.get(key), str) or not meta[key].strip():
            err(path, f'front matter is missing "{key}"')
    check_type(path, meta.get("type"))


def check_config(path):
    try:
        with open(path, encoding="utf-8") as f:
            doc = yaml.safe_load(f)
    except yaml.YAMLError as e:
        err(path, f"YAML does not parse: {e}")
        return
    if not isinstance(doc, dict):
        err(path, "is not a YAML mapping")
        return
    if "blank_issues_enabled" in doc and not isinstance(doc["blank_issues_enabled"], bool):
        err(path, '"blank_issues_enabled" must be true or false')
    links = doc.get("contact_links", [])
    if not isinstance(links, list):
        err(path, '"contact_links" must be a list')
        return
    for i, link in enumerate(links):
        if not isinstance(link, dict):
            err(path, f"contact_links[{i}] is not a mapping")
            continue
        for key in ("name", "url", "about"):
            if not isinstance(link.get(key), str) or not link[key].strip():
                err(path, f'contact_links[{i}] is missing "{key}"')
        if isinstance(link.get("url"), str) and not link["url"].startswith(("https://", "http://", "mailto:")):
            err(path, f'contact_links[{i}] url "{link["url"]}" is not a full URL')


def check_templates(template_dir=TEMPLATE_DIR):
    files = sorted(glob.glob(os.path.join(template_dir, "*")))
    if not files:
        err(template_dir, "no issue templates found")
    for path in files:
        name = os.path.basename(path)
        if name in ("config.yml", "config.yaml"):
            check_config(path)
        elif name.endswith((".yml", ".yaml")):
            check_form(path)
        elif name.endswith(".md"):
            check_markdown(path)
        else:
            err(path, "is neither a form (.yml), a Markdown template (.md) nor config.yml")
    return files


URL_RE = re.compile(r"https?://[^\s<>()\"'`\]\[]+")


def link_files():
    templates = sorted(glob.glob(os.path.join(TEMPLATE_DIR, "*")))
    return LINK_FILES + [os.path.relpath(p, ROOT) for p in templates if os.path.isfile(p)]


def collect_links():
    """Map each URL to every file it appears in, in link_files() order."""
    urls = {}
    for rel in link_files():
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            err(path, "is missing")
            continue
        with open(path, encoding="utf-8") as f:
            for url in URL_RE.findall(f.read()):
                url = url.rstrip(".,;:*_")
                sources = urls.setdefault(url, [])
                if rel not in sources:
                    sources.append(rel)
    return urls


def fetch(url):
    """Return the final HTTP status, following redirects; GET with a browser-like agent."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; link-check)"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:  # DNS, TLS, timeout
        return f"{type(e).__name__}: {e}"


def check_links():
    urls = collect_links()
    checked = 0
    for url, sources in sorted(urls.items()):
        where = ", ".join(sources)
        if url.startswith("https://github.com/") and not PUBLIC_GITHUB.match(url.split("#")[0]):
            print(f"skip  {url} (private github.com)  in {where}")
            continue
        status = None
        for attempt in range(3):
            status = fetch(url)
            if isinstance(status, int) and (200 <= status < 300 or 400 <= status < 500 and status != 429):
                break
            time.sleep(2 * (attempt + 1))
        checked += 1
        ok = isinstance(status, int) and 200 <= status < 300
        print(f"{'ok  ' if ok else 'FAIL'}  {status}  {url}  in {where}")
        if not ok:
            errors.append(f"{where}: link {url} answered {status}")
    return checked


def main():
    template_dir = TEMPLATE_DIR
    if "--templates" in sys.argv:
        template_dir = os.path.abspath(sys.argv[sys.argv.index("--templates") + 1])
    files = check_templates(template_dir)
    print(f"checked {len(files)} issue template files")
    if "--no-links" not in sys.argv:
        print(f"checked {check_links()} links")
    if errors:
        print("\nFAILED:")
        for e in errors:
            print(f"  {e}")
            if os.environ.get("GITHUB_ACTIONS"):
                print(f"::error::{e}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
