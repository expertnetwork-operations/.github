import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "check-templates.py")

GOOD = """\
name: Fixture
description: A form used only by the tests.
labels: [needs-triage]
body:
  - type: dropdown
    id: quarter
    attributes:
      label: Target quarter
      options:
        - 2027 Q1
        - 2027 Q2
  - type: checkboxes
    id: checks
    attributes:
      label: Checks
      options:
        - label: I searched for an existing issue
          required: true
"""


def run(form):
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "form.yml"), "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(form))
        r = subprocess.run([sys.executable, SCRIPT, "--no-links", "--templates", d],
                           capture_output=True, text=True)
    return r.returncode, r.stdout


class CheckTemplatesForms(unittest.TestCase):
    def test_valid_fixture_passes(self):
        code, out = run(GOOD)
        self.assertEqual(code, 0, out)

    def test_checkboxes_with_plain_string_options_fail(self):
        code, out = run(GOOD.replace("        - label: I searched for an existing issue\n"
                                     "          required: true\n", "        - a\n        - b\n"))
        self.assertEqual(code, 1, out)
        self.assertIn('(checkboxes) options[0] must be a mapping with a "label"', out)

    def test_dropdown_with_repeated_option_fails(self):
        code, out = run(GOOD.replace("        - 2027 Q1\n", "        - 2027 Q2\n"))
        self.assertEqual(code, 1, out)
        self.assertIn('(dropdown) options[1] "2027 Q2" is listed twice', out)

    def test_dropdown_with_non_string_option_fails(self):
        code, out = run(GOOD.replace("        - 2027 Q1\n", "        - 2027\n"))
        self.assertEqual(code, 1, out)
        self.assertIn("(dropdown) options[0] must be a non-empty string", out)

    def test_labels_not_strings_fail(self):
        code, out = run(GOOD.replace("labels: [needs-triage]", "labels: [{name: needs-triage}]"))
        self.assertEqual(code, 1, out)
        self.assertIn('"labels" must be a string or a list of strings', out)


if __name__ == "__main__":
    unittest.main()
