# -*- coding: utf-8 -*-
"""按顺序跑几条抽取命令，密钥只粘贴一次

密钥用隐藏输入框读（不回显），只放进子进程的环境变量（默认 ZHIPU_API_KEY；DeepSeek 用 --env DEEPSEEK_API_KEY），
不写盘、不打印。各条命令之间用 --then 隔开，每条是交给同一个 Python 的参数。前一条没有正常结束（退出码不是 0）
就不跑后面的：比如额度用完、网络断了，处理好以后再启动一次，已完成的会跳过。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/run_with_key.py scripts/t43_english.py --label ss_glm53_r1 ... --then scripts/t8_run_legacy.py --label ...
  python scripts/run_with_key.py --self-test
"""
from __future__ import annotations

import getpass
import os
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")


def split_steps(argv: list) -> list:
    steps, cur = [], []
    for tok in argv:
        if tok == "--then":
            steps.append(cur)
            cur = []
        else:
            cur.append(tok)
    steps.append(cur)
    if any(not s for s in steps):
        raise SystemExit("有一段命令是空的：检查 --then 两边")
    return steps


def run_steps(steps: list, env_name: str, key: str, runner=subprocess.run) -> int:
    env = dict(os.environ, **{env_name: key})
    for i, step in enumerate(steps, 1):
        print(f"\n=== 第 {i}/{len(steps)} 步：{' '.join(step)}", flush=True)
        code = runner([sys.executable, *step], env=env).returncode
        if code != 0:
            print(f"=== 第 {i} 步没有正常结束（退出码 {code}），后面的先不跑。处理好以后再启动一次，已完成的会跳过。", flush=True)
            return code
    print("\n=== 全部跑完", flush=True)
    return 0


def self_test() -> int:
    assert split_steps(["a.py", "--x", "1", "--then", "b.py"]) == [["a.py", "--x", "1"], ["b.py"]]
    try:
        split_steps(["a.py", "--then"])
        raise AssertionError("空的一段应当报错")
    except SystemExit:
        pass
    seen = []

    def fake(cmd, env):
        seen.append((cmd[1:], env.get("ZHIPU_API_KEY")))
        return subprocess.CompletedProcess(cmd, 1 if cmd[1] == "bad.py" else 0)
    assert run_steps([["a.py"], ["bad.py"], ["c.py"]], "ZHIPU_API_KEY", "k", fake) == 1
    assert seen == [(["a.py"], "k"), (["bad.py"], "k")], seen          # 前一步失败，后面的不跑
    check = "import os, sys; sys.exit(0 if os.environ.get('T_KEY') == 'secret' else 3)"
    assert run_steps([["-c", check]], "T_KEY", "secret") == 0           # 真起一个子进程：密钥在它的环境变量里
    assert "T_KEY" not in os.environ, "密钥不应留在本进程的环境变量里"
    print("自检通过")
    return 0


def main() -> int:
    argv = sys.argv[1:]
    if argv == ["--self-test"]:
        return self_test()
    env_name = "ZHIPU_API_KEY"
    if argv[:1] == ["--env"]:
        env_name, argv = argv[1], argv[2:]
    steps = split_steps(argv)
    key = os.environ.get(env_name) or getpass.getpass(f"粘贴 API Key（不会显示；后面 {len(steps)} 步共用）：").strip()
    if not key:
        raise SystemExit("没有读到密钥")
    return run_steps(steps, env_name, key)


if __name__ == "__main__":
    raise SystemExit(main())
