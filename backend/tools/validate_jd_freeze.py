"""Recompute the JD freeze manifest and report any changed protected files."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    frozen = json.loads(args.manifest.read_text(encoding="utf-8"))
    entries = frozen.get("files") or frozen.get("jd_files") or {}
    checks = []
    for name, entry in entries.items():
        expected = entry.get("sha256") if isinstance(entry, dict) else entry
        raw_path = entry.get("path") if isinstance(entry, dict) else name
        path = Path(raw_path)
        if not path.is_absolute():
            path = args.root / path
        actual = sha256(path) if path.exists() else None
        checks.append({
            "name": name,
            "path": str(path),
            "expected_sha256": expected,
            "actual_sha256": actual,
            "unchanged": actual == expected,
        })
    payload = {
        "manifest": str(args.manifest),
        "protected_file_count": len(checks),
        "all_unchanged": all(item["unchanged"] for item in checks),
        "changed_files": [item["path"] for item in checks if not item["unchanged"]],
        "checks": checks,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if payload["all_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
