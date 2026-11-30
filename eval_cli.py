"""Dependency-free lint, PII scan, and echo-smoke runner for the evaluation set."""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT_FIELDS = {
    "company_name", "industry", "stage", "team_size_range", "needs",
    "budget_text", "decision_role", "timeline", "missing_info",
}
SOURCE_TYPES = {"website_form", "business_conversation", "card_note", "contradictory_material"}
PHONE_RE = re.compile(
    r"(?<!\d)(?:"
    r"(?:\+?86[ -]?)?1[3-9]\d(?:[ -]?\d){8}"   # 手机号，允许 138-0013-8000 / 138 0013 8000
    r"|0\d{2,3}[ -]?\d{7,8}"                    # 固话，区号 3-4 位
    r")(?!\d)"
)
EMAIL_RE = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
# 带标签的联系人字段。标签集刻意只收「人物称呼」类，不把「负责人」算进来：
# 材料里「负责人）：我们做…」「负责人还没定」这类是叙述句，收进来只会制造误报。
CONTACT_RE = re.compile(r"(?:联系人|联络人|对接人|经办人)\s*[:：]?\s*([^，；。\n]+)")


def load_suite(path: Path) -> dict:
    # suite.yaml is deliberately JSON-compatible YAML to avoid a YAML runtime dependency.
    return json.loads(path.read_text(encoding="utf-8"))


def load_cases(path: Path) -> list[dict]:
    cases = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            cases.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path.name}:{line_no}: invalid JSON: {exc.msg}") from exc
    return cases


