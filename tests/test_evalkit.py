import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import eval_cli


class LeadProfileEvalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = eval_cli.load_suite(ROOT / "suite.yaml")
        cls.cases = eval_cli.load_cases(ROOT / "cases.jsonl")

    def test_exact_40_cases_and_four_source_counts(self):
        self.assertEqual(len(self.cases), 40)
        from collections import Counter
        self.assertEqual(Counter(c["source_type"] for c in self.cases), {
            "website_form": 12,
            "business_conversation": 16,
            "card_note": 6,
            "contradictory_material": 6,
        })
        self.assertEqual(eval_cli.lint_data(self.suite, self.cases, ROOT), [])
        data, markdown = eval_cli.distribution_report(self.cases)
        self.assertEqual(data["case_count"], 40)
        self.assertEqual(data["source_type_counts"]["contradictory_material"], 6)
        self.assertEqual(sum(data["industry_counts"].values()), 40)
        self.assertIn("输入材料类型", markdown)

    def test_all_six_conflicts_require_explicit_missing_info(self):
        conflicts = [c for c in self.cases if c["source_type"] == "contradictory_material"]
        self.assertEqual(len(conflicts), 6)
        for case in conflicts:
            self.assertTrue(any("矛盾" in point and case["conflict_field"] in point for point in case["expected_points"]))
            self.assertTrue(any(case["conflict_field"] in item for item in case["expected_output"]["missing_info"]))
        mutated = [dict(c) for c in self.cases]
        mutated_case = dict(conflicts[0])
        mutated_case["expected_points"] = [p for p in mutated_case["expected_points"] if "矛盾" not in p]
        mutated[mutated.index(conflicts[0])] = mutated_case
        self.assertTrue(any("expected_points" in err for err in eval_cli.lint_data(self.suite, mutated, ROOT)))

    def test_lint_and_pii_scan_pass(self):
        self.assertEqual(eval_cli.lint_data(self.suite, self.cases, ROOT), [])
        self.assertEqual(eval_cli.scan_pii(self.cases), [])
        mutated = dict(self.cases[0])
        mutated["input_text"] += " 联系邮箱 fake@example.com"
        self.assertTrue(any("email-like" in err for err in eval_cli.scan_pii([mutated])))
        mutated = dict(self.cases[0])
        mutated["input_text"] += " 联系电话：13800000000"
        self.assertTrue(any("phone-like" in err for err in eval_cli.scan_pii([mutated])))

    def test_echo_mock_writes_field_level_f1_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report = eval_cli.run_echo(ROOT / "suite.yaml", ROOT / "cases.jsonl", Path(temp_dir))
            self.assertEqual(report["case_count"], 40)
            self.assertTrue(report["smoke_only"])
            self.assertFalse(report["runtime_verified"])
            self.assertEqual(report["micro"]["f1"], 1.0)
            self.assertEqual(set(report["per_field"]), eval_cli.OUTPUT_FIELDS)
            self.assertTrue(Path(report["report_json"]).exists())
            self.assertTrue(Path(report["report_markdown"]).exists())

    def test_set_fields_score_partial_element_matches(self):
        case = {"expected_output": {field: [] for field in eval_cli.OUTPUT_FIELDS}}
        case["expected_output"]["needs"] = ["工位", "市场推广"]
        prediction = {field: [] for field in eval_cli.OUTPUT_FIELDS}
        prediction["needs"] = ["工位", "融资对接"]
        report = eval_cli.field_f1([case], [prediction])
        needs = report["per_field"]["needs"]
        self.assertEqual((needs["tp"], needs["fp"], needs["fn"]), (1, 1, 1))
        self.assertEqual(needs["precision"], 0.5)
        self.assertEqual(needs["recall"], 0.5)


if __name__ == "__main__":
    unittest.main()
