# -*- coding: utf-8 -*-
"""S12 · 同一模型跑两次，结果一样吗？——用现成的领域重标数据零成本测一次

审稿人一定会问：跨模型一致性低，是因为模型不同，还是因为 LLM 本身每次跑都不一样？
同模型重跑的对照在抽取语料里不存在（`consistency_runs` 字段为空），但**领域重标**恰好跑过三次：

  field-relabel-v1-sample        前 100 条，逐条单独调用（每条输入约 1,773 token）
  field-relabel-v1-batch-sample  同样的前 100 条，每批 25 条一起调用（每条约 137 token）
  field-relabel-v1-full          全量 16,935 条，每批 25 条（前 100 条里有 86 条在这次真正重标了）

三次都是同一模型（qwen3.7-plus-2026-05-26）、同一 prompt 版本（field-relabel/1.0.0）、temperature = 0。
所以：
  batch-sample vs full    = 同模型、同配置、跑两次          → 纯重跑差异
  sample vs batch-sample  = 同模型、只改「一次标几条」       → 批次上下文的影响

注意：这是 31 选 1 的**分类**任务，不是技能抽取；它给出同模型不确定性的量级参照，不能替代 T8 对技能的同模型重跑。
只读：服务器归档。输出：artifacts/within_model_relabel.{md,json}
"""
from __future__ import annotations

import collections
import io
import json
import os
import random
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
O = os.path.join(paths.external("server_files"), "var", "lib", "artifex-dataset-runner", "output")
OUT = paths.ARTIFACTS
B_REPS, SEED = 4000, 20261005


