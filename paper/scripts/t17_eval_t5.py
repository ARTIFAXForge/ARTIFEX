# -*- coding: utf-8 -*-
"""T17 · 在 T5 盲标测试集上评测各模型（T5 标完、导出后一条命令出结果）

输入：
  --export   T5 项目的 Label Studio JSON 导出（data/annotation_results/ 下）
  预测       data/t17_predictions/*.jsonl  每行 {"record_id", "field", "level", "skills": [{"name", "requirement_type"}]}
             data/t8/runs/*.jsonl          T8 的运行结果（自动识别，"annotation" 字段）
  --build-teacher  从语料取出老师模型（deepseek-v4-flash）在这 300 条上的结果，写入 data/t17_predictions/（不花 API）

指标：
  领域准确率；等级准确率（不含人工判为「证据不足」的记录），再分两档：「写明的」（JD 写了实习、年限或资历词，
  人工按规则判）和「按职责判断的」（都没写，人工按《标注细则》4.5 综合判断；两档由原文自动区分），
  后一档另报人工与各模型的等级分布；「证据不足」记录上各模型给了什么（检验默认居中）；
  按 JD 写明的年限分档的「模型 − 人工」平均等级（**不受锚定影响**地检验两端压缩，对照 level_definition.md）；
  技能 P / R / F1（规范名精确匹配，可选 bge-m3 语义）、漏抽率、多抽率。匹配前，人工答案和模型输出过同一套规范化
  （skill_keys：拆并列和斜杠、去要求语气和程度词、补省略的中心词、系统原有的技能名规范化），标注员不用手工改写法；
  只做大小写和全角半角统一的旧口径也一并报告，说明结论不依赖规范化；
  模型两两比较：领域、等级用精确 McNemar，技能 F1 用配对 bootstrap；
  双标部分：领域、等级的 Cohen's κ（等级再按上面两档各算一次），技能的标注员间 F1；
  试标速度：每位标注员的 lead_time 中位，给出 300 / 200 条的建议。按账号的数据只打印、并写入
  artifacts/t17_annotator_speed.json（已在 .gitignore），不进 t17_results。

用法：python t17_eval_t5.py --export <导出.json> [--semantic]
     python t17_eval_t5.py --build-teacher
     python t17_eval_t5.py --self-test        （合成数据，不写 artifacts）
"""
from __future__ import annotations

import argparse
import collections
import glob
import importlib.util
import io
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile
import unicodedata

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
sys.path.insert(0, paths.BACKEND_SRC)
from artifex.extraction.job_posting import canonicalize_extracted_skill_name  # noqa: E402
from artifex.ontology.skill import normalize_ontology_name  # noqa: E402

CORPUS = paths.external("corpus")
T5_INDEX = os.path.join(W, "data", "annotation_samples", "T5_test_set_300_index.jsonl")
PRED_DIR = os.path.join(W, "data", "t17_predictions")
T8_RUNS = os.path.join(W, "data", "t8", "runs")
MODEL_RUNS = os.path.join(W, "data", "model_runs")      # 本机模型的运行（t31_run_4b.py --export-t17 写出 *.t17.jsonl），已在 .gitignore
OUT = os.path.join(W, "artifacts")
ORDER = {"intern": 0, "junior": 1, "intermediate": 2, "senior": 3, "expert": 4}
INSUFFICIENT = "insufficient_evidence"
SPLIT_RAW = re.compile(r"[\n,，;；、]+")           # 旧口径
SENIORITY = re.compile(r"初级|中级|高级|资深|专家|首席")    # 细则 4.3 的资历词
INTERN_BODY = re.compile(r"实习生|在校实习|每周实习")
B_REPS, SEED = 2000, 20261008

_spec = importlib.util.spec_from_file_location("t8a", os.path.join(W, "scripts", "t8_analyze.py"))
t8a = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t8a)                  # 复用：bucket（年限分档）、semantic_matches（bge-m3 贪心配对）


# ———————————————————————————— 读入 ————————————————————————————

def norm_skill(s: str) -> str:
    """旧口径：只统一大小写、全角半角和空白。"""
    return normalize_ontology_name(s.strip())


# ——— 技能名规范化（人工答案、模型输出、训练词表都用这一套）———
# 标注员只复制含技能的原文短语；拆分、补全、删要求语气和程度词都在这里做，人工答案和模型输出过同一套规则。
# 只动开头、结尾、连接词和固定词表：「强化学习」「会计」「操作系统」「亲和力」「Python数据分析」都不变。
_ACTIONS = ("安装|调试|维修|保养|维护|检修|测试|设计|开发|运维|部署|配置|施工|改造|拆装|校正|校准|组装|装配|检测|检验|操作|"
            "编写|编制|撰写|编辑|制作|整理|分析|统计|采集|处理|管理|规划|策划|实施|执行|优化|搭建|推广|运营|审核|核算|"
            "建模|验证|评估|研发|制定|监控|排查|交付|申报|培训|跟进|对接|采购|销售|调查|调研|组织|协调")
_ACTION_ONLY = re.compile(rf"(?:{_ACTIONS})")
_ACTION_END = re.compile(rf"(?:{_ACTIONS})$")
_DE_BEFORE_ACTION = re.compile(rf"的(?=(?:{_ACTIONS})$)")                                 # 程序的编写 → 程序编写
_SENTENCE = re.compile(r"[\n;；。！!？?]+")
_COMMA = re.compile(r"[,，]+")
_LIST = re.compile(r"[、/]+")                                                            # 斜杠也算并列（模型自己就写 C/C++）
_CONJ = re.compile(r"以及|或者|和|与|及|或")
_CONJ_STOP = {"参与", "给与", "及时", "及格", "涉及", "普及", "和谐", "和平", "亲和", "温和", "柔和", "随和",
              "缓和", "总和", "调和", "平和", "或许", "或缺"}                              # 这些词里的「和、与、及、或」不是连接词
