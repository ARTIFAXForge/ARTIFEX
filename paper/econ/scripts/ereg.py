# -*- coding: utf-8 -*-
"""登记表：把文件的 SHA-256 和一句说明追加到 registry/plan_sha256.txt（只追加，不改旧行）。

先登记、再看结果：分析计划和脚本在正式结果跑出来之前登记并推到远端，结果文件跑完后再登记。
用法（在 paper/econ/scripts 下）：python ereg.py --note "说明" 文件 [文件 …]
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import epaths  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--note", required=True)
    ap.add_argument("files", nargs="*")
    a = ap.parse_args()
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    lines = [f"# {now}  {a.note}"]
    for p in a.files:
        digest = hashlib.sha256(io.open(p, "rb").read()).hexdigest()
        rel = os.path.relpath(os.path.abspath(p), epaths.ECON).replace(os.sep, "/")
        lines.append(f"{now}  {digest}  {rel}")
    os.makedirs(os.path.dirname(epaths.REGISTRY), exist_ok=True)
    with io.open(epaths.REGISTRY, "a", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
