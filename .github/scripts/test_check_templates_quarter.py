import importlib.util
import os
import tempfile
import unittest
from datetime import date

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("check_templates", os.path.join(HERE, "check-templates.py"))
ct = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ct)

INITIATIVE = os.path.join(ct.TEMPLATE_DIR, "initiative.yml")
APRIL_2027 = date(2027, 4, 6)  # first Monday of 2027 Q2


def errors_for(path, today):
    ct.errors.clear()
    ct.check_form(path, today=today)
    return list(ct.errors)


def with_quarters(options):
    with open(INITIATIVE, encoding="utf-8") as f:
        doc = yaml.safe_load(f)
    field = next(i for i in doc["body"] if i.get("id") == ct.QUARTER_FIELD_ID)
    field["attributes"]["options"] = options
    fd, path = tempfile.mkstemp(suffix=".yml")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        yaml.safe_dump(doc, f, sort_keys=False)
    return path


class TargetQuarter(unittest.TestCase):
    def tearDown(self):
        ct.errors.clear()

    def check(self, options, today=APRIL_2027):
        path = with_quarters(options)
        try:
            return errors_for(path, today)
        finally:
            os.remove(path)

    def test_current_file_is_out_of_date_on_2027_04_06(self):
        errs = errors_for(INITIATIVE, APRIL_2027)
        self.assertTrue(any("starts at 2027 Q1" in e and "2027 Q2" in e for e in errs), errs)

    def test_list_starting_at_2027_q2_passes_on_2027_04_06(self):
        opts = ["2027 Q2", "2027 Q3", "2027 Q4", "2028 Q1", "2028 Q2", "2028 Q3", "2028 Q4", "2029 Q1", "Later"]
        self.assertEqual(self.check(opts), [])

    def test_gap_missing_later_and_wrong_count_fail(self):
        errs = self.check(["2027 Q2", "2027 Q4", "2028 Q1"])
        self.assertTrue(any('end with "Later"' in e for e in errs), errs)
        self.assertTrue(any("consecutive" in e for e in errs), errs)
        self.assertTrue(any("offers 3 quarters" in e for e in errs), errs)

    def test_expected_quarters_wrap_the_year(self):
        self.assertEqual(ct.expected_quarters(date(2027, 11, 30))[:2], ["2027 Q4", "2028 Q1"])


if __name__ == "__main__":
    unittest.main()
