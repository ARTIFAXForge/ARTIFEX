# -*- coding: utf-8 -*-
"""T43 改动 2 的附带一轮（有条件，只描述）：同名重跑的回复里带思考内容，才跑「关思考」那一轮

判定照改动 2：dsv4flash_samename_r1 成功的条目里，只要有一条带思考内容（reasoning_tokens > 0，或回复各部分里有 thinking），
就跑 dsv4flash_samename_nothink_r1：同一个模型名、同样的代码，只多传 thinking: disabled（t8_run_legacy.py --no-thinking）。
跑两遍：第二遍只补第一遍失败的，每条最多两次机会（同 U1、U2）。一条都没有，就什么也不跑。
密钥从环境变量来（run_with_key.py 放进去的），这里不读、不写、不打印。

用法（在 paper/ 下，用后端的 Python；一般由 data\\t8\\run_ds_samename.cmd 经 run_with_key.py 调用）：
  python scripts/t8_u2_nothink.py --concurrency 300 --budget-yuan 40
  python scripts/t8_u2_nothink.py --self-test
"""
from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
U2 = os.path.join(W, "data", "t8", "runs", "dsv4flash_samename_r1.jsonl")
LABEL = "dsv4flash_samename_nothink_r1"


def thinking_count(path: str) -> tuple:
    """(成功的条数, 其中带思考内容的条数)。"""
    ok = think = 0
    for line in io.open(path, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            if r.get("status") == "succeeded":
                ok += 1
                think += bool((r.get("reasoning_tokens") or 0) > 0 or "thinking" in (r.get("part_kinds") or []))
    return ok, think


def nothink_cmd(concurrency: int, budget: float) -> list:
    return [sys.executable, os.path.join(W, "scripts", "t8_run_legacy.py"), "--label", LABEL, "--model", "deepseek-v4-flash",
            "--no-thinking", "--concurrency", str(concurrency), "--budget-yuan", f"{budget:g}"]


def run(path: str, concurrency: int, budget: float, runner=subprocess.run) -> int:
    if not os.path.exists(path):
        raise SystemExit("还没有同名重跑的结果：先跑 dsv4flash_samename_r1")
    ok, think = thinking_count(path)
    print(f"同名重跑成功 {ok} 条，其中带思考内容 {think} 条", flush=True)
    if not think:
        print("回复里没有思考内容：按 T43 改动 2，不跑关思考那一轮。", flush=True)
        return 0
    for i in (1, 2):                                    # 第二遍只补第一遍失败的
        print(f"\n--- 关思考那一轮（{LABEL}），第 {i} 遍", flush=True)
        code = runner(nothink_cmd(concurrency, budget), cwd=W).returncode
        if code:
            return code
    return 0


def self_test() -> int:
    calls = []

    def fake(cmd, cwd):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "u2.jsonl")
        rows = [{"record_id": "a", "status": "succeeded", "reasoning_tokens": 0, "part_kinds": ["text", "tool-call"]},
                {"record_id": "b", "status": "failed"}]
        io.open(p, "w", encoding="utf-8").write("\n".join(json.dumps(r) for r in rows) + "\n")
        assert thinking_count(p) == (1, 0)
        assert run(p, 300, 40, fake) == 0 and calls == [], "没有思考内容时不应跑"
        rows.append({"record_id": "c", "status": "succeeded", "reasoning_tokens": 812, "part_kinds": ["thinking", "tool-call"]})
        io.open(p, "w", encoding="utf-8").write("\n".join(json.dumps(r) for r in rows) + "\n")
        assert thinking_count(p) == (2, 1)
        assert run(p, 300, 40, fake) == 0 and len(calls) == 2, "有思考内容时应跑两遍"
        assert calls[0][calls[0].index("--label") + 1] == LABEL and "--no-thinking" in calls[0]
        assert calls[0][calls[0].index("--concurrency") + 1] == "300" and calls[0][-1] == "40"
    print("自检通过")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--concurrency", type=int, default=10, help="同时发几条（只改连接层，不改请求）")
    ap.add_argument("--budget-yuan", type=float, default=40.0, help="每一遍按高峰价估算的花费上限")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    return self_test() if a.self_test else run(U2, a.concurrency, a.budget_yuan)


if __name__ == "__main__":
    raise SystemExit(main())