_SUFFIXES = ("口语", "能力", "经验", "管理", "技术", "开发", "知识", "意识", "精神", "思维", "素养", "素质")
_SLASH_NAMES = re.compile(r"TCP/IP|CI/CD|A/B|B/S|C/S|I/O|Pro/E|PL/SQL|LC-MS/MS", re.I)   # 本身就是一个名字，斜杠不拆
_TRAIT_SUFFIXES = ("能力", "意识", "精神", "思维", "素养")
_DEGREE = "较强|很强|良好|优秀|扎实|出色|突出|较好|很好"
_LEAD = (
    re.compile(r"^(?:负责|进行|参与|完成)"),
    re.compile(r"^(?:能够|能|会)?(?:熟练|精通|熟悉|掌握|了解|擅长|善于|具备|具有|拥有|持有)(?:地)?(?:使用|运用|掌握|操作|应用)?"),
    re.compile(r"^(?:使用|运用)"),
    re.compile(rf"^(?:(?:{_DEGREE})的?|(?:丰富|一定|基本|相关)的)"),
    re.compile(r"^有?(?:\d+|[一两二三四五六七八九十半])\+?\s*年(?:以上|及以上|左右)?(?:的)?"),
    re.compile(rf"^有(?=(?:{_DEGREE}|丰富|一定)|.{{2,}}(?:经验|背景|经历|基础)$|.*(?:证|证书|驾照|执照)$)"),   # 「有机化学」不动
)
_TAIL = (re.compile(r"(?:佳|熟练|扎实)$"), re.compile(r"基础$"), re.compile(r"者?优先$"), re.compile(r"及?以上$"),
         re.compile(r"(?<=.{2})等.{0,6}$"))                                              # PPT等办公软件 → PPT
_RELATED_TAIL = re.compile(r"(?<=.{2})相关$")                                              # 财务管理相关（知识）→ 财务管理
_TOOL_SUFFIX = re.compile(r"(?<=[A-Za-z0-9+#.])\s*(?:软件|工具|系统|开发|证书|认证|证)$")   # CAD软件 → CAD
_CERT_SUFFIX = re.compile(r"(?<=.{2})证书$")                                               # 英语六级证书 → 英语六级
_EXPERIENCE = re.compile(r"(?<=.{2})(?:背景|经历)$")                                        # 航天行业背景 → 航天行业经验


