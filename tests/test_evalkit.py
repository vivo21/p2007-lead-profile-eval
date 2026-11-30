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

    def test_pii_scan_catches_varied_contact_formats(self):
        # 每个写法都必须被检出。缺一种就是假阴性，findings=0 就不再可信。
        phones = [
            "13800138000",       # 无分隔符
            "138-0013-8000",     # 短横分三段
            "138 0013 8000",     # 空格分三段
            "1380013 8000",      # 混用
            "+8613800138000",    # 带国家码
            "+86 138 0013 8000",
            "8613800138000",
            "13912345678",       # 其他号段
            "19912345678",       # 19 号段
            "010-12345678",      # 固话带横线
            "0755 12345678",     # 固话带空格
        ]
        emails = [
            "fake@example.com",
            "abc_def123@example.com",   # local part 含下划线与数字
            "a1_b2@sub.example.co",
            "123@456.cn",
            "user.name+tag@example.org",
            "UPPER_CASE_9@Example.COM",
        ]
        base = dict(self.cases[0])
        for text in phones:
            with self.subTest(phone=text):
                case = dict(base)
                case["input_text"] = base["input_text"] + " 联系电话：" + text
                self.assertTrue(
                    any("phone-like" in err for err in eval_cli.scan_pii([case])),
                    msg="phone format not detected: " + text,
                )
        for text in emails:
            with self.subTest(email=text):
                case = dict(base)
                case["input_text"] = base["input_text"] + " 邮箱：" + text
                self.assertTrue(
                    any("email-like" in err for err in eval_cli.scan_pii([case])),
                    msg="email format not detected: " + text,
                )

    def test_pii_scan_ignores_ordinary_numbers(self):
        # 反向：普通数字不能被当联系信息，否则扫描器只会误报、同样不可信。
        base = dict(self.cases[0])
        for text in ["团队约 42 人", "预算 120000 元", "面积 300 平米", "成立于 2019 年", "第 3 轮融资"]:
            with self.subTest(text=text):
                case = dict(base)
                case["input_text"] = base["input_text"] + " " + text
                self.assertEqual(eval_cli.scan_pii([case]), [], msg="false positive on: " + text)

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


    def test_only_standard_library_imports(self):
        # 评审容易把 suite.yaml 当成 PyYAML 依赖。把事实钉成可执行断言：
        # 除本仓库自身模块外，任何 import 都必须来自标准库，且 suite 能被纯 json 解析。
        import ast
        import json
        allowed_local = {"eval_cli"}
        offenders = []
        for path in ROOT.rglob("*.py"):
            if ".git" in path.parts:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    names = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module.split(".")[0]]
                else:
                    continue
                offenders += [f"{path.name}:{n}" for n in names
                              if n not in sys.stdlib_module_names and n not in allowed_local]
        self.assertEqual(offenders, [])
        self.assertEqual(json.loads((ROOT / "suite.yaml").read_text(encoding="utf-8")), self.suite)


    def test_distribution_totals_match_case_count(self):
        # 行业表必须自带合计行：12 个编码 + null 行相加要回到 40，否则会被读成「少了 1 条」。
        data, markdown = eval_cli.distribution_report(self.cases)
        self.assertEqual(sum(data["industry_counts"].values()), len(self.cases))
        self.assertIn("| **合计** | **%d** |" % len(self.cases), markdown)
        self.assertEqual(sum(data["needs_counts"].values()), 73)

    def test_pii_scan_catches_contact_label_variants(self):
        base = dict(self.cases[0])
        for label in ["联系人", "联络人", "对接人", "经办人"]:
            with self.subTest(label=label):
                case = dict(base)
                case["input_text"] = base["input_text"] + f" {label}：李四"
                self.assertTrue(eval_cli.scan_pii([case]), msg="label not scanned: " + label)
        case = dict(base)
        case["input_text"] = base["input_text"] + " 对接人：王五（虚构）"
        self.assertEqual(eval_cli.scan_pii([case]), [], msg="flagged a fictional-marked name")


if __name__ == "__main__":
    unittest.main()