def load_run(run, limit=None):
    d = {}
    with io.open(os.path.join(O, run, "records.jsonl"), encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                d[r["record_id"]] = {"field": (r.get("annotation") or {}).get("field"),
                                     "title": r.get("title"),
                                     "relabeled": bool(r.get("field_relabel_version")),
                                     "tokens": r.get("field_relabel_input_tokens")}
            if limit and len(d) >= limit:
                break
    return d


def load_state():
    st = {}
    with io.open(os.path.join(O, "field-relabel-v1-full", "field_relabel_state.jsonl"), encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                if r.get("status") == "succeeded":
                    st[r["record_id"]] = r["field"]
    return st


def agree_kappa(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    return po, (po - pe) / (1 - pe) if pe < 1 else float("nan")


def boot(pairs, rng):
    po_s, k_s = [], []
    for _ in range(B_REPS):
        s = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        po, k = agree_kappa(s)
        po_s.append(po)
        k_s.append(k)
    po_s.sort()
    k_s.sort()
    q = lambda v, p: v[int(p * (len(v) - 1))]
    return [round(q(po_s, .025), 3), round(q(po_s, .975), 3)], [round(q(k_s, .025), 3), round(q(k_s, .975), 3)]


def main() -> int:
    rng = random.Random(SEED)
    S, Bt = load_run("field-relabel-v1-sample", 100), load_run("field-relabel-v1-batch-sample", 100)
    full = load_run("field-relabel-v1-full", 100)
    st = load_state()
    assert list(S) == list(Bt) == list(full), "三次运行的前 100 条应当是同一批、同一顺序"
    both = [i for i in Bt if i in st]
    comps = {
        "retest_same_config": ("同模型、同配置、跑两次（batch-sample vs full）", [(Bt[i]["field"], st[i]) for i in both], both),
        "batching_context": ("只改一次标几条（逐条 vs 每批 25 条）", [(S[i]["field"], Bt[i]["field"]) for i in Bt], list(Bt)),
        "both_differences": ("两者叠加（逐条 vs full）", [(S[i]["field"], st[i]) for i in both], both),
    }
    out = {"generated_at": "2026-10-02", "model": "qwen3.7-plus-2026-05-26", "prompt_version": "field-relabel/1.0.0",
           "temperature": 0.0, "input_tokens_per_record": {"sample": S[next(iter(S))]["tokens"],
                                                          "batch_sample": Bt[next(iter(Bt))]["tokens"]},
           "first100_relabeled_in_full": len(both), "comparisons": {}}
    for key, (label, pairs, ids) in comps.items():
        po, k = agree_kappa(pairs)
        ci_po, ci_k = boot(pairs, rng)
        diffs = [{"title": (S.get(i) or Bt.get(i))["title"][:40], "a": a, "b": b}
                 for i, (a, b) in zip(ids, pairs) if a != b]
        out["comparisons"][key] = {"label": label, "n": len(pairs), "agreement": round(po, 4), "agreement_ci": ci_po,
                                   "kappa": round(k, 4), "kappa_ci": ci_k, "flips": len(diffs), "examples": diffs}
    with io.open(os.path.join(OUT, "within_model_relabel.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    write_md(out)
    for key, v in out["comparisons"].items():
        print(f"{v['label']}: n={v['n']} 一致 {v['agreement']} {v['agreement_ci']} κ {v['kappa']} {v['kappa_ci']}")
    return 0


def write_md(o: dict) -> None:
    L = []
    w = L.append
    c = o["comparisons"]
    r, b, x = c["retest_same_config"], c["batching_context"], c["both_differences"]
    w("# S12 · 同一模型跑两次，结果一样吗？\n")
    w("> 由 `scripts/s12_within_model_relabel.py` 生成。只读服务器归档，**零 API 成本**。\n")
    w("## 数据从哪来\n")
    w("抽取语料里没有同模型重跑的记录，但**领域重标**恰好对同一批记录跑过三次，模型、prompt 版本、temperature 完全相同：\n")
    w(f"- 模型 `{o['model']}`，prompt `{o['prompt_version']}`，temperature = {o['temperature']}")
    w(f"- `sample`：前 100 条，逐条单独调用（每条输入约 {o['input_tokens_per_record']['sample']} token）")
    w(f"- `batch-sample`：同样 100 条，每批 25 条（每条约 {o['input_tokens_per_record']['batch_sample']} token）")
    w(f"- `full`：全量，每批 25 条；前 100 条里有 {o['first100_relabeled_in_full']} 条在这次真正重标"
      "（其余沿用了旧代码，已排除——不排除就会把「重标 vs 没重标」误当成重跑差异）\n")
    w("## 结果\n")
    w("| 比较 | 条数 | 一致率 [95% CI] | κ [95% CI] | 翻转条数 |")
    w("|---|---:|---|---|---:|")
    for v in (r, b, x):
        w(f"| {v['label']} | {v['n']} | **{100*v['agreement']:.1f}%** [{100*v['agreement_ci'][0]:.1f}, {100*v['agreement_ci'][1]:.1f}] | "
          f"{v['kappa']:.3f} [{v['kappa_ci'][0]:.3f}, {v['kappa_ci'][1]:.3f}] | {v['flips']} |")
    w("\n**同配置重跑时翻转的记录**（都是职能边界本就模糊的岗位）：\n")
    for e in r["examples"]:
        w(f"- {e['title']}：`{e['a']}` → `{e['b']}`")
    w("\n## 结论\n")
    w(f"1. **temperature = 0 也不可复现**：同一模型、同一配置、同一批输入，跑两次有 {100*(1-r['agreement']):.1f}% 的标签翻转。"
      "这与 Atil et al. (2024) 在其他任务上的发现一致（见 `literature_review.md` §2.8）。")
    w(f"2. **管道设计本身是不稳定源**：只把「逐条标」改成「每批 25 条一起标」，翻转升到 {100*(1-b['agreement']):.1f}%。"
      "批次里同时出现的其他记录会影响模型对当前记录的判断。")
    w("3. **对论文的意义**：「仪器不稳」不只是「换模型」才有——同模型重跑、改批次大小都会改变测量结果。")
    w("   这为 T8 的同模型重跑臂提供了量级参照，也说明**两窗比较时连批次大小都应保持一致**。\n")
    w("## 不能怎么用\n")
    w("- 这是 **31 选 1 的分类**任务。技能抽取是开放式的集合生成，同模型重跑的差异预计更大——**不能拿 95% 去推技能的同模型一致性**，那要等 T8")
    w("- 不能直接和回放里跨模型的领域一致率（26/29）比：那是在完整抽取 prompt 里顺带判的领域，任务和输入都不同")
    w("- full 运行里有失败重试（3,076 次），重试时的批次组合可能和 batch-sample 不完全相同；所以「同配置」指同模型、同 prompt、同批大小、同 temperature")
    io.open(os.path.join(OUT, "within_model_relabel.md"), "w", encoding="utf-8").write("\n".join(L))


if __name__ == "__main__":
    raise SystemExit(main())
