from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from eval_cli import main

raise SystemExit(main(["lint", str(root / "suite.yaml"), str(root / "cases.jsonl"), *sys.argv[1:]]))
