"""Unit tests for check-templates.py: each checker is fed small fixture files (no network)."""
import importlib.util
import os
import shutil
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("check_templates", os.path.join(HERE, "check-templates.py"))
ct = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ct)

VALID_FORM = """\
name: Bug
description: Something is broken
type: Bug
body:
  - type: markdown
    attributes:
      value: Thanks for the report.
  - type: textarea
    id: what
    attributes:
      label: What happened?
  - type: dropdown
    id: severity
    attributes:
      label: Severity
      options: [Low, High]
"""


class CheckerTest(unittest.TestCase):
    def setUp(self):
        ct.errors.clear()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(text))
        return path

    def assertError(self, fragment):
        self.assertTrue(any(fragment in e for e in ct.errors), f"no error containing {fragment!r} in {ct.errors}")


class CheckForm(CheckerTest):
    def form(self, text):
        ct.check_form(self.write("form.yml", text))

    def test_valid_form_passes(self):
        self.form(VALID_FORM)
        self.assertEqual(ct.errors, [])

    def test_yaml_that_does_not_parse(self):
        self.form("name: [unclosed\nbody: :\n")
        self.assertError("YAML does not parse")

    def test_not_a_mapping(self):
        self.form("- just\n- a list\n")
        self.assertError("is not a YAML mapping")

    def test_missing_name_and_description(self):
        self.form(VALID_FORM.replace("name: Bug\n", "").replace("description: Something is broken\n", 'description: "  "\n'))
        self.assertError('missing or empty "name"')
        self.assertError('missing or empty "description"')

    def test_missing_body(self):
        self.form("name: Bug\ndescription: Broken\n")
        self.assertError('missing or empty "body"')

    def test_empty_body(self):
        self.form("name: Bug\ndescription: Broken\nbody: []\n")
        self.assertError('missing or empty "body"')

    def test_field_without_label(self):
        self.form(VALID_FORM.replace("      label: What happened?\n", "      placeholder: Tell us\n"))
        self.assertError('body[1] (textarea) has no "attributes.label"')

    def test_field_without_attributes(self):
        self.form("name: Bug\ndescription: Broken\nbody:\n  - type: input\n    id: x\n")
        self.assertError('body[0] has no "attributes"')

    def test_dropdown_without_options(self):
        self.form(VALID_FORM.replace("      options: [Low, High]\n", ""))
        self.assertError('body[2] (dropdown) has no "attributes.options"')

    def test_markdown_without_value(self):
        self.form(VALID_FORM.replace("      value: Thanks for the report.\n", "      label: oops\n"))
        self.assertError('body[0] (markdown) has no "attributes.value"')

    def test_repeated_id(self):
        self.form(VALID_FORM.replace("id: severity", "id: what"))
        self.assertError('body[2] id "what" is used twice')

    def test_id_with_a_space(self):
        self.form(VALID_FORM.replace("id: what", "id: what happened"))
        self.assertError('body[1] id "what happened" may only use letters, digits')

    def test_unknown_item_type(self):
        self.form(VALID_FORM.replace("type: textarea", "type: textbox"))
        self.assertError('body[1] has type "textbox"')

    def test_item_not_a_mapping(self):
        self.form(VALID_FORM.replace("  - type: markdown\n    attributes:\n      value: Thanks for the report.\n", "  - just text\n"))
        self.assertError("body[0] is not a mapping")

    def test_markdown_only_body(self):
        self.form("name: Note\ndescription: Info\nbody:\n  - type: markdown\n    attributes:\n      value: Hello\n")
        self.assertError("only markdown")

    def test_unknown_issue_type(self):
        self.form(VALID_FORM.replace("type: Bug", "type: Defect"))
        self.assertError('type "Defect" is not an organization issue type')


class CheckMarkdown(CheckerTest):
    def md(self, text):
        ct.check_markdown(self.write("template.md", text))

    def test_valid_template_passes(self):
        self.md("---\nname: Question\nabout: Ask something\ntype: Task\n---\nBody\n")
        self.assertEqual(ct.errors, [])

    def test_no_front_matter(self):
        self.md("# Question\n\nJust a body.\n")
        self.assertError("has no front matter")

    def test_front_matter_does_not_parse(self):
        self.md("---\nname: [unclosed\n---\nBody\n")
        self.assertError("front matter does not parse")

    def test_front_matter_not_a_mapping(self):
        self.md("---\n- a\n- b\n---\nBody\n")
        self.assertError("front matter is not a mapping")

    def test_front_matter_missing_about(self):
        self.md("---\nname: Question\n---\nBody\n")
        self.assertError('front matter is missing "about"')

    def test_front_matter_unknown_type(self):
        self.md("---\nname: Question\nabout: Ask\ntype: Story\n---\nBody\n")
        self.assertError('type "Story" is not an organization issue type')


VALID_CONFIG = """\
blank_issues_enabled: false
contact_links:
  - name: Security
    url: https://example.com/security
    about: Report a vulnerability
"""


class CheckConfig(CheckerTest):
    def config(self, text):
        ct.check_config(self.write("config.yml", text))

    def test_valid_config_passes(self):
        self.config(VALID_CONFIG)
        self.assertEqual(ct.errors, [])

    def test_yaml_that_does_not_parse(self):
        self.config("contact_links: [unclosed\n")
        self.assertError("YAML does not parse")

    def test_non_boolean_blank_issues_enabled(self):
        self.config(VALID_CONFIG.replace("blank_issues_enabled: false", 'blank_issues_enabled: "no"'))
        self.assertError('"blank_issues_enabled" must be true or false')

    def test_relative_contact_link(self):
        self.config(VALID_CONFIG.replace("https://example.com/security", "/security"))
        self.assertError('contact_links[0] url "/security" is not a full URL')

    def test_mailto_contact_link_passes(self):
        self.config(VALID_CONFIG.replace("https://example.com/security", "mailto:security@example.com"))
        self.assertEqual(ct.errors, [])

    def test_contact_link_missing_about(self):
        self.config(VALID_CONFIG.replace("    about: Report a vulnerability\n", ""))
        self.assertError('contact_links[0] is missing "about"')

    def test_contact_links_not_a_list(self):
        self.config("contact_links: nope\n")
        self.assertError('"contact_links" must be a list')


if __name__ == "__main__":
    unittest.main()
