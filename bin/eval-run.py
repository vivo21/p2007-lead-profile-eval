"""Run the packaged evaluation suite through the shared scoring implementation."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval_cli import run_echo

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("suite", nargs="?", type=Path, default=ROOT / "suite.yaml")
parser.add_argument("cases", nargs="?", type=Path, default=ROOT / "cases.jsonl")
parser.add_argument("--adapter", choices=["echo-mock"], required=True)
parser.add_argument("--report-dir", type=Path, default=ROOT / "reports")
args = parser.parse_args()

# run_echo parses every JSONL record, lints the suite, calculates per-field
# TP/FP/FN and P/R/F1, then writes both the JSON and Markdown reports.
try:
    report = run_echo(args.suite, args.cases, args.report_dir)
except (OSError, ValueError) as exc:
    parser.error(str(exc))
print(f"eval-run: PASS; adapter={report['adapter']}; cases={report['case_count']}; "
      f"micro_f1={report['micro']['f1']:.3f}; smoke_only=true; runtime_verified=false")
print(f"JSON report: {report['report_json']}\nMarkdown report: {report['report_markdown']}")