def _strip_wrappers(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    for _ in range(3):
        before = s
        s = _DE_BEFORE_ACTION.sub("", s)
        for p in _LEAD:
            m = p.match(s)
            if m and len(s) - m.end() >= 2:
                s = s[m.end():].strip()
        for p in _TAIL:
            m = p.search(s)
            if m and m.start() >= 2:
                s = s[:m.start()].strip()
        if s == before:
            return s
    return s


def _split_conj(s: str) -> list:
    """按「和、与、及、或」拆开；两边都至少 2 个字才拆，「参与」「及时」「亲和」这类词不拆。"""
    parts, start = [], 0
    for m in _CONJ.finditer(s):
        i, j = m.start(), m.end()
        if j - i == 1 and (s[max(i - 1, 0):i + 1] in _CONJ_STOP or s[i:i + 2] in _CONJ_STOP):
            continue
        if len(s[start:i].strip()) < 2 or len(s[j:].strip()) < 2:
            continue
        parts.append(s[start:i])
        start = j
    parts.append(s[start:])
    return [x.strip() for x in parts if x.strip()]


_COMPLETE = _SUFFIXES + ("心", "力", "感", "性", "观", "度")                  # 以这些结尾的已经是完整的词，不补


def _restore_suffix(items: list, conj: bool) -> list:
    """补后面省略的部分：最后一项以「能力、口语、管理……」结尾时，前面缺尾巴的短词补上同样的结尾。
    只补 2–4 个汉字的词（「Excel、沟通能力」不会变成「Excel能力」）；
    单独的动作词（销售、分析）只在用「和、与、及、或」连着、且结尾是「能力」这类时才补
    （「分析和解决问题能力」→ 分析能力；「销售、沟通能力」不变）。"""
    if len(items) < 2:
        return items
    last = items[-1]
    suf = next((x for x in _SUFFIXES if last.endswith(x) and len(last) > len(x)), None)
    if not suf:
        return items
    out = []
    for x in items[:-1]:
        ok = (re.fullmatch(r"[一-鿿]{2,4}", x) and not x.endswith(_COMPLETE)
              and (not _ACTION_ONLY.fullmatch(x) or (conj and suf in _TRAIT_SUFFIXES)))
        out.append(x + suf if ok else x)
    return out + [last]


def _finish(s: str) -> str:
    s = _RELATED_TAIL.sub("", s)
    s = _TOOL_SUFFIX.sub("", s)
    s = _CERT_SUFFIX.sub("", s)
    s = _EXPERIENCE.sub("经验", s)
    return normalize_ontology_name(s) if s.strip() else ""


def skill_keys(entries) -> set:
    """一组技能文本 → 规范化后的技能集合。每条文本内部：
    按句号、分号、换行分句；句内按逗号、顿号、斜杠和「和、与、及、或」拆开；
    去掉要求语气、程度词、年限和「者优先」「等……」；系统原有的技能名规范化（上进心→进取心、X知识→X、Python编程→Python）；
    补省略的部分——前面省略的（「程序的编写、测试」→ 程序测试），后面省略的（「沟通、协调能力」→ 沟通能力）。
    补全只在同一条文本的同一句里做，不跨条目，所以模型输出的一条条技能名之间不会互相拼接。"""
    out = set()
    for e in entries:
        text = _SLASH_NAMES.sub(lambda m: m.group(0).replace("/", "\x00"), unicodedata.normalize("NFKC", str(e)))
        for sentence in _SENTENCE.split(text):
            head = None
            for seg in _COMMA.split(sentence):
                items = []
                for piece in _LIST.split(seg):
                    parts = [canonicalize_extracted_skill_name(_strip_wrappers(x)) for x in _split_conj(piece)]
                    items += _restore_suffix([x for x in parts if x], conj=True)    # 「分析和解决问题能力」「英语或日语口语」
                # 顿号分开的不补后缀：「数据分析、沟通能力」是两个完整的技能，补了会变成「数据分析能力」
                for x in items:
                    if _ACTION_ONLY.fullmatch(x):
                        x = (head or "") + x
                    else:
                        m = _ACTION_END.search(x)
                        head = x[:m.start()] if m and m.start() >= 2 else None
                    k = _finish(x.replace("\x00", "/"))
                    if k:
                        out.add(k)
    return out


def level_basis(meta) -> str:
    """JD 原文写没写等级依据（细则 4.1 前三步：实习、年限、资历词）。
    写了的，人工按规则判，记为 written；都没写的，人工按职责综合判断（细则 4.5），记为 judged。"""
    title, text = meta.get("title") or "", meta.get("jd_text") or ""
    if t8a.s9.bucket(title, text) != "未写年限" or SENIORITY.search(title) or INTERN_BODY.search(text):
        return "written"
    return "judged"


_VOCAB = {}


def train_vocab():
    """4B 模型训练目标里出现过的技能名（规范化后）。用于检验「新技能偏差」。"""
    if "v" not in _VOCAB:
        v = set()
        p = os.path.join(W, "data", "reclassified", "train_all_reclassified.jsonl")
        for line in io.open(p, encoding="utf-8"):
            if line.strip():
                o = json.loads(line)
                a = next((m["content"] for m in o["messages"] if m["role"] == "assistant"), "{}")
                try:
                    d = json.loads(a)
                except ValueError:
                    continue
                v.update(skill_keys(s["name"] for s in d.get("skills") or [] if (s.get("name") or "").strip()))
        _VOCAB["v"] = v
    return _VOCAB["v"]


def _who(a):
    c = a.get("completed_by")
    return c.get("id") if isinstance(c, dict) else c


def parse_export(path):
    """Label Studio JSON 导出 → {record_id: [annotation, ...]}（每人一条，按各自首次提交的时间排序）

    同一人在同一任务上有多条标注（连点两次提交、重做后旧版本还在）时只留最后修改的那条，那是他的最终答案；
    否则同一个人的两条会被当成双标，第一位也会取到旧版本。
    """
    tasks = json.load(io.open(path, encoding="utf-8"))
    out = {}
    for t in tasks:
        rid = (t.get("data") or {}).get("record_id")
        mine = collections.defaultdict(list)
        for a in t.get("annotations") or []:
            if not a.get("was_cancelled"):
                mine[_who(a)].append(a)
        first = {u: min((a.get("created_at") or "", a.get("id") or 0) for a in v) for u, v in mine.items()}
        anns = [max(v, key=lambda a: (a.get("updated_at") or a.get("created_at") or "", a.get("id") or 0))
                for v in mine.values()]
        anns.sort(key=lambda a: first[_who(a)])
        parsed = []
        for a in anns:
            g = {"annotator": a.get("completed_by"), "lead_time": a.get("lead_time")}
            texts = {"skills_required": [], "skills_preferred": []}
            for x in a.get("result") or []:
                fn, v = x.get("from_name"), x.get("value") or {}
                if fn in ("field", "level", "annotator_confidence") and v.get("choices"):
                    g[fn] = v["choices"][0]
                elif fn in texts:
                    texts[fn] += [str(e) for e in v.get("text") or []]
            for fn, entries in texts.items():
                g[fn] = skill_keys(entries)
            g["skills"] = g["skills_required"] | g["skills_preferred"]
            g["skills_raw"] = {norm_skill(s) for e in texts["skills_required"] + texts["skills_preferred"]
                               for s in SPLIT_RAW.split(e) if s.strip()}
            parsed.append(g)
        if rid and parsed:
            out[rid] = parsed
    return out


def merge_extra(gold: dict, extra_paths) -> dict:
    """把双标小项目的标注接在 T5 主项目的标注后面：主项目那条仍是第一位（评测用），小项目那条是第二位（只算一致性）。"""
    for path in extra_paths or []:
        for rid, anns in parse_export(path).items():
            if rid in gold:
                gold[rid] = gold[rid] + anns
    return gold


def parse_export_primary(path):
    """每条只取第一位标注员的结果（T6 B 臂用）。"""
    return {rid: anns[0] for rid, anns in parse_export(path).items()}


def load_predictions():
    preds = {}
    files = [(os.path.basename(p)[:-6], p) for p in sorted(glob.glob(os.path.join(PRED_DIR, "*.jsonl")))]
    files += [(os.path.basename(os.path.dirname(p)) + "_" + os.path.basename(p)[:-len(".t17.jsonl")], p)
              for p in sorted(glob.glob(os.path.join(MODEL_RUNS, "[!_]*", "*.t17.jsonl")))]   # 「_」开头的是作废的运行
    for name, p in files:
        rows = {}
        for line in io.open(p, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                rows[r["record_id"]] = r
        models = collections.Counter(r.get("model") for r in rows.values())
        if len(models) > 1:           # 一份预测只评一个模型：语料里个别条目是备用模型抽的，不算在这个模型头上
            main = models.most_common(1)[0][0]
            print(f"{name}：只评 {main} 的 {models[main]} 条，去掉其他模型的 {dict((m, n) for m, n in models.items() if m != main)}")
            rows = {k: r for k, r in rows.items() if r.get("model") == main}
        preds[name] = rows
    for p in sorted(glob.glob(os.path.join(T8_RUNS, "*.jsonl"))):
        name = "T8_" + os.path.basename(p)[:-6]
        rows = {}
        for line in io.open(p, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r.get("status") == "succeeded":
                    rows[r["record_id"]] = {"record_id": r["record_id"], **r["annotation"]}
        preds[name] = rows
    for name, rows in preds.items():
        for r in rows.values():
            names = [s["name"] for s in r.get("skills") or [] if (s.get("name") or "").strip()]
            r["_skills"] = skill_keys(names)
            r["_skills_raw"] = {norm_skill(n) for n in names}
    return preds


def build_teacher():
    ids = {json.loads(l)["record_id"] for l in io.open(T5_INDEX, encoding="utf-8") if l.strip()}
    os.makedirs(PRED_DIR, exist_ok=True)
    path = os.path.join(PRED_DIR, "teacher_deepseek-v4-flash_prompt1.2.0.jsonl")
    n = 0
    with io.open(path, "w", encoding="utf-8") as f, io.open(CORPUS, encoding="utf-8") as src:
        for line in src:
            if not line.strip():
                continue
            r = json.loads(line)
            if r["record_id"] not in ids:
                continue
            a = r.get("annotation") or {}
            f.write(json.dumps({"record_id": r["record_id"], "model": r.get("model_name"),
                                "prompt_version": r.get("prompt_version"), "field": a.get("field"), "level": a.get("level"),
                                "skills": [{"name": s.get("name"), "requirement_type": s.get("requirement_type")}
                                           for s in a.get("skills") or []]}, ensure_ascii=False) + "\n")
            n += 1
    print(f"老师模型在 T5 上的结果：{n} 条 → {path}")
    print("注意：这是 7 月用 prompt 1.2.0 抽的（领域经另一模型重标为 31 类），与 1.3.x 的命名规则略有差异；论文里写明。")


# ———————————————————————————— 统计 ————————————————————————————

def wilson(k, n, z=1.96):
    if not n:
        return [None, None]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 4), round(c + h, 4)]


def kappa(pairs):
    if not pairs:
        return None
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    return round((po - pe) / (1 - pe), 4) if pe < 1 else None


def mcnemar(b, c):
    m = b + c
    if m == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(math.comb(m, i) for i in range(k + 1)) / 2 ** m)


