# -*- coding: utf-8 -*-
"""E04 · 构建分析用数据集（带工资的分析样本）。面板（e20）和全部分析都从它出发。

样本：数据分析.csv 来源、工资可解析为月薪、由同一模型（deepseek-v4-flash）抽取、等级有效的招聘。
变量：
  工资        log 月薪中点（上下限的几何平均）、log 下限、log 上限、原始格式
  地点        城市（「-」前）、是否「异地招聘」
  行业        原始数据的行业字段（15 类，均衡抽样时用的分层变量）
  模型变量    岗位领域（31 类）、等级（5 级）、技能（10 类计数、必需 / 加分、AI、编程）
  原文要求    学历门槛、经验年限、年龄上限、性别限定、外貌、户籍（正则提取，见 extraction_spotcheck.md 抽检）
  人工对照    界面提交的复核等级（复核模式，有锚定，只作对照）
  抽样设计    是否在 T5 盲标集、T5 的入样概率（按 T5 原抽样设计重建并核对）、是否在 4B 训练集
输出（只在本地）：
  data/analysis_dataset.jsonl       分析用数据（不含 JD 原文、不含公司名）
  outputs/sample_flow.md            样本流失表
  outputs/data_dictionary.md        变量说明
  outputs/descriptives.{md,json}    描述统计
  data/extraction_spotcheck.md      原文要求提取的 100 条抽检清单（供人工核对；带 JD 片段，不入库）
只读：原始输入、语料快照、标注数据库导出、T5 索引、4B 切分文件（路径见 epaths.py）。
原文要求的抽检清单带 JD 片段，写到 data/ 下，不入库。
"""
from __future__ import annotations

import collections
import hashlib
import io
import json
import math
import os
import random
import re
import statistics
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import epaths  # noqa: E402
from epaths import CORPUS, DB, RAW, T5_INDEX  # noqa: E402
from ewage import monthly_wage  # noqa: E402

OUT, DATA = epaths.OUT, epaths.DATA
MODEL = "deepseek-v4-flash"
LEVELS = ("intern", "junior", "intermediate", "senior", "expert")
SKILL_CATS = ("soft_skill", "engineering_practice", "data_engineering", "programming_language", "framework",
              "database", "ai_foundation", "ai_application", "iot", "cloud_native")
T5_SEED, T5_N = 20261003, 300                     # 与 CS 论文 s6 的 T5 抽样设计一致

# —— 原文要求的正则 ——
CN = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
NUM = r"(\d{1,2}|[一两二三四五六七八九十])"
EDU_LEVEL = {"初中": 1, "高中": 2, "中专": 2, "中技": 2, "技校": 2, "大专": 3, "专科": 3, "高职": 3,
             "本科": 4, "学士": 4, "硕士": 5, "研究生": 5, "博士": 6}
EDU_WORD = "博士|硕士|研究生|本科|学士|大专|专科|高职|中专|中技|技校|高中|初中"
EDU_REQ = [re.compile(rf"({EDU_WORD})\s*(?:学历|学位)?\s*(?:及|或)?\s*以上"),
           re.compile(rf"(?:学历|学位)\s*(?:要求)?\s*[:：]?\s*({EDU_WORD})"),
           re.compile(rf"({EDU_WORD})\s*(?:学历|学位)")]
EDU_OR = re.compile(rf"({EDU_WORD})\s*(?:或|/|、)\s*(?:{EDU_WORD})\s*(?:学历|学位)")   # 「硕士或博士学位」取较低的那个
EDU_PREF = re.compile(rf"({EDU_WORD})[^，。；;\n]{{0,6}}优先")
EDU_NONE = re.compile(r"学历不限|不限学历")
EXP_RANGE = re.compile(rf"{NUM}\s*(?:-|—|~|～|至|到)\s*{NUM}\s*年[^，。；;\n]{{0,6}}(?:经验|工作|相关|从业)")
EXP_MIN = [re.compile(rf"{NUM}\s*年\s*(?:及|或)?\s*以上[^，。；;\n]{{0,8}}(?:经验|工作|从业)"),
           re.compile(rf"(?:经验|工作年限|从业)\s*[:：]?\s*{NUM}\s*年"),
           re.compile(rf"{NUM}\s*年\s*(?:以上)?\s*(?:相关|工作|行业|从业)\s*(?:工作)?\s*经验")]
