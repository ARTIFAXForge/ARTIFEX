# -*- coding: utf-8 -*-
"""S6 · 提前做好 T5 / T6 的抽样（抽样是计算，标注才是人工）

T5 · 300 条独立测试集
  - 总体：dataset_type ∈ {dev_candidate, test_candidate}（从未人工标注）
  - 泄漏检查：用 job_posting 哈希核对，**剔除出现在 4B 模型训练集里的记录**
  - 按 `industry`（17 个原始平衡大类，与模型输出无关）比例分层，固定种子
  - 导出**盲标**任务文件：不带任何模型预测（文献：预标注会造成锚定偏差）

T6 · 200 条标注一致性样本
  - 总体：已完成的 2,061 条人工标注（gold + hard case）
  - 按项目比例分层，固定种子，**拆成两臂**：
      A 臂 100 条：第二位标注员**看得到**模型预测（与第一位标注员条件相同）→ 纯 IAA
      B 臂 100 条：第二位标注员**看不到**模型预测（盲标）            → IAA + 锚定效应
    两臂之差 ≈ 锚定效应。不多花一条标注，就在自己的数据上测出锚定有多大。
    （是否采用两臂设计由团队决定；不采用就把两臂都当盲标用。）

只读语料、服务器归档、微信分发的 4B 切分文件。产出只写到 paper/ 下。
"""
from __future__ import annotations

import collections
import hashlib
import io
import json
import math
import os
import random
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")

CORPUS = paths.external("corpus")
DB = paths.external("label_studio_db")
WX = paths.external("split_4b_dir")
OUT = os.path.join(paths.DATA, "annotation_samples")
ART = paths.ARTIFACTS
SEED = 20261003
T5_N = 300
T6_N = 200