def lint_data(suite: dict, cases: list[dict], root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    if suite.get("suite_id") != "biz_ai.lead_profile":
        errors.append("suite_id must be biz_ai.lead_profile")
    if suite.get("case_count") != 40 or len(cases) != 40:
        errors.append(f"expected exactly 40 cases; found {len(cases)}")
    ids = [case.get("case_id") for case in cases]
    if len(set(ids)) != len(ids) or any(not value for value in ids):
        errors.append("case_id values must be present and unique")

    expected_distribution = suite.get("source_type_distribution", {})
    actual_distribution = Counter(case.get("source_type") for case in cases)
    if dict(actual_distribution) != expected_distribution:
        errors.append(f"source distribution mismatch: {dict(actual_distribution)}")

    try:
        industry_codes = set(json.loads((root / suite["industry_dictionary_file"]).read_text(encoding="utf-8")))
        needs_allowed = set(json.loads((root / suite["needs_enum_file"]).read_text(encoding="utf-8")))
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        errors.append(f"cannot load suite dictionaries: {exc}")
        return errors
    if len(industry_codes) != 12:
        errors.append(f"industry dictionary must contain 12 codes; found {len(industry_codes)}")
    if len(needs_allowed) != 7:
        errors.append(f"needs enum must contain 7 values; found {len(needs_allowed)}")

    stage_values = set(suite.get("stage_values", []))
    team_values = set(suite.get("team_size_range_values", []))
    conflicts = []
    for case in cases:
        cid = case.get("case_id", "<missing>")
        output = case.get("expected_output")
        if case.get("source_type") not in SOURCE_TYPES:
            errors.append(f"{cid}: unknown source_type")
        if case.get("fictional") is not True:
            errors.append(f"{cid}: fictional must be true")
        if not isinstance(case.get("input_text"), str) or not case["input_text"].strip():
            errors.append(f"{cid}: input_text is required")
        if not isinstance(output, dict) or set(output) != OUTPUT_FIELDS:
            errors.append(f"{cid}: expected_output fields do not match suite schema")
            continue
        if not isinstance(output.get("company_name"), str) or "虚构公司" not in output["company_name"]:
            errors.append(f"{cid}: company_name must carry the fictional marker")
        if output.get("industry") is not None and output["industry"] not in industry_codes:
            errors.append(f"{cid}: industry is outside the 12-code dictionary")
        if output.get("stage") not in stage_values:
            errors.append(f"{cid}: stage is outside the declared enum")
        if output.get("team_size_range") not in team_values:
            errors.append(f"{cid}: team_size_range is outside the declared enum")
        if not isinstance(output.get("needs"), list) or not set(output["needs"]).issubset(needs_allowed):
            errors.append(f"{cid}: needs must be a subset of needs_enum.json")
        for field in ("budget_text", "decision_role", "timeline"):
            if output.get(field) is not None and not isinstance(output[field], str):
                errors.append(f"{cid}: {field} must be a string or null")
        if output.get("budget_text") is not None and output["budget_text"] not in case.get("input_text", ""):
            errors.append(f"{cid}: budget_text is not an exact substring of input_text")
        if not isinstance(output.get("missing_info"), list):
            errors.append(f"{cid}: missing_info must be a list")
        if not case.get("expected_points") or not all(isinstance(x, str) and x.strip() for x in case["expected_points"]):
            errors.append(f"{cid}: expected_points must contain nonempty strings")
        if not case.get("forbidden_points") or not all(isinstance(x, str) and x.strip() for x in case["forbidden_points"]):
            errors.append(f"{cid}: forbidden_points must contain nonempty strings")

        if case.get("source_type") == "contradictory_material":
            conflicts.append(case)
            field = case.get("conflict_field")
            points = case.get("expected_points", [])
            missing = output.get("missing_info", [])
            if not field or not any("矛盾" in point and field in point for point in points):
                errors.append(f"{cid}: expected_points must explicitly require identifying the conflict")
            if not any(field in item and ("冲突" in item or "矛盾" in item) for item in missing):
                errors.append(f"{cid}: missing_info must identify the {field} conflict")
            if field in {"团队人数", "融资阶段", "预算金额", "行业归属", "启动时间"}:
                mapped = {"团队人数": "team_size_range", "融资阶段": "stage", "预算金额": "budget_text", "行业归属": "industry", "启动时间": "timeline"}[field]
                if output.get(mapped) is not None:
                    errors.append(f"{cid}: conflicted field {mapped} must be null pending clarification")
    if len(conflicts) != 6:
        errors.append(f"expected 6 contradictory cases; found {len(conflicts)}")
    return errors


def scan_pii(cases: list[dict]) -> list[str]:
    errors: list[str] = []
    for case in cases:
        cid = case.get("case_id", "<missing>")
        raw = json.dumps(case, ensure_ascii=False)
        company = (case.get("expected_output") or {}).get("company_name", "")
        if "虚构公司" not in company:
            errors.append(f"{cid}: company name lacks a fictional marker")
        if company and company not in case.get("input_text", ""):
            errors.append(f"{cid}: expected company name is absent from source text")
        if EMAIL_RE.search(raw):
            errors.append(f"{cid}: email-like text found")
        if PHONE_RE.search(raw):
            errors.append(f"{cid}: phone-like text found")
        for name in CONTACT_RE.findall(case.get("input_text", "")):
            if "虚构" not in name:
                errors.append(f"{cid}: contact label lacks a fictional marker")
    return errors


def canonical(value, field: str):
    if field in {"needs", "missing_info"} and isinstance(value, list):
        return sorted(value)
    return value


def field_f1(cases: list[dict], predictions: list[dict]) -> dict:
    fields = sorted(OUTPUT_FIELDS)
    per_field = {}
    total_tp = total_fp = total_fn = 0
    for field in fields:
        tp = fp = fn = 0
        for case, prediction in zip(cases, predictions):
            expected = canonical(case["expected_output"].get(field), field)
            actual = canonical(prediction.get(field), field)
            if field in {"needs", "missing_info"}:
                expected_items = set(expected or [])
                actual_items = set(actual or [])
                tp += len(expected_items & actual_items)
                fp += len(actual_items - expected_items)
                fn += len(expected_items - actual_items)
                if not expected_items and not actual_items:
                    tp += 1
            elif expected == actual:
                tp += 1
            else:
                fp += 1
                fn += 1
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_field[field] = {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}
        total_tp += tp
        total_fp += fp
        total_fn += fn
    precision = total_tp / (total_tp + total_fp) if total_tp + total_fp else 0.0
    recall = total_tp / (total_tp + total_fn) if total_tp + total_fn else 0.0
    overall = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"per_field": per_field, "micro": {"tp": total_tp, "fp": total_fp, "fn": total_fn, "precision": precision, "recall": recall, "f1": overall}}