EXP_NONE = re.compile(r"经验不限|不限经验|无经验|零经验|无需经验|接受小白|应届|在校生")
AGE_MAX = re.compile(r"(\d{2})\s*(?:周)?岁\s*(?:以下|以内|之内|及以下)")
AGE_RANGE = re.compile(r"(?:年龄|年纪)[^。；;，\n]{0,8}?(\d{2})\s*(?:周岁|岁)?\s*(?:-|—|~|～|至|到)\s*(\d{2})\s*(?:周)?岁")
GENDER_LIMIT = re.compile(r"(?:限|仅限|只限|要求)\s*(?:男|女)(?:性|生)?|(?:男|女)(?:性|生)?\s*(?:优先|限定)|性别\s*[:：]?\s*(?:男|女)(?!女不限)")
APPEAR = re.compile(r"形象(?:好|佳)|五官端正|气质佳|身高\s*\d{3}")
HUKOU = re.compile(r"(?:本地|当地)户(?:口|籍)")


def num(s: str) -> int:
    return int(s) if s.isdigit() else CN[s]


def edu_requirement(t: str):
    req = [EDU_LEVEL[m.group(1)] for rx in EDU_REQ + [EDU_OR] for m in rx.finditer(t)
           if "优先" not in t[m.end():m.end() + 4]]
    pref = [EDU_LEVEL[m.group(1)] for m in EDU_PREF.finditer(t)]
    if req:
        return min(req), (max(pref) if pref else None)
    if EDU_NONE.search(t):
        return 0, (max(pref) if pref else None)
    return None, (max(pref) if pref else None)


def exp_requirement(t: str):
    """最少经验年限。写了「优先」的不算要求；有多处要求时取最大的那个
    （「3 年以上工作经验，其中 1 年以上管理经验」的硬门槛是 3 年）；区间取下限。"""
    hits = [m for m in EXP_RANGE.finditer(t)] + [m for rx in EXP_MIN for m in rx.finditer(t)]
    vals = [num(m.group(1)) for m in hits if "优先" not in t[m.end():m.end() + 8]]
    vals = [v for v in vals if 0 <= v <= 20]
    if vals:
        return max(vals)
    return 0 if EXP_NONE.search(t) else None


def age_limit(t: str):
    hi = [int(m.group(1)) for m in AGE_MAX.finditer(t)] + [int(m.group(2)) for m in AGE_RANGE.finditer(t)]
    hi = [v for v in hi if 18 <= v <= 65]
    return min(hi) if hi else None