def prf(gold_sets, pred_sets):
    tp = sum(len(g & p) for g, p in zip(gold_sets, pred_sets))
    fp = sum(len(p - g) for g, p in zip(gold_sets, pred_sets))
    fn = sum(len(g - p) for g, p in zip(gold_sets, pred_sets))
    P = tp / (tp + fp) if tp + fp else 0.0
    R = tp / (tp + fn) if tp + fn else 0.0
    return {"precision": round(P, 4), "recall": round(R, 4),
            "f1": round(2 * P * R / (P + R), 4) if P + R else 0.0,
            "omission_rate": round(1 - R, 4), "extra_rate": round(1 - P, 4), "tp": tp, "fp": fp, "fn": fn}


def doc_f1(g, p):
    tp = len(g & p)
    if not g and not p:
        return 1.0
    P = tp / len(p) if p else 0.0
    R = tp / len(g) if g else 0.0
    return 2 * P * R / (P + R) if P + R else 0.0


def evaluate(gold, preds, docs_meta, semantic=False):
    rng = random.Random(SEED)
    primary = {rid: anns[0] for rid, anns in gold.items()}
    basis = {rid: level_basis(docs_meta.get(rid, {})) for rid in gold}
    out = {"n_gold": len(primary), "models": {}, "pairwise": {}, "iaa": {}, "pilot": {},
           "level_basis_n": dict(collections.Counter(basis.values())),
           "gold_level_dist_judged": dict(collections.Counter(
               a["level"] for rid, a in primary.items() if basis[rid] == "judged" and a.get("level")).most_common())}
    for name, rows in preds.items():
        ids = sorted(set(primary) & set(rows))
        if not ids:
            continue
        fld = [(primary[i].get("field"), rows[i].get("field")) for i in ids if primary[i].get("field")]
        lv_ok = [(primary[i]["level"], rows[i].get("level")) for i in ids
                 if primary[i].get("level") in ORDER]
        insuff = [rows[i].get("level") for i in ids if primary[i].get("level") == INSUFFICIENT]
        m = {"n": len(ids),
             "field_accuracy": round(sum(a == b for a, b in fld) / len(fld), 4) if fld else None,
             "field_ci": wilson(sum(a == b for a, b in fld), len(fld)),
             "level_accuracy_evidence": round(sum(a == b for a, b in lv_ok) / len(lv_ok), 4) if lv_ok else None,
             "level_ci": wilson(sum(a == b for a, b in lv_ok), len(lv_ok)), "level_n": len(lv_ok),
             "insufficient_n": len(insuff),
             "insufficient_pred_dist": dict(collections.Counter(insuff).most_common())}
        for b in ("written", "judged"):
            pairs = [(primary[i]["level"], rows[i].get("level")) for i in ids
                     if primary[i].get("level") in ORDER and basis[i] == b]
            k = sum(x == y for x, y in pairs)
            m[f"level_{b}"] = {"n": len(pairs), "accuracy": round(k / len(pairs), 4) if pairs else None,
                               "ci": wilson(k, len(pairs))}
        m["level_dist_judged"] = dict(collections.Counter(
            rows[i].get("level") for i in ids if basis[i] == "judged" and primary[i].get("level") in ORDER).most_common())
        by = collections.defaultdict(list)
        for i in ids:
            g, p = primary[i].get("level"), rows[i].get("level")
            if g in ORDER and p in ORDER:
                meta = docs_meta.get(i, {})
                by[t8a.s9.bucket(meta.get("title") or "", meta.get("jd_text") or "")].append(ORDER[p] - ORDER[g])
        m["level_model_minus_gold_by_years"] = {k: {"n": len(v), "mean": round(sum(v) / len(v), 3)} for k, v in by.items()}
        gs = [primary[i]["skills"] for i in ids]
        ps = [rows[i]["_skills"] for i in ids]
        m["skills_exact"] = prf(gs, ps)
        m["skills_exact_raw"] = prf([primary[i]["skills_raw"] for i in ids], [rows[i]["_skills_raw"] for i in ids])
        if semantic:
            for thr in (0.97, 0.85):
                tp = fp = fn = 0
                for g, p in zip(gs, ps):
                    k = t8a.semantic_matches(g - p, p - g, thr)
                    tp += len(g & p) + k
                    fp += len(p - g) - k
                    fn += len(g - p) - k
                P, R = tp / (tp + fp) if tp + fp else 0, tp / (tp + fn) if tp + fn else 0
                m[f"skills_sem_{thr}"] = {"precision": round(P, 4), "recall": round(R, 4),
                                          "f1": round(2 * P * R / (P + R), 4) if P + R else 0}
        # 新技能偏差：人工答案里「4B 训练时见过 / 没见过」的技能，各模型分别召回多少
        vocab = train_vocab()
        seen_hit = seen_n = new_hit = new_n = 0
        for g, p in zip(gs, ps):
            for s in g:
                if s in vocab:
                    seen_n += 1
                    seen_hit += s in p
                else:
                    new_n += 1
                    new_hit += s in p
        m["recall_seen_in_4b_training"] = round(seen_hit / seen_n, 4) if seen_n else None
        m["recall_unseen_in_4b_training"] = round(new_hit / new_n, 4) if new_n else None
        m["gold_skills_seen_unseen"] = [seen_n, new_n]
        m["_doc_f1"] = {i: doc_f1(primary[i]["skills"], rows[i]["_skills"]) for i in ids}
        m["_field_ok"] = {i: primary[i].get("field") == rows[i].get("field") for i in ids if primary[i].get("field")}
        m["_level_ok"] = {i: primary[i]["level"] == rows[i].get("level") for i in ids if primary[i].get("level") in ORDER}
        out["models"][name] = m
    names = sorted(out["models"])
    for a_i, a in enumerate(names):
        for b in names[a_i + 1:]:
            A, B = out["models"][a], out["models"][b]
            res = {}
            for key in ("_field_ok", "_level_ok"):
                common = set(A[key]) & set(B[key])
                b_ = sum(1 for i in common if A[key][i] and not B[key][i])
                c_ = sum(1 for i in common if B[key][i] and not A[key][i])
                res[key.strip("_")] = {"n": len(common), "a_only_right": b_, "b_only_right": c_, "mcnemar_p": round(mcnemar(b_, c_), 4)}
            common = sorted(set(A["_doc_f1"]) & set(B["_doc_f1"]))
            d = [B["_doc_f1"][i] - A["_doc_f1"][i] for i in common]
            if d:
                bs = sorted(sum(d[rng.randrange(len(d))] for _ in d) / len(d) for _ in range(B_REPS))
                res["skill_f1_b_minus_a"] = {"mean": round(sum(d) / len(d), 4),
                                             "ci": [round(bs[int(.025 * (B_REPS - 1))], 4), round(bs[int(.975 * (B_REPS - 1))], 4)]}
            out["pairwise"][f"{a} vs {b}"] = res
    for m in out["models"].values():
        for k in ("_doc_f1", "_field_ok", "_level_ok"):
            m.pop(k)
    # 双标一致性
    dbl = {rid: anns[:2] for rid, anns in gold.items() if len(anns) >= 2}
    if dbl:
        def level_pairs(tier=None):
            return [(a.get("level"), b.get("level")) for rid, (a, b) in dbl.items()
                    if a.get("level") and b.get("level") and tier in (None, basis[rid])]
        out["iaa"] = {
            "n": len(dbl),
            "field_kappa": kappa([(a.get("field"), b.get("field")) for a, b in dbl.values() if a.get("field") and b.get("field")]),
            "level_kappa": kappa(level_pairs()),
            "level_kappa_written": kappa(level_pairs("written")), "n_written": len(level_pairs("written")),
            "level_kappa_judged": kappa(level_pairs("judged")), "n_judged": len(level_pairs("judged")),
            "skills_f1_between_annotators": prf([a["skills"] for a, _ in dbl.values()], [b["skills"] for _, b in dbl.values()])["f1"],
        }
    # 试标速度
    lt = collections.defaultdict(list)
    for anns in gold.values():
        for a in anns:
            if isinstance(a.get("lead_time"), (int, float)):
                lt[str(a["annotator"])].append(a["lead_time"] / 60)
    for k, v in lt.items():
        v.sort()
        med = v[len(v) // 2]
        out["pilot"][k] = {"n": len(v), "median_minutes": round(med, 2),
                           "advice": "按 300 条" if med <= 3 else ("降到 200 条" if med <= 5 else "先检查规程")}
    return out


def write_md(o, path):
    L = []
    w = L.append
    w("# T17 · 各模型在 T5 盲标测试集上的表现\n")
    w(f"> 由 `scripts/t17_eval_t5.py` 生成。人工答案 {o['n_gold']} 条（每条取第一位标注员；双标部分用于一致性）。\n")
    w("## 主表\n")
    w("| 模型 | 条数 | 领域准确率 [95% CI] | 等级准确率（不含证据不足）[95% CI] | 技能 P | 技能 R | 技能 F1 | 漏抽率 | 多抽率 |")
    w("|---|---:|---|---|---:|---:|---:|---:|---:|")
    for k, m in sorted(o["models"].items()):
        s = m["skills_exact"]
        fa = "—" if m["field_accuracy"] is None else f"{100*m['field_accuracy']:.1f}% [{100*m['field_ci'][0]:.1f}, {100*m['field_ci'][1]:.1f}]"
        la = "—" if m["level_accuracy_evidence"] is None else f"{100*m['level_accuracy_evidence']:.1f}% [{100*m['level_ci'][0]:.1f}, {100*m['level_ci'][1]:.1f}]（n={m['level_n']}）"
        w(f"| {k} | {m['n']} | {fa} | {la} | {s['precision']:.3f} | {s['recall']:.3f} | **{s['f1']:.3f}** | {100*s['omission_rate']:.1f}% | {100*s['extra_rate']:.1f}% |")
    w("\n## 等级：JD 写明的 vs 按职责判断的\n")
    w("「写明的」= JD 写了实习、年限或资历词，人工按规则判；「按职责判断的」= 都没写，人工按《标注细则》4.5 综合判断。"
      f"两档由原文自动区分（人工答案里分别 {o['level_basis_n'].get('written', 0)} / {o['level_basis_n'].get('judged', 0)} 条；"
      "算准确率时去掉人工选了「证据不足」的）。后一档没有客观规则，它的可靠性看双标 κ。\n")
    w("| 模型 | 写明的 [95% CI] | 按职责判断的 [95% CI] |"); w("|---|---|---|")
    for k, m in sorted(o["models"].items()):
        cells = []
        for b in ("written", "judged"):
            v = m[f"level_{b}"]
            cells.append("—" if v["accuracy"] is None else
                         f"{100*v['accuracy']:.1f}% [{100*v['ci'][0]:.1f}, {100*v['ci'][1]:.1f}]（n={v['n']}）")
        w(f"| {k} | {cells[0]} | {cells[1]} |")
    w(f"\n按职责判断的那一档，人工给的等级：`{json.dumps(o['gold_level_dist_judged'], ensure_ascii=False)}`；各模型：\n")
    for k, m in sorted(o["models"].items()):
        w(f"- **{k}**：`{json.dumps(m['level_dist_judged'], ensure_ascii=False)}`")
    w("\n## 技能名规范化前后\n")
    w("主表的技能指标是规范化之后的（人工答案和模型输出过同一套规则，见脚本 `skill_keys`）。"
      "下表对照只统一大小写和全角半角的旧口径：两种口径下模型的排序一致，结论就不依赖规范化。\n")
    w("| 模型 | 旧口径 F1 | 规范化后 F1 |"); w("|---|---:|---:|")
    for k, m in sorted(o["models"].items()):
        w(f"| {k} | {m['skills_exact_raw']['f1']:.3f} | {m['skills_exact']['f1']:.3f} |")
    if o.get("before_cleaning"):
        b = o["before_cleaning"]
        rank = lambda d: [k for k, _ in sorted(d.items(), key=lambda kv: -kv[1])]
        after = {k: m["skills_exact"]["f1"] for k, m in o["models"].items()}
        w("\n## 人工技能答案：模型剔除前后\n")
        w("标注员复制的是含技能要求的原文；主表用的是规则 + Claude 剔除非技能内容之后的答案（`t5_clean_skills.py`，"
          "只能删、不能加）。下表用剔除前的原文再评一次：排序一致，就说明结论不依赖剔除这一步。\n")
        w("| 模型 | 剔除前 F1 | 剔除后 F1 |"); w("|---|---:|---:|")
        for k in sorted(after):
            w(f"| {k} | {b.get(k, float('nan')):.3f} | {after[k]:.3f} |")
        same = rank(b) == rank({k: v for k, v in after.items() if k in b})
        w(f"\n模型排序{'一致' if same else '**不一致**，需要在论文里说明'}：剔除前 {' > '.join(rank(b))}；剔除后 {' > '.join(rank(after))}。")
    w("\n## 新技能偏差：4B 训练时没见过的技能，各模型召回多少\n")
    w("人工答案里的技能分成「4B 训练数据里出现过」和「从没出现过」两组（T5 那 300 条上，老师模型的技能约 24% 属于后者）。"
      "如果 4B 在后一组上的召回明显更低，用它做长期监测会系统性漏掉新出现的技能——而那正是变化检测最想抓到的东西。\n")
    w("| 模型 | 见过的技能召回 | 没见过的技能召回 | 两组人工技能数 |"); w("|---|---:|---:|---|")
    for k, m in sorted(o["models"].items()):
        w(f"| {k} | {m['recall_seen_in_4b_training']} | {m['recall_unseen_in_4b_training']} | {m['gold_skills_seen_unseen']} |")
    w("\n## 「证据不足」的记录上，模型给了什么（检验默认居中）\n")
    for k, m in sorted(o["models"].items()):
        w(f"- **{k}**（{m['insufficient_n']} 条）：`{json.dumps(m['insufficient_pred_dist'], ensure_ascii=False)}`")
    w("\n## 模型 − 人工的平均等级，按 JD 写明的年限分档（盲标，不受锚定影响）\n")
    w("低年限档为正、高年限档为负 = 两端压缩（与 `level_definition.md` 的复核数据相互印证）。\n")
    for k, m in sorted(o["models"].items()):
        cells = "；".join(f"{b} {v['mean']:+.2f}（n={v['n']}）" for b, v in m["level_model_minus_gold_by_years"].items())
        w(f"- **{k}**：{cells}")
    if o["pairwise"]:
        w("\n## 两两比较\n")
        w("| 比较 | 领域：只有 A 对 / 只有 B 对，p | 等级：只有 A 对 / 只有 B 对，p | 技能 F1（B − A）[95% CI] |")
        w("|---|---|---|---|")
        for k, r in o["pairwise"].items():
            f_, l_ = r["field_ok"], r["level_ok"]
            sf = r.get("skill_f1_b_minus_a") or {}
            w(f"| {k} | {f_['a_only_right']} / {f_['b_only_right']}，p={f_['mcnemar_p']} | {l_['a_only_right']} / {l_['b_only_right']}，p={l_['mcnemar_p']} | "
              f"{sf.get('mean', '—')} {sf.get('ci', '')} |")
    if o["iaa"]:
        i = o["iaa"]
        w(f"\n## 测试集本身的可靠性（双标 {i['n']} 条）\n")
        w(f"领域 κ = {i['field_kappa']}；等级 κ = {i['level_kappa']}"
          f"（写明的 {i['level_kappa_written']}，n={i['n_written']}；按职责判断的 {i['level_kappa_judged']}，n={i['n_judged']}）；"
          f"技能的标注员间 F1 = {i['skills_f1_between_annotators']}。")
    if o.get("pilot"):
        w("\n## 标注速度\n")
        w("| 标注员 | 条数 | lead_time 中位（分钟） | 建议 |"); w("|---|---:|---:|---|")
        for k, v in o["pilot"].items():
            w(f"| {k} | {v['n']} | {v['median_minutes']} | {v['advice']} |")
    io.open(path, "w", encoding="utf-8").write("\n".join(L))


def docs_meta():
    meta = {}
    p = os.path.join(W, "data", "t8", "T8_docs.jsonl")
    for line in io.open(p, encoding="utf-8"):
        if line.strip():
            d = json.loads(line)
            meta[d["record_id"]] = {"title": d.get("title"), "jd_text": "\n".join(
                s["text"] for s in d["cleaning_result"]["segments"] if s.get("kind") != "title")}
    return meta


# ———————————————————————————— 自检 ————————————————————————————

SKILL_CASES = [   # (标注员可能的写法, 规范化后应得到的集合)
    (["熟练使用Excel"], {"excel"}),
    (["具备较强的学习能力", "上进心强"], {"学习能力", "进取心"}),
    (["空调安装、调试"], {"空调安装", "空调调试"}),
    (["负责机台的安装、调试和维修"], {"机台安装", "机台调试", "机台维修"}),
    (["Java/Go/C++"], {"java", "go", "c++"}),
    (["C/C++"], {"c", "c++"}),
    (["有航天行业背景", "3年以上招聘经历"], {"航天行业经验", "招聘经验"}),
    (["CAD软件", "PMP证书", "英语六级证书", "Python编程", "财务管理知识"], {"cad", "pmp", "英语六级", "python", "财务管理"}),
    (["英语口语佳", "有代码开发基础"], {"英语口语", "代码开发"}),
    (["熟悉财务管理相关知识", "持有CPA证书者优先", "有C1驾照", "英语六级以上"], {"财务管理", "cpa", "c1驾照", "英语六级"}),
    (["有良好的抗压能力", "有一定的英语基础", "上进心强，责任心强"], {"抗压能力", "英语", "进取心", "责任心"}),
    (["英语口语佳者优先"], {"英语口语"}),
    (["有机化学", "有限元分析"], {"有机化学", "有限元分析"}),
    (["分析和解决问题能力"], {"分析能力", "解决问题能力"}),
    (["程序的编写、测试"], {"程序编写", "程序测试"}),
    (["负责软件的开发、测试和维护"], {"软件开发", "软件测试", "软件维护"}),
    (["数据的采集、整理和分析"], {"数据采集", "数据整理", "数据分析"}),
    (["具备良好的沟通能力和团队合作精神"], {"沟通能力", "团队合作精神"}),
    (["沟通和协调能力强", "英语或日语口语佳"], {"沟通能力", "协调能力", "英语口语", "日语口语"}),
    (["数据分析、沟通能力", "团队合作、学习能力"], {"数据分析", "沟通能力", "团队合作", "学习能力"}),
    (["熟练使用Excel和PPT等办公软件", "Java、Python开发"], {"excel", "ppt", "java", "python"}),
    (["活动策划与执行", "开发、项目管理"], {"活动策划", "活动执行", "开发", "项目管理"}),
    (["积极参与项目", "沟通及时"], {"积极参与项目", "沟通及时"}),
    (["Excel、沟通能力", "销售、沟通能力", "责任心、沟通能力"], {"excel", "沟通能力", "销售", "责任心"}),
    (["熟悉TCP/IP协议、CI/CD流程", "A/B测试"], {"tcp/ip协议", "ci/cd流程", "a/b测试"}),
    (["市场调查与分析", "心理素质与应变能力"], {"市场调查", "市场分析", "心理素质", "应变能力"}),
    (["强化学习", "会计", "操作系统", "亲和力", "Python数据分析", "数据增强", "数据结构与算法"],
     {"强化学习", "会计", "操作系统", "亲和力", "python数据分析", "数据增强", "数据结构", "算法"}),
]


def self_test():
    for entries, want in SKILL_CASES:
        got = skill_keys(entries)
        assert got == want, (entries, got, want)
    rng = random.Random(3)
    meta = docs_meta()
    teacher = {}
    for line in io.open(CORPUS, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            if r["record_id"] in meta:
                a = r.get("annotation") or {}
                teacher[r["record_id"]] = a
    levels = list(ORDER)
    tasks = []
    for k, (rid, a) in enumerate(teacher.items()):
        def ann(uid, noise):
            sk = [s["name"] for s in a.get("skills") or [] if rng.random() > noise]
            lv = a.get("level") if rng.random() > noise else rng.choice(levels + [INSUFFICIENT])
            return {"id": uid * 1000 + k, "completed_by": uid, "lead_time": rng.uniform(100, 260),
                    "created_at": f"2026-10-0{uid}", "result": [
                        {"from_name": "field", "type": "choices", "value": {"choices": [a.get("field")]}},
                        {"from_name": "level", "type": "choices", "value": {"choices": [lv]}},
                        {"from_name": "skills_required", "type": "textarea", "value": {"text": sk[: len(sk) // 2]}},
                        {"from_name": "skills_preferred", "type": "textarea", "value": {"text": ["、".join(sk[len(sk) // 2:])] if sk[len(sk) // 2:] else []}},
                        {"from_name": "annotator_confidence", "type": "choices", "value": {"choices": ["high"]}}]}
        anns = [ann(1, 0.1)] + ([ann(2, 0.15)] if k % 5 == 0 else [])
        tasks.append({"data": {"record_id": rid}, "annotations": anns})
    tmp = tempfile.mkdtemp(prefix="t17_selftest_")
    exp = os.path.join(tmp, "export.json")
    json.dump(tasks, io.open(exp, "w", encoding="utf-8"), ensure_ascii=False)
    gold = parse_export(exp)
    good = {}
    for rid, a in teacher.items():
        names = [s["name"] for s in a.get("skills") or [] if (s.get("name") or "").strip()]
        good[rid] = {"record_id": rid, "field": a.get("field"), "level": a.get("level"),
                     "_skills": skill_keys(names), "_skills_raw": {norm_skill(n) for n in names}}
    bad = {rid: {**v, "level": "intermediate", "_skills": set(sorted(v["_skills"])[: len(v["_skills"]) // 2]),
                 "_skills_raw": set(sorted(v["_skills_raw"])[: len(v["_skills_raw"]) // 2])}
           for rid, v in good.items()}
    o = evaluate(gold, {"good": good, "bad": bad}, meta)
    g, b = o["models"]["good"], o["models"]["bad"]
    assert g["skills_exact"]["f1"] > b["skills_exact"]["f1"], (g["skills_exact"], b["skills_exact"])
    assert g["skills_exact"]["recall"] > b["skills_exact"]["recall"]
    assert g["skills_exact_raw"]["f1"] > b["skills_exact_raw"]["f1"]
    assert o["iaa"]["n"] == 60 and o["iaa"]["level_kappa"] is not None
    assert o["iaa"]["level_kappa_written"] is not None and o["iaa"]["level_kappa_judged"] is not None
    for tier in ("written", "judged"):
        assert g[f"level_{tier}"]["n"] > 0, tier
        assert g[f"level_{tier}"]["accuracy"] > b[f"level_{tier}"]["accuracy"], (tier, g[f"level_{tier}"], b[f"level_{tier}"])
    assert sum(o["level_basis_n"].values()) == o["n_gold"] and sum(g["level_dist_judged"].values()) == g["level_judged"]["n"]
    assert o["pairwise"]["bad vs good"]["skill_f1_b_minus_a"]["mean"] > 0
    assert set(o["pilot"]) == {"1", "2"}
    o["before_cleaning"] = {"good": 0.9, "bad": 0.6}       # 走一遍「剔除前后」那一节的渲染
    write_md(o, os.path.join(tmp, "t17_results.md"))
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"自检通过：技能名规范化 {len(SKILL_CASES)} 组例子都对；"
          f"合成数据上 good F1 {g['skills_exact']['f1']:.3f} > bad F1 {b['skills_exact']['f1']:.3f}；"
          f"双标 {o['iaa']['n']} 条 κ 可算；两两比较、试标速度均正常。临时文件已清理。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--export", help="剔除后的导出（t5_clean_skills.py 的 *_cleaned.json）")
    ap.add_argument("--raw-export", help="剔除前的原始导出：再评一次，检验结论不依赖剔除")
    ap.add_argument("--extra-export", nargs="*", default=[],
                    help="双标小项目（t5_double_annotation.py 建的）的导出：作为第二次标注并入，用来算一致性")
    ap.add_argument("--semantic", action="store_true")
    ap.add_argument("--build-teacher", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test()
        return 0
    if a.build_teacher:
        build_teacher()
        return 0
    if not a.export:
        raise SystemExit("需要 --export <T5 的 Label Studio JSON 导出>")
    preds, meta = load_predictions(), docs_meta()
    gold = merge_extra(parse_export(a.export), a.extra_export)
    o = evaluate(gold, preds, meta, semantic=a.semantic)
    if a.raw_export:
        raw = evaluate(parse_export(a.raw_export), preds, meta)
        o["before_cleaning"] = {k: m["skills_exact"]["f1"] for k, m in raw["models"].items()}
    pilot = o.pop("pilot")             # 按账号的用时只留在本机，不进 t17_results
    json.dump(o, io.open(os.path.join(OUT, "t17_results.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    write_md(o, os.path.join(OUT, "t17_results.md"))
    json.dump(pilot, io.open(os.path.join(OUT, "t17_annotator_speed.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("已写出 artifacts/t17_results.{md,json}；各标注员用时（只在本机）：")
    for k, v in pilot.items():
        print(f"  标注员 {k}：{v['n']} 条，lead_time 中位 {v['median_minutes']} 分钟 → {v['advice']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
