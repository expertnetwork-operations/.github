# Moraph — Expert network operations — organization profile and GitHub defaults

Organization profile for Moraph — Expert network operations, with default issue templates and pull request template for every [expertnetwork-operations](https://github.com/expertnetwork-operations) repository without its own.

## Overview

The special `.github` repository of the [expertnetwork-operations](https://github.com/expertnetwork-operations) organization. GitHub reads it in two ways:

- `profile/README.md` is shown on the organization's page at https://github.com/expertnetwork-operations. Edit it to change that page.
- Files under `.github/` and `SECURITY.md` are the **defaults** for every repository in the organization that has no files of its own: issue templates, the pull request template and the security policy.

## Features

- Organization profile (`profile/README.md`).
- Default issue templates, each setting an organization issue type (Initiative > Epic > Feature / Task / Bug):
  - **Bug** (type Bug), **Work item** and **Decision needed** (type Task): Markdown templates.
  - **Feature request** (type Feature), **Epic** and **Initiative**: issue forms (YAML).
- Issue chooser links (`config.yml`): Report a security vulnerability (https://trust.moraph.com/vulnerability-reporting); Moraph website (https://www.moraph.com). Blank issues are allowed.
- Default pull request template (`.github/pull_request_template.md`).
- Organization security policy (`SECURITY.md`), the default for every repository without its own.

## Tech stack

Markdown, Markdown issue templates and GitHub issue-form YAML, and one GitHub Actions workflow (`ci.yml`) with two Python checks.

The template-targets check: GitHub silently drops a label a repository lacks or an issue type the organization lacks, so it fails when a repository using these defaults has no `needs-triage` label or the organization is missing Bug, Task, Feature, Epic or Initiative. It reads other repositories with the organization App (variable `ORG_APP_ID`, secret `ORG_APP_PRIVATE_KEY`); without them it passes with a missing-access warning. Run one repository by hand: Actions, CI, Run workflow, `repos`.

The templates-and-links check runs `.github/scripts/check-templates.py` (Python 3 and PyYAML). GitHub gives no error for a broken issue form: it just disappears from the issue chooser. The check fails instead when a form does not parse, lacks `name`, `description` or a non-empty `body`, has a field without a label or a repeated `id`, or sets a `type` other than Task, Bug, Feature, Initiative or Epic; when the Initiative form's Target quarter list does not start at the current UTC quarter, skips a quarter, offers other than eight quarters or does not end with Later (so the weekly Monday run fails on the first Monday of a new quarter until the list is refreshed); when a Markdown template lacks `name`/`about` front matter; when `config.yml` is malformed; or when an external link in `README.md`, `SECURITY.md`, `profile/README.md`, any file in `.github/ISSUE_TEMPLATE` or `.github/pull_request_template.md` does not answer 2xx (private github.com links are skipped). Each link line names every file the link appears in. Run it locally with `python3 .github/scripts/check-templates.py` (add `--no-links` to skip the network).

## Repository structure

```
profile/README.md                           the organization profile shown on github.com/expertnetwork-operations
.github/ISSUE_TEMPLATE/bug.md               Bug template (type Bug) [synced]
.github/ISSUE_TEMPLATE/config.yml           issue chooser: blank issues allowed; contact links
.github/ISSUE_TEMPLATE/decision-needed.md   Decision needed template (type Task) [synced]
.github/ISSUE_TEMPLATE/epic.yml             Epic form (type Epic)
.github/ISSUE_TEMPLATE/feature.yml          Feature request form (type Feature)
.github/ISSUE_TEMPLATE/initiative.yml       Initiative form (type Initiative)
.github/ISSUE_TEMPLATE/work-item.md         Work item template (type Task) [synced]
.github/pull_request_template.md            default pull request template [synced]
.github/scripts/check-templates.py          checks issue forms, Markdown templates, config.yml and external links (templates included)
.github/scripts/check_template_targets.py   checks every repository has the labels, and the org the issue types, the templates use
.github/workflows/ci.yml                    CI: runs both checks on every push and weekly
README.md                                   this file
SECURITY.md                                 organization security policy (the default for every repository)
```

### Files kept in step by Moraph Factory

The four files marked `[synced]` are written by `scripts/org-templates.mjs` in `moraph-com/factory`:

- `.github/ISSUE_TEMPLATE/bug.md`
- `.github/ISSUE_TEMPLATE/decision-needed.md`
- `.github/ISSUE_TEMPLATE/work-item.md`
- `.github/pull_request_template.md`

Do not edit them here: the next sync overwrites the change. Change them in `moraph-com/factory` `scripts/org-templates.mjs` instead. Every other file is edited in this repository.

## Getting started

Prerequisites: write access to `expertnetwork-operations/.github` and the GitHub CLI (`gh`) or a browser.

```sh
gh repo clone expertnetwork-operations/.github
cd .github
# edit profile/README.md or a file under .github/ that is not marked [synced] above, then open a pull request
```

There is nothing to install or build. No environment variables or secrets. Before pushing a template change, `pip install pyyaml && python3 .github/scripts/check-templates.py`.

## Deployment

Changes take effect as soon as they reach `main`: the profile on https://github.com/expertnetwork-operations updates at once, and the default templates apply to every repository without its own. This repository must stay **public** for GitHub to use it and show the profile. A repository with its own `.github/ISSUE_TEMPLATE/` folder or pull request template uses those instead.

### Branch protection on `main`

Because anything on `main` is live at once, `main` has classic branch protection (organization rulesets need a paid plan; classic protection on a public repository is free):

| Setting | Value | Why |
| --- | --- | --- |
| Require a pull request before merging | on, **0** approvals | every change goes through a pull request; 0 approvals so the merge train still lands a ready one |
| Include administrators (`enforce_admins`) | on | a direct push to `main` is refused for everyone, admins included |
| Allow force pushes | off | history on `main` cannot be rewritten |
| Allow deletions | off | `main` cannot be deleted |
| Required status checks | `templates-and-links` and `Labels and issue types the templates rely on`, not strict | a pull request cannot merge while CI is red, so a broken issue form never reaches every repository; not strict, so the merge train need not rebase each branch onto the newest `main` first |

Apply or re-apply it as the organization's GitHub App (repository admin), and check it:

```sh
gh api -X PUT repos/expertnetwork-operations/.github/branches/main/protection --input - <<'JSON'
{
  "required_status_checks": {
    "strict": false,
    "contexts": ["templates-and-links", "Labels and issue types the templates rely on"]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "required_approving_review_count": 0,
    "dismiss_stale_reviews": false,
    "require_code_owner_reviews": false
  },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
gh api repos/expertnetwork-operations/.github/branches/main/protection -q .required_status_checks.contexts
```

## Related repositories

- [All expertnetwork-operations repositories](https://github.com/orgs/expertnetwork-operations/repositories) (the profile describes them).
- `expertnetwork-operations/.github-private` (private): the members-only organization profile.

## Security

Please do not report a vulnerability in a public issue. Report it privately:

- Email **security@moraph.com**, the contact published in [www.moraph.com/.well-known/security.txt](https://www.moraph.com/.well-known/security.txt).
- Moraph's disclosure policy: [trust.moraph.com/vulnerability-reporting](https://trust.moraph.com/vulnerability-reporting).

The full policy is [SECURITY.md](SECURITY.md).

## License / ownership

Proprietary — © Moraph LLC. All rights reserved.

<!-- factory:current-work -->

## Current work

What Moraph Factory's agents are working on in this repository, refreshed automatically (2026-12-25). Each issue holds the detail.

Nothing is in progress right now.

<!-- /factory:current-work -->