def jp_hash(jp: dict) -> str:
    return hashlib.sha256(json.dumps(jp, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def hash_from_corpus(r: dict) -> str:
    cr = r.get("cleaning_result") or {}
    return jp_hash({"cleaning_schema_version": cr.get("schema_version"), "normalized_title": cr.get("normalized_title"),
                    "segments": [{"segment_id": s.get("segment_id"), "kind": s.get("kind"), "text": s.get("text")}
                                 for s in (cr.get("segments") or [])]})


def hash_from_msgs(o: dict) -> str:
    u = next(m["content"] for m in o["messages"] if m["role"] == "user")
    return jp_hash(json.loads(u.split("\n", 1)[1])["job_posting"])


def proportional_alloc(sizes: dict, n: int) -> dict:
    """与 CS 论文 s6 相同的最大余数法（每层至少 1 条）。"""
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


def train_split_hashes() -> set:
    wx = epaths.SPLIT_4B_DIR
    arch = next(d for d in os.listdir(wx) if d.startswith("\u5f52") and os.path.isdir(os.path.join(wx, d)))
    hs = set()
    for line in io.open(os.path.join(wx, arch, "train.jsonl"), encoding="utf-8"):
        if line.strip():
            hs.add(hash_from_msgs(json.loads(line)))
    return hs


def human_levels() -> dict:
    """界面提交的复核：record_id -> (人工等级, 当时展示的模型等级)，同一记录取最早的一次。"""
    task_rec = {}
    for line in io.open(os.path.join(DB, "task.jsonl"), encoding="utf-8"):
        t = json.loads(line)
        rid = (t.get("data") or {}).get("record_id")
        if rid:
            task_rec[t["id"]] = rid

    def first_choice(res, name):
        for x in res:
            if x.get("from_name") == name:
                c = (x.get("value") or {}).get("choices") or []
                if c:
                    return c[0]
        return None

    best = {}
    for line in io.open(os.path.join(DB, "task_completion.jsonl"), encoding="utf-8"):
        if not line.strip():
            continue
        c = json.loads(line)
        res = c.get("result") or []
        ui = any(x.get("origin") is not None for x in res) or c.get("draft_created_at") or c.get("parent_prediction_id") is not None
        rid = task_rec.get(c.get("task_id"))
        if not ui or c.get("was_cancelled") or not rid:
            continue
        h = first_choice(res, "level")
        m = first_choice(((c.get("prediction") or {}).get("result")) or [], "level")
        key = str(c.get("created_at"))
        if h in LEVELS and (rid not in best or key < best[rid][0]):
            best[rid] = (key, h, m if m in LEVELS else None)
    return {rid: (h, m) for rid, (_, h, m) in best.items()}


def main() -> int:
    items = json.load(io.open(RAW, encoding="utf-8"))["items"]
    raw = {i["id"]: i for i in items}
    corpus = {}
    with io.open(CORPUS, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                corpus[r["record_id"]] = r

    # —— 重建 T5 的抽样设计，并核对与实际抽出的 300 条完全一致 ——
    train = train_split_hashes()
    pool = [rid for rid, r in corpus.items()
            if r.get("dataset_type") in ("dev_candidate", "test_candidate") and hash_from_corpus(r) not in train]
    strata = collections.defaultdict(list)
    for rid in pool:
        strata[corpus[rid].get("industry") or "未知"].append(rid)
    alloc = proportional_alloc({k: len(v) for k, v in strata.items()}, T5_N)
    rng = random.Random(T5_SEED)
    t5_rebuilt = []
    for k in sorted(strata):
        t5_rebuilt += sorted(rng.sample(sorted(strata[k]), alloc[k]))
    t5_actual = {json.loads(l)["record_id"] for l in io.open(T5_INDEX, encoding="utf-8") if l.strip()}
    assert set(t5_rebuilt) == t5_actual, "T5 抽样设计重建失败：与实际的 300 条不一致"
    pi_t5 = {rid: alloc[h] / len(strata[h]) for h in strata for rid in strata[h]}

    humans = human_levels()

    # —— 样本流失 ——
    flow = [("原始输入（两个来源）", len(items))]
    csv = [i for i in items if i["source"] == "数据分析.csv"]
    flow.append(("来源为数据分析.csv", len(csv)))
    with_sal = [i for i in csv if i.get("salary")]
    flow.append(("有工资字段", len(with_sal)))
    parsed = []
    for i in with_sal:
        w = monthly_wage(str(i["salary"]))
        if w and w[0] > 0 and w[1] >= w[0]:
            parsed.append((i, w))
    flow.append(("工资可解析为月薪（千/月、万/月、万/年）", len(parsed)))
    rec_by_raw = {r["raw_job_id"]: r for r in corpus.values()}
    joined = [(i, w, rec_by_raw[i["id"]]) for i, w in parsed if i["id"] in rec_by_raw]
    flow.append(("能对上语料快照（有大模型抽取结果）", len(joined)))
    same = [(i, w, r) for i, w, r in joined if r.get("model_name") == MODEL]
    flow.append((f"由同一模型（{MODEL}）抽取", len(same)))
    final = [(i, w, r) for i, w, r in same if (r.get("annotation") or {}).get("level") in LEVELS]
    flow.append(("等级有效（分析样本）", len(final)))

    rows, texts = [], {}
    for i, (lo, hi), r in final:
        a = r.get("annotation") or {}
        t = str(i.get("raw_text") or "")
        skills = a.get("skills") or []
        cats = collections.Counter(s.get("category") for s in skills)
        edu_req, edu_pref = edu_requirement(t)
        rid = r["record_id"]
        hl = humans.get(rid)
        rows.append({
            "record_id": rid,
            "y": round((math.log(lo) + math.log(hi)) / 2, 6), "y_lo": round(math.log(lo), 6), "y_hi": round(math.log(hi), 6),
            "wage_lo": round(lo, 1), "wage_hi": round(hi, 1), "salary_format": re.sub(r"\d+(\.\d+)?", "N", str(i["salary"])),
            "city": str(i.get("location") or "").split("-")[0], "remote_hire": str(i.get("location") or "") == "异地招聘",
            "industry": i.get("industry"), "field": a.get("field"), "level": a.get("level"),
            "n_skills": len(skills), "n_required": sum(1 for s in skills if s.get("requirement_type") == "required"),
            "n_preferred": sum(1 for s in skills if s.get("requirement_type") == "preferred"),
            **{f"n_{c}": cats.get(c, 0) for c in SKILL_CATS},
            "has_ai": int(cats.get("ai_foundation", 0) + cats.get("ai_application", 0) > 0),
            "has_programming": int(cats.get("programming_language", 0) > 0),
            "skill_names": sorted({(s.get("name") or "").strip().lower() for s in skills if (s.get("name") or "").strip()}),
            "edu_req": edu_req, "edu_pref": edu_pref, "exp_years_min": exp_requirement(t), "age_max": age_limit(t),
            "gender_limit": int(bool(GENDER_LIMIT.search(t))), "appearance": int(bool(APPEAR.search(t))),
            "hukou": int(bool(HUKOU.search(t))),
            "human_level_ui": hl[0] if hl else None, "model_level_shown": hl[1] if hl else None,
            "dataset_type": r.get("dataset_type"), "in_t5": int(rid in t5_actual), "pi_t5": round(pi_t5.get(rid, 0.0), 8),
            "in_t5_frame": int(rid in pi_t5), "in_4b_train": int(hash_from_corpus(r) in train),
        })
        texts[rid] = t

    os.makedirs(DATA, exist_ok=True)
    with io.open(os.path.join(DATA, "analysis_dataset.jsonl"), "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    write_outputs(rows, flow, texts, alloc, strata)
    print(f"analysis sample: {len(rows):,} | T5 rebuilt OK (300) | in T5: {sum(r['in_t5'] for r in rows)} | "
          f"human UI level: {sum(1 for r in rows if r['human_level_ui'])}")
    return 0


def share(rows, key, cond=lambda v: v is not None):
    return sum(1 for r in rows if cond(r[key])) / len(rows)


def write_outputs(rows, flow, texts, alloc, strata):
    n = len(rows)
    # 样本流失
    L = ["# E04 · 样本流失表\n", "> 由 `scripts/e04_build_dataset.py` 生成。\n", "| 步骤 | 剩余条数 |", "|---|---:|"]
    L += [f"| {k} | {v:,} |" for k, v in flow]
    io.open(os.path.join(OUT, "sample_flow.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")

    # 描述统计
    ys = sorted(math.exp(r["y"]) for r in rows)
    lv = collections.Counter(r["level"] for r in rows)
    edu = collections.Counter(r["edu_req"] for r in rows)
    exp_ = [r["exp_years_min"] for r in rows if r["exp_years_min"] is not None]
    desc = {
        "n": n, "monthly_wage_median": round(statistics.median(ys)), "monthly_wage_p10_p90": [round(ys[n // 10]), round(ys[9 * n // 10])],
        "level_share": {k: round(lv.get(k, 0) / n, 4) for k in LEVELS},
        "skills_per_posting_mean": round(statistics.mean(r["n_skills"] for r in rows), 2),
        "required_share_of_skills": round(sum(r["n_required"] for r in rows) / max(1, sum(r["n_skills"] for r in rows)), 4),
        "has_ai_share": round(share(rows, "has_ai", lambda v: v == 1), 4),
        "has_programming_share": round(share(rows, "has_programming", lambda v: v == 1), 4),
        "edu_req_found_share": round(share(rows, "edu_req"), 4),
        "edu_req_dist": {str(k): round(v / n, 4) for k, v in sorted(edu.items(), key=lambda kv: (kv[0] is None, kv[0] or 0))},
        "exp_found_share": round(len(exp_) / n, 4), "exp_years_median_when_found": statistics.median(exp_) if exp_ else None,
        "age_limit_share": round(share(rows, "age_max"), 4), "gender_limit_share": round(share(rows, "gender_limit", lambda v: v == 1), 4),
        "appearance_share": round(share(rows, "appearance", lambda v: v == 1), 4), "hukou_share": round(share(rows, "hukou", lambda v: v == 1), 4),
        "human_level_ui_n": sum(1 for r in rows if r["human_level_ui"]), "in_t5_n": sum(r["in_t5"] for r in rows),
        "in_t5_frame_n": sum(r["in_t5_frame"] for r in rows), "in_4b_train_n": sum(r["in_4b_train"] for r in rows),
        "cities": len(set(r["city"] for r in rows)), "fields": len(set(r["field"] for r in rows)),
        "t5_design": {"strata": len(strata), "alloc": alloc},
    }
    json.dump(desc, io.open(os.path.join(OUT, "descriptives.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    EDU_NAME = {"0": "不限", "1": "初中", "2": "高中/中专", "3": "大专", "4": "本科", "5": "硕士", "6": "博士", "None": "未写明"}
    L = ["# E4 · 描述统计（分析样本）\n", f"> 由 `scripts/e4_build_dataset.py` 生成。分析样本 {n:,} 条。\n",
         "| 指标 | 数值 |", "|---|---:|",
         f"| 月薪中位数（区间中点） | {desc['monthly_wage_median']:,} 元 |",
         f"| 月薪 P10–P90 | {desc['monthly_wage_p10_p90'][0]:,}–{desc['monthly_wage_p10_p90'][1]:,} 元 |",
         f"| 每条技能数（均值） | {desc['skills_per_posting_mean']} |",
         f"| 技能中「必需」占比 | {100 * desc['required_share_of_skills']:.1f}% |",
         f"| 含 AI 类技能 | {100 * desc['has_ai_share']:.1f}% |", f"| 含编程语言 | {100 * desc['has_programming_share']:.1f}% |",
         f"| 原文写明学历要求 | {100 * desc['edu_req_found_share']:.1f}% |",
         f"| 原文写明经验年限 | {100 * desc['exp_found_share']:.1f}%（写明的中位 {desc['exp_years_median_when_found']} 年） |",
         f"| 有年龄上限 | {100 * desc['age_limit_share']:.1f}% |", f"| 有性别限定 | {100 * desc['gender_limit_share']:.1f}% |",
         f"| 外貌要求 / 户籍要求 | {100 * desc['appearance_share']:.1f}% / {100 * desc['hukou_share']:.1f}% |",
         f"| 有界面提交的人工复核等级 | {desc['human_level_ui_n']:,} 条 |",
         f"| 在 T5 盲标集 / 在 T5 抽样框 | {desc['in_t5_n']} / {desc['in_t5_frame_n']:,} 条 |",
         f"| 在 4B 训练集 | {desc['in_4b_train_n']:,} 条 |", "",
         "**等级分布（模型）**：" + "；".join(f"{k} {100 * v:.1f}%" for k, v in desc["level_share"].items()), "",
         "**学历门槛分布**：" + "；".join(f"{EDU_NAME[k]} {100 * v:.1f}%" for k, v in desc["edu_req_dist"].items())]
    io.open(os.path.join(OUT, "descriptives.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")

    # 变量说明
    D = ["# E4 · 变量说明（data/analysis_dataset.jsonl）\n", "> 每行一条招聘。不含 JD 原文和公司名。\n",
         "| 变量 | 含义 |", "|---|---|",
         "| `record_id` | 语料记录编号，可对回 CS 论文的语料和标注 |",
         "| `y` / `y_lo` / `y_hi` | log 月薪：区间中点（几何平均）/ 下限 / 上限；年薪按 12 个月折算 |",
         "| `wage_lo` / `wage_hi` / `salary_format` | 月薪上下限（元）与原始格式（千/月、万/月、万/年） |",
         "| `city` / `remote_hire` | 城市（原字段「-」前的部分）；是否为「异地招聘」 |",
         "| `industry` | 原始数据的行业字段（15 类，也是均衡抽样和 T5 分层用的变量） |",
         "| `field` / `level` | 大模型给的岗位领域（31 类）与等级（5 级） |",
         "| `n_skills` / `n_required` / `n_preferred` | 技能总数、必需、加分 |",
         "| `n_<类别>` | 10 个技能类别各自的个数（schema 1.2.0） |",
         "| `has_ai` / `has_programming` | 是否含 AI 类（ai_foundation 或 ai_application）/ 编程语言类技能 |",
         "| `skill_names` | 技能名（小写去重），留作后续重新分组 |",
         "| `edu_req` | 原文的最低学历要求：0 不限，1 初中，2 高中/中专，3 大专，4 本科，5 硕士，6 博士；未写明为空 |",
         "| `edu_pref` | 写了「优先」的学历（最高的那个） |",
         "| `exp_years_min` | 原文要求的最少经验年限；写「应届/经验不限」为 0；未写明为空 |",
         "| `age_max` | 原文的年龄上限（如「35 岁以下」）；未写明为空 |",
         "| `gender_limit` / `appearance` / `hukou` | 是否有性别限定 / 外貌要求 / 户籍要求（0/1） |",
         "| `human_level_ui` / `model_level_shown` | 界面提交的人工复核等级 / 复核时展示的模型等级（复核模式，有锚定） |",
         "| `dataset_type` | 语料里的数据集类型 |",
         "| `in_t5` / `pi_t5` / `in_t5_frame` | 是否在 T5 盲标集 / 按 T5 原设计算出的入样概率 / 是否在 T5 抽样框内 |",
         "| `in_4b_train` | 是否在 4B 模型的训练集里 |"]
    io.open(os.path.join(OUT, "data_dictionary.md"), "w", encoding="utf-8").write("\n".join(D) + "\n")

    # 抽检清单：随机 100 条，列出提取结果和命中的原文片段
    rng = random.Random(20261009)
    sample = rng.sample(rows, 100)
    S = ["# E4 · 原文要求提取的抽检清单（100 条，随机抽取）\n",
         "> 请逐条核对：提取值和原文是否一致。在「核对」一栏填 ✅ 或写出正确值。只在本地使用。\n",
         "| # | record_id | 学历 | 经验 | 年龄上限 | 原文片段 | 核对 |", "|---:|---|---|---|---|---|---|"]
    for k, r in enumerate(sample, 1):
        t = texts[r["record_id"]].replace("\n", " ").replace("|", "／")
        hits = []
        for rx in [EDU_REQ[0], EDU_REQ[1], EDU_REQ[2], EDU_NONE, EXP_RANGE, EXP_MIN[0], EXP_MIN[1], EXP_MIN[2], EXP_NONE, AGE_MAX, AGE_RANGE]:
            m = rx.search(t)
            if m:
                hits.append(t[max(0, m.start() - 8):m.end() + 8])
        snip = " … ".join(dict.fromkeys(hits))[:160] or t[:120]
        S.append(f"| {k} | `{r['record_id']}` | {r['edu_req']} | {r['exp_years_min']} | {r['age_max']} | {snip} | |")
    io.open(os.path.join(DATA, "extraction_spotcheck.md"), "w", encoding="utf-8").write("\n".join(S) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
