"""Write a SHA-256 manifest for the reviewable delivery package."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "manifest.json"
EXCLUDED_PARTS = {"__pycache__"}
EXCLUDED_NAMES = {"manifest.json"}


def main():
    entries = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or any(part in EXCLUDED_PARTS for part in path.parts):
            continue
        if path.name in EXCLUDED_NAMES or path.suffix == ".pyc":
            continue
        relative = path.relative_to(ROOT).as_posix()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        entries.append({"path": relative, "sha256": "sha256:" + digest, "bytes": path.stat().st_size})
    payload = {"package": "p2007-lead-profile-eval", "file_count": len(entries), "files": entries}
    MANIFEST.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"manifest written: {len(entries)} files")


if __name__ == "__main__":
    main()