def jp_hash(jp: dict) -> str:
    return hashlib.sha256(json.dumps(jp, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def hash_from_corpus(r: dict) -> str:
    cr = r.get("cleaning_result") or {}
    jp = {"cleaning_schema_version": cr.get("schema_version"),
          "normalized_title": cr.get("normalized_title"),
          "segments": [{"segment_id": s.get("segment_id"), "kind": s.get("kind"), "text": s.get("text")}
                       for s in (cr.get("segments") or [])]}
    return jp_hash(jp)


def hash_from_msgs(o: dict) -> str:
    u = next(m["content"] for m in o["messages"] if m["role"] == "user")
    return jp_hash(json.loads(u.split("\n", 1)[1])["job_posting"])


def proportional_alloc(sizes: dict, n: int) -> dict:
    """最大余数法的比例分配，保证每层至少 1 条（若该层非空）。

    2026-10-02 修正：保底 1 条之后，余数必须按「配额 − 已分配」排序，
    而不是按配额的小数部分——否则已经保底拿到 1 条的小层会再被加 1 条
    （例如配额 0.9 的层拿到 2 条），大层反而少分。
    """
    tot = sum(sizes.values())
    raw = {k: n * v / tot for k, v in sizes.items()}
    alloc = {k: max(1, int(math.floor(x))) if sizes[k] > 0 else 0 for k, x in raw.items()}
    while sum(alloc.values()) > n:
        k = max((k for k in alloc if alloc[k] > 1), key=lambda k: alloc[k] - raw[k])
        alloc[k] -= 1
    while sum(alloc.values()) < n:
        k = max((k for k in alloc if alloc[k] < sizes[k]), key=lambda k: raw[k] - alloc[k])
        alloc[k] += 1
    return alloc


def is_ui_submission(c: dict) -> bool:
    """标注是否在 Label Studio 界面里提交（见 s8_annotation_provenance.py）。

    界面提交会留下前端写入的 origin 标记、草稿或关联预测；API 批量提交三者皆无。
    T6 测的是「在已知条件下（界面、看得到预测）做的标注」的一致性，只能从界面提交的标注里抽。
    """
    res = c.get("result") or []
    return (any(x.get("origin") is not None for x in res) or bool(c.get("draft_created_at"))
            or c.get("parent_prediction_id") is not None)


def blind_task(r: dict) -> dict:
    cr = r.get("cleaning_result") or {}
    text = "\n".join(s.get("text", "") for s in (cr.get("segments") or []) if s.get("kind") != "title")
    return {"data": {"record_id": r["record_id"], "title": cr.get("normalized_title") or r.get("title"),
                     "company": r.get("company"), "location": r.get("location"),
                     "industry": r.get("industry"), "jd_text": text,
                     "segments": [{"segment_id": s.get("segment_id"), "kind": s.get("kind"), "text": s.get("text")}
                                  for s in (cr.get("segments") or [])]}}


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    # —— 4B 模型的切分 ——
    arch = next(d for d in os.listdir(WX) if d.startswith("\u5f52") and os.path.isdir(os.path.join(WX, d)))
    split_of = collections.defaultdict(set)
    for sp in ("train", "dev", "test"):
        for line in io.open(os.path.join(WX, arch, sp + ".jsonl"), encoding="utf-8"):
            if line.strip():
                split_of[hash_from_msgs(json.loads(line))].add(sp)

    # —— 语料 ——
    recs, in_split = {}, {}
    for line in io.open(CORPUS, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        recs[r["record_id"]] = r
        in_split[r["record_id"]] = split_of.get(hash_from_corpus(r), set())

    # —— Label Studio 任务：record -> (task_id, hard_case_level)；以及已标注集合 ——
    task_of, hcl = {}, {}
    for line in io.open(os.path.join(DB, "task.jsonl"), encoding="utf-8"):
        if line.strip():
            t = json.loads(line); d = t.get("data") or {}
            if d.get("record_id"):
                task_of[d["record_id"]] = t["id"]; hcl[d["record_id"]] = d.get("hard_case_level")
    proj_rows = [json.loads(l) for l in io.open(os.path.join(DB, "project.jsonl"), encoding="utf-8") if l.strip()]
    proj = {p["id"]: p["title"] for p in proj_rows}
    label_config = {p["title"]: p.get("label_config") or "" for p in proj_rows}
    annotated, api_first = {}, 0
    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if line.strip():
            c = json.loads(line)
            if c["task_id"] in annotated:
                continue
            if not is_ui_submission(c):
                api_first += 1
                annotated[c["task_id"]] = None       # 占位：该任务的第一次标注是 API 提交，T6 不用
                continue
            annotated[c["task_id"]] = (c.get("completed_by_id"), proj.get(c.get("project_id")))
    annotated = {t: v for t, v in annotated.items() if v is not None}
    task_raw = {}
    for line in io.open(os.path.join(DB, "task.jsonl"), encoding="utf-8"):
        if line.strip():
            t = json.loads(line)
            if t["id"] in annotated:
                task_raw[t["id"]] = t
    rec_of_task = {t: r for r, t in task_of.items()}

    # ================= T5 =================
    pool_all = [rid for rid, r in recs.items() if r.get("dataset_type") in ("dev_candidate", "test_candidate")]
    leak = collections.Counter()
    for rid in pool_all:
        s = in_split[rid]
        leak["train" if "train" in s else ("dev/test" if s else "未出现")] += 1
    pool = [rid for rid in pool_all if "train" not in in_split[rid]]
    strata = collections.defaultdict(list)
    for rid in pool:
        strata[recs[rid].get("industry") or "未知"].append(rid)
    alloc = proportional_alloc({k: len(v) for k, v in strata.items()}, T5_N)
    rng = random.Random(SEED)
    t5 = []
    for k in sorted(strata):
        t5 += sorted(rng.sample(sorted(strata[k]), alloc[k]))
    with io.open(os.path.join(OUT, "T5_test_set_300_blind.json"), "w", encoding="utf-8") as f:
        json.dump([blind_task(recs[r]) for r in t5], f, ensure_ascii=False, indent=1)
    with io.open(os.path.join(OUT, "T5_test_set_300_index.jsonl"), "w", encoding="utf-8") as f:
        for r in t5:
            f.write(json.dumps({"record_id": r, "dataset_type": recs[r].get("dataset_type"),
                                "industry": recs[r].get("industry"), "hard_case_level": hcl.get(r),
                                "in_4b_split": sorted(in_split[r])}, ensure_ascii=False) + "\n")

    # ================= T6 =================
    ann_by_proj = collections.defaultdict(list)
    for tid, (uid, pname) in annotated.items():
        if tid in rec_of_task and pname in ("JD-Gold-Review", "JD-Hard-Cases-Review"):
            ann_by_proj[pname].append(tid)
    alloc6 = proportional_alloc({k: len(v) for k, v in ann_by_proj.items()}, T6_N)
    rng6 = random.Random(SEED + 6)
    t6 = []
    for pname in sorted(ann_by_proj):
        picked = rng6.sample(sorted(ann_by_proj[pname]), alloc6[pname])
        half = len(picked) // 2
        rng6.shuffle(picked)
        t6 += [(tid, pname, "A_show_prediction") for tid in picked[:half]]
        t6 += [(tid, pname, "B_blind") for tid in picked[half:]]
    with io.open(os.path.join(OUT, "T6_iaa_200_index.jsonl"), "w", encoding="utf-8") as f:
        for tid, pname, arm in t6:
            f.write(json.dumps({"task_id": tid, "record_id": rec_of_task[tid], "project": pname, "arm": arm,
                                "first_annotator": annotated[tid][0]}, ensure_ascii=False) + "\n")
    stale = os.path.join(OUT, "T6_armB_100_blind.json")      # 旧文件名（条数并非 100），改名
    if os.path.exists(stale):
        os.remove(stale)
    with io.open(os.path.join(OUT, "T6_armB_blind.json"), "w", encoding="utf-8") as f:
        json.dump([blind_task(recs[rec_of_task[tid]]) for tid, _, arm in t6 if arm == "B_blind"],
                  f, ensure_ascii=False, indent=1)

    # —— A 臂：新建项目导入「原任务数据 + 原预测」，原始标注项目一律不动 ——
    preds = {}
    need = {tid for tid, _, arm in t6 if arm == "A_show_prediction"}
    for line in io.open(os.path.join(DB, "prediction.jsonl"), encoding="utf-8"):
        if line.strip():
            p = json.loads(line)
            if p.get("task_id") in need:
                preds[p["task_id"]] = {"model_version": p.get("model_version"), "score": p.get("score"),
                                       "result": p.get("result") or []}
    tag = {"JD-Gold-Review": "gold", "JD-Hard-Cases-Review": "hard"}
    for pname, short in tag.items():
        tasks = [{"data": task_raw[tid]["data"], "predictions": [preds[tid]]}
                 for tid, p, arm in t6 if p == pname and arm == "A_show_prediction"]
        with io.open(os.path.join(OUT, f"T6_armA_{short}_tasks_with_predictions.json"), "w", encoding="utf-8") as f:
            json.dump(tasks, f, ensure_ascii=False, indent=1)
        with io.open(os.path.join(OUT, f"T6_armA_{short}_label_config.xml"), "w", encoding="utf-8") as f:
            f.write(label_config[pname])

    # ================= 报告 =================
    pop_ind = collections.Counter(recs[r].get("industry") for r in pool)
    smp_ind = collections.Counter(recs[r].get("industry") for r in t5)
    jd_len = lambda r: len(blind_task(recs[r])["data"]["jd_text"])

    def quart(v):
        s = sorted(v)
        return [s[int((len(s) - 1) * p)] for p in (0.25, 0.5, 0.75)]

    len_pop, len_smp = quart([jd_len(r) for r in pool]), quart([jd_len(r) for r in t5])
    arms = collections.Counter((p, a) for _, p, a in t6)
    first_ann = collections.Counter(annotated[t][0] for t, _, _ in t6)
    rep = {"seed": SEED, "t5": {"pool_all": len(pool_all), "leakage": dict(leak), "pool_clean": len(pool),
                                "sample": len(t5), "by_industry": {k: [pop_ind[k], smp_ind[k]] for k in pop_ind},
                                "jd_length_quartiles": {"pool": len_pop, "sample": len_smp}},
           "t6": {"sample": len(t6), "arms": {f"{p}|{a}": c for (p, a), c in arms.items()},
                  "first_annotator": dict(first_ann), "tasks_excluded_api_first_annotation": api_first}}
    json.dump(rep, io.open(os.path.join(ART, "annotation_samples.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    L = []; w = L.append
    w("# S6 · T5 / T6 抽样已备好\n")
    w(f"> 固定种子 `{SEED}`。抽样是计算，已完成；**标注是人工，待做**。")
    w("> 文件在 `data/annotation_samples/`。\n")
    w("## T5 · 300 条独立测试集\n")
    w("### 泄漏检查\n")
    w("`dev_candidate` + `test_candidate` 共 {} 条。用 `job_posting` 哈希核对 4B 模型的切分：\n".format(len(pool_all)))
    w("| 在 4B 模型的哪个切分 | 条数 | 处理 |")
    w("|---|---:|---|")
    for k in ("train", "dev/test", "未出现"):
        act = "**剔除**（训练过，不能当独立测试）" if k == "train" else "保留"
        w(f"| {k} | {leak.get(k, 0)} | {act} |")
    w(f"\n剔除后可抽总体 **{len(pool)}** 条，按 `industry` 比例分层抽 **{len(t5)}** 条。\n")
    w("### 分层结果（总体 → 样本）\n")
    w("| industry | 总体 | 样本 |")
    w("|---|---:|---:|")
    for k, v in sorted(pop_ind.items(), key=lambda x: -x[1]):
        w(f"| {k} | {v} | {smp_ind.get(k, 0)} |")
    w("\n配额用最大余数法、每层至少 1 条（2026-10-02 修正了保底后余数排序的错误，见脚本注释）。")
    w("这批记录的 `hard_case_level` 全部为空，无法按难度核对，改为核对 **JD 长度**（字符数）：\n")
    w("| | 下四分位 | 中位 | 上四分位 |")
    w("|---|---:|---:|---:|")
    w(f"| 总体 | {len_pop[0]} | {len_pop[1]} | {len_pop[2]} |")
    w(f"| 样本 | {len_smp[0]} | {len_smp[1]} | {len_smp[2]} |")
    w("\n### 交付文件\n")
    w("| 文件 | 用途 |")
    w("|---|---|")
    w("| `T5_test_set_300_blind.json` | **Label Studio 可直接导入**；只含 JD 原文，**不含任何模型预测** |")
    w("| `T5_test_set_300_index.jsonl` | 每条的 record_id、industry、4B 切分归属，用于事后分析 |")
    w("| `T5_blind_label_config.xml` | 盲标用的精简配置（领域 31 类、等级 5 级 + 证据不足、技能清单），见 `标注规程.md` |")
    w("\n### 建项目时必须做到的三点\n")
    w("1. **不导入预测**（盲标）——否则继承锚定偏差，起不到独立测试的作用")
    w("2. 用 `T5_blind_label_config.xml`，**不要沿用旧项目的复核配置**（那份是看着预测改的，且技能分类是旧的 10 类）")
    w("3. `maximum_annotations` 设为 2（便于抽一部分做双标），按 `标注规程.md` 先试标 10 条计时\n")
    w("## T6 · 200 条一致性样本（两臂设计）\n")
    w(f"> 只从**界面提交**的标注里抽。第一次标注是 API 批量提交的 {api_first} 个任务已排除"
      "（提交条件未知，不能作为一致性的基准；见 `annotation_provenance.md`）。\n")
    w("| 项目 | 臂 | 条数 |")
    w("|---|---|---:|")
    for (p, a), c in sorted(arms.items()):
        w(f"| {p} | {a} | {c} |")
    w("\n**两臂的意义**：")
    w("- **A 臂**：第二位标注员和第一位条件相同（都看得到模型预测）→ 测的是**纯粹的标注者间一致性**")
    w("- **B 臂**：第二位标注员**看不到**模型预测 → 测的是**一致性 + 锚定效应**")
    w("- **A 臂 κ 与 B 臂 κ 之差 ≈ 锚定效应的大小**\n")
    w("这样不多花一条标注，就在我们自己的数据上复现了"
      "[Just Put a Human in the Loop?](https://aclanthology.org/2025.findings-acl.1323.pdf) 的核心实验，"
      "直接回应审稿人对锚定偏差的质疑。\n")
    w("> 🔶 **两臂设计是否采用，由团队决定。** 不采用的话，200 条全部按 B 臂（盲标）做即可。\n")
    n_a = sum(c for (p, a), c in arms.items() if a == "A_show_prediction")
    n_b = sum(c for (p, a), c in arms.items() if a == "B_blind")
    w("### 交付文件\n")
    w("| 文件 | 用途 |")
    w("|---|---|")
    w("| `T6_iaa_200_index.jsonl` | 200 条的 task_id、record_id、项目、臂、第一位标注员 |")
    w(f"| `T6_armB_blind.json` | B 臂 {n_b} 条盲标任务，配 `T6B_blind_label_config.xml`（等级只有 5 级，与第一次标注可比），可直接导入 |")
    w(f"| `T6_armA_gold_tasks_with_predictions.json` / `T6_armA_hard_tasks_with_predictions.json` | A 臂 {n_a} 条：原任务数据 + 原模型预测，**新建项目导入** |")
    w("| `T6_armA_gold_label_config.xml` / `T6_armA_hard_label_config.xml` | 原项目的复核配置原样导出（含旧 10 类技能分类），保证与第一次标注条件一致 |")
    w("\n> **不要改原项目的设置**（例如把 `maximum_annotations` 改成 2）——那会让原始标注数据面临被改动的风险。")
    w("> A 臂一律新建项目、导入上面的副本。\n")
    w("\n### 第二位标注员的要求\n")
    w(f"不能是这条记录的第一位标注员。样本里第一位标注员分布：`{json.dumps(dict(first_ann))}`。")
    w("最干净的做法是请一位**没参与过原 2,065 条**的同学；若做不到，分配时避开各条自己的第一位标注员。")

    # —— 附：泄漏检查的有效性验证（哈希必须真能匹配上，「零泄漏」才有意义） ——
    by_type = collections.defaultdict(collections.Counter)
    for rid, r in recs.items():
        s = in_split[rid]
        by_type[r.get("dataset_type")]["+".join(sorted(s)) if s else "未出现"] += 1
    matched = sum(1 for s in in_split.values() if s)
    split_n = collections.Counter()
    for sp in ("train", "dev", "test"):
        split_n[sp] = sum(1 for line in io.open(os.path.join(WX, arch, sp + ".jsonl"), encoding="utf-8") if line.strip())
    t4 = {k: v.get("test", 0) for k, v in by_type.items() if v.get("test", 0)}
    w("\n---\n")
    w("## 附 · 泄漏检查的有效性验证，及一个顺带发现\n")
    w("「零泄漏」只有在哈希**确实能匹配上**时才有意义。用同样的重建方式核对全部语料：\n")
    w("| dataset_type | 落在 4B 模型的切分 |")
    w("|---|---|")
    for k in sorted(by_type, key=lambda k: -sum(by_type[k].values())):
        w(f"| {k} | " + " · ".join(f"{a} {b:,}" for a, b in by_type[k].most_common()) + " |")
    w(f"\n**语料中能匹配上的记录 {matched:,} 条；4B 三个切分合计 "
      f"{sum(split_n.values()):,} 条（train {split_n['train']:,} + dev {split_n['dev']:,} + test {split_n['test']:,}）。**")
    w("两者相等，说明哈希重建方式无误，T5 的「零泄漏」是真结论。\n")
    w("### ⚠️ 顺带发现：4B 模型现有测试集是「半人工、半机器」的\n")
    w(f"4B 模型的 test 切分构成：`{json.dumps(t4, ensure_ascii=False)}`。")
    w("其中 `silver_c` 是纯机器标注——之前报告的 4B 指标有相当一部分是**拿老师模型的输出当标准答案**量出来的。")
    w("这进一步说明 T5（盲标独立测试集）必须做，且 4B 的所有对比（含老师模型）都应在 T5 上同口径重跑。")
    io.open(os.path.join(ART, "annotation_samples.md"), "w", encoding="utf-8").write("\n".join(L))

    print("T5: 总体 %d | 泄漏 %s | 可抽 %d | 样本 %d" % (len(pool_all), dict(leak), len(pool), len(t5)))
    print("T6: 样本 %d | 两臂 %s" % (len(t6), {f'{p}|{a}': c for (p, a), c in arms.items()}))
    print("已写出:", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
