# -*- coding: utf-8 -*-
"""复现核对：把已登记的正式分析在临时目录里重跑一遍，比较结果文件与登记表里最后一次登记的校验值（不动 outputs/）。

做法：把 outputs/ 整个复制到临时目录，删掉要核对的那一项结果，把 epaths.OUT 指到临时目录，按原来的方式运行这支脚本
（跑过 --final 的用 --final），再比较新文件与登记表。脚本的打印输出被丢掉，只报告「一致 / 不一致」，不显示结果本身。
跑完删掉临时目录。这不是「再看一次结果」：只核对代码能否逐字节重现已登记的文件。
用法：python ereproduce.py [脚本名 …]   （默认核对下面列出的全部）
"""
from __future__ import annotations

import hashlib
import importlib
import io
import os
import shutil
import sys
import tempfile
import time

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import epaths  # noqa: E402

FINALS = ["e21_pool_rulers", "e22_t5_blind", "e23_dsl_frame", "e24_rank_gradient", "e25_ruler_dispersion",
          "e26_cluster_by_firm", "e27_bootstrap_check", "e35_skill_count", "e38_boundary_decomposition",
          "e39_control_propagation", "e41_years_robustness", "e46_leave_one_industry", "e47_merge_intern"]
NO_FLAG = ["e28_boundaries_by_years", "e34_ruler_reliability", "e36_threshold_sim", "e44_data_checks",
           "e45_descriptives"]                       # e45 也会重写 draft/ 里的附录 F（内容相同）


def registered() -> dict:
    last = {}
    for line in io.open(epaths.REGISTRY, encoding="utf-8"):
        if line.startswith("#") or not line.strip():
            continue
        parts = line.split()
        if len(parts) >= 3:
            last[" ".join(parts[2:])] = parts[1]
    return last


def sha(p: str) -> str:
    return hashlib.sha256(io.open(p, "rb").read()).hexdigest()


def main() -> int:
    tags = sys.argv[1:] or FINALS + NO_FLAG
    reg = registered()
    tmp = tempfile.mkdtemp(prefix="econ_repro_")
    out = os.path.join(tmp, "outputs")
    shutil.copytree(epaths.OUT, out)
    real_out, rows = epaths.OUT, []
    try:
        for tag in tags:
            for ext in (".json", ".md"):
                p = os.path.join(out, tag + ext)
                if os.path.exists(p):
                    os.remove(p)
            mod = importlib.import_module(tag)
            argv, stdout, t0 = sys.argv, sys.stdout, time.time()
            sys.argv = [tag + ".py"] + ([] if tag in NO_FLAG else ["--final"])
            epaths.OUT, sys.stdout = out, io.StringIO()
            err = None
            try:
                mod.main()
            except BaseException as e:  # noqa: BLE001
                err = repr(e)[:200]
            finally:
                sys.stdout, sys.argv, epaths.OUT = stdout, argv, real_out
            sec = round(time.time() - t0, 1)
            for ext in (".json", ".md"):
                rel = f"outputs/{tag}{ext}"
                new = os.path.join(out, tag + ext)
                if rel not in reg:
                    continue
                ok = err is None and os.path.exists(new) and reg[rel] == sha(new)
                rows.append(ok)
                print(f"  {'一致  ' if ok else '不一致'}  {rel}  （{sec} 秒）" + (f"  出错：{err}" if err else ""))
    finally:
        epaths.OUT = real_out
        shutil.rmtree(tmp, ignore_errors=True)
    bad = rows.count(False)
    print(f"核对 {len(rows)} 个已登记的结果文件：一致 {len(rows) - bad}，不一致 {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