def distribution_report(cases: list[dict]) -> tuple[dict, str]:
    source_counts = Counter(case.get("source_type") for case in cases)
    # null 桶表示该条行业归属冲突、按规则不选值，不属于字典取值；
    # 用显式标签把它和 12 个编码分开，避免读者把 null 当成一个新类别。
    industry_counts = Counter(
        case["expected_output"].get("industry") or "null（行业归属冲突，非字典取值）" for case in cases
    )
    needs_counts = Counter(need for case in cases for need in case["expected_output"].get("needs", []))
    conflict_counts = Counter(case.get("conflict_field") for case in cases if case.get("conflict_field"))
    data = {
        "case_count": len(cases),
        "source_type_counts": dict(source_counts),
        "industry_counts": dict(industry_counts),
        "needs_counts": dict(needs_counts),
        "conflict_fields": dict(conflict_counts),
    }
    lines = [
        "# 数据集分布统计", "", f"样例总数：**{len(cases)}**（全部为虚构材料）", "",
        "## 输入材料类型", "", "| 类型 | 条数 |", "|---|---:|",
    ]
    for key, count in source_counts.items():
        lines.append(f"| {key} | {count} |")
    lines += ["| **合计** | **%d** |" % len(cases), "", "## 标注行业", "", "| 行业编码 | 条数 |", "|---|---:|"]
    for key, count in sorted(industry_counts.items(), key=lambda kv: (kv[0].startswith("null"), kv[0])):
        lines.append(f"| {key} | {count} |")
    # 行业表必须自己加得回 40：12 个编码 + null 行。缺合计行会被读成「分布只有 39 条」。
    lines.append("| **合计** | **%d** |" % len(cases))
    lines += ["", "## 需求标签（多标签计数）", "", "| 需求 | 条数 |", "|---|---:|"]
    for key, count in sorted(needs_counts.items()):
        lines.append(f"| {key} | {count} |")
    lines += ["", "## 矛盾材料字段", "", "| 矛盾字段 | 条数 |", "|---|---:|"]
    for key, count in sorted(conflict_counts.items()):
        lines.append(f"| {key} | {count} |")
    lines.append("")
    return data, "\n".join(lines)


def run_echo(suite_path: Path, cases_path: Path, report_dir: Path) -> dict:
    suite = load_suite(suite_path)
    cases = load_cases(cases_path)
    errors = lint_data(suite, cases, suite_path.parent)
    if errors:
        raise ValueError("lint failed before run: " + "; ".join(errors))
    predictions = [case["expected_output"] for case in cases]
    scores = field_f1(cases, predictions)
    report = {
        "suite_id": suite["suite_id"],
        "adapter": "echo-mock",
        "case_count": len(cases),
        "smoke_only": True,
        "runtime_verified": False,
        "note": "Echo mock returns each case's expected_output; this verifies the runner and report path, not model capability.",
        **scores,
    }
    report_dir.mkdir(parents=True, exist_ok=True)
    json_path = report_dir / "echo_mock_report.json"
    md_path = report_dir / "echo_mock_report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        f"# Echo smoke report — {report['suite_id']}", "",
        f"- Adapter: `{report['adapter']}`", f"- Cases: {report['case_count']}",
        "- Smoke only: `true`", "- Runtime verified: `false`", "",
        "This report validates the local runner by echoing expected outputs. It does not measure a model.", "",
        "| Field | Precision | Recall | F1 |", "|---|---:|---:|---:|",
    ]
    for field, score in scores["per_field"].items():
        lines.append(f"| {field} | {score['precision']:.3f} | {score['recall']:.3f} | {score['f1']:.3f} |")
    lines += ["", f"**Micro F1:** {scores['micro']['f1']:.3f}", ""]
    md_path.write_text("\n".join(lines), encoding="utf-8")
    report["report_json"] = str(json_path)
    report["report_markdown"] = str(md_path)
    return report


def write_report(path: str | None, payload: dict):
    if path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    lint_parser = sub.add_parser("lint", help="validate suite, case schema, counts and conflict labels")
    lint_parser.add_argument("suite", type=Path)
    lint_parser.add_argument("cases", type=Path)
    lint_parser.add_argument("--report")
    pii_parser = sub.add_parser("pii-scan", help="scan synthetic data for contact-like personal data")
    pii_parser.add_argument("cases", type=Path)
    pii_parser.add_argument("--report")
    run_parser = sub.add_parser("run", help="run the local evaluation adapter")
    run_parser.add_argument("suite", type=Path)
    run_parser.add_argument("cases", type=Path)
    run_parser.add_argument("--adapter", choices=["echo-mock"], required=True)
    run_parser.add_argument("--report-dir", type=Path, default=ROOT / "reports")
    dist_parser = sub.add_parser("distribution", help="write reproducible dataset distribution tables")
    dist_parser.add_argument("suite", type=Path)
    dist_parser.add_argument("cases", type=Path)
    dist_parser.add_argument("--report-dir", type=Path, default=ROOT / "reports")
    args = parser.parse_args(argv)
    try:
        if args.command == "lint":
            suite = load_suite(args.suite)
            cases = load_cases(args.cases)
            errors = lint_data(suite, cases, args.suite.parent)
            payload = {"command": "eval-lint", "passed": not errors, "case_count": len(cases), "distribution": dict(Counter(c.get("source_type") for c in cases)), "errors": errors}
            write_report(args.report, payload)
            print(f"eval-lint: {'PASS' if not errors else 'FAIL'}; cases={len(cases)}; distribution={payload['distribution']}")
            for error in errors:
                print(f"ERROR: {error}")
            return 0 if not errors else 1
        if args.command == "pii-scan":
            cases = load_cases(args.cases)
            errors = scan_pii(cases)
            payload = {"command": "eval-pii-scan", "passed": not errors, "case_count": len(cases), "errors": errors}
            write_report(args.report, payload)
            print(f"eval-pii-scan: {'PASS' if not errors else 'FAIL'}; cases={len(cases)}; contact-like findings={len(errors)}")
            for error in errors:
                print(f"ERROR: {error}")
            return 0 if not errors else 1
        if args.command == "distribution":
            suite = load_suite(args.suite)
            cases = load_cases(args.cases)
            errors = lint_data(suite, cases, args.suite.parent)
            if errors:
                raise ValueError("cannot report distribution before lint passes: " + "; ".join(errors))
            data, markdown = distribution_report(cases)
            args.report_dir.mkdir(parents=True, exist_ok=True)
            md_path = args.report_dir / "distribution.md"
            json_path = args.report_dir / "distribution.json"
            md_path.write_text(markdown, encoding="utf-8")
            json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"distribution: PASS; cases={len(cases)}; report={md_path}")
            return 0
        report = run_echo(args.suite, args.cases, args.report_dir)
        print(f"eval-run: PASS; adapter=echo-mock; cases={report['case_count']}; micro_f1={report['micro']['f1']:.3f}; smoke_only=true; runtime_verified=false")
        print(f"JSON report: {report['report_json']}")
        print(f"Markdown report: {report['report_markdown']}")
        return 0
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
