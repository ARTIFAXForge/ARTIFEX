# -*- coding: utf-8 -*-
"""T5 · 后备：把整句粘贴的技能文本切成技能清单（规则剔除 + 受约束的 LLM 剔除 + 原文校验）

正常流程不用本脚本：标注员复制含技能的短语，写法由 T17 的 skill_keys 统一规范。
只有个别条目整句粘贴、夹带了学历年限等非技能内容时，才用它剔除；用到时在论文里注明。
它写出一份「剔除后」的导出，交给 T17 评测：

  1. 规则剔除：按句号、分号、逗号、换行切成小句，整句只讲学历、专业、年龄性别、身体条件、
     出差倒班、薪资福利、笼统工作年限的，直接删掉（固定词表，不靠模型）。
  2. LLM 剔除：剩下的交给 Claude（claude-opus-5-5，不参加评测），只能切分和删除，不能新增。
     拿不准是不是技能的一律保留；不能把一栏的内容挪到另一栏。
  3. 原文校验：模型输出的每一条都必须是该栏原文里连续出现的片段；唯一的例外是补全省略部分
     （「英语或日语口语」→「英语口语」），这时要求每个字都出自同一小句。两样都不满足的丢弃并计数。
  4. 模型拒答或出错：该栏保留规则剔除后的原文（宁多勿漏），并计数。

只发给模型：标注员复制的技能文本。不发 JD 全文、不发任何模型预测、不发账号信息。
结果按「模型 + 提示词版本 + 输入文本」缓存，重跑不重复调用、结果不变。

输出（都在 data/annotation_results/，已在 .gitignore）：
  <导出名>_cleaned.json            与 Label Studio 导出同格式，技能两栏换成剔除后的清单；T17 用 --export 读它
  T5_剔除抽检.csv                   随机抽 60 条标注，列出原文、规则删掉的、模型留下的、模型删掉的，留空列给人工判断
  skill_cleaning_cache.json        缓存

用法（在 paper/ 下）：
  python scripts/t5_clean_skills.py --export data/annotation_results/<T5 导出>.json
  python scripts/t5_clean_skills.py --audit-summary data/annotation_results/T5_剔除抽检.csv   人工填完抽检表后算准确率
  python scripts/t5_clean_skills.py --self-test                                              不调用 API
需要 Anthropic 凭据（ANTHROPIC_API_KEY 环境变量，或 `ant auth login`）。脚本不读任何 .env 文件。
走中转平台时，另设 ANTHROPIC_BASE_URL（平台给的 Anthropic 兼容地址）；先用 --limit 试几条。
脚本会核对每次实际返回的模型名，和 claude-opus-5-5 不一致、或出错拒答过多时直接停下，不写剔除结果。
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import json
import os
import random
import re
import sys
import tempfile
import unicodedata
import urllib.parse
from typing import Callable, List

from pydantic import BaseModel

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
OUT = os.path.join(paths.DATA, "annotation_results")
CACHE = os.path.join(OUT, "skill_cleaning_cache.json")
AUDIT = os.path.join(OUT, "T5_剔除抽检.csv")
MODEL = "claude-opus-5-5"
PROMPT_VERSION = "1.0.0"
FIELDS = ("skills_required", "skills_preferred")
AUDIT_N, SEED = 60, 20261013
ENDPOINT = urllib.parse.urlparse(os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").hostname

# ——— 1. 规则剔除 ———
CLAUSE = re.compile(r"[。；;\n，,！!？?]+")
NON_SKILL = [re.compile(p) for p in (
    r"(?:学历|本科|大专|专科|硕士|博士|研究生|中专|高中|统招)",
    r"专业(?:优先|毕业|背景)?$",                       # 「计算机相关专业」；不碰「专业技能」「专业知识」
    r"(?:年龄|岁|性别|男女不限|限男|限女|男性|女性)",
    r"(?:身体健康|五官端正|形象|气质|身高|无不良嗜好|无犯罪)",
    r"(?:出差|倒班|加班|夜班|轮班|驻场|驻外|外派|服从安排|服从分配)",
    r"(?:薪资|底薪|提成|五险一金|社保|双休|包吃|包住|年终奖|带薪)",
    r"^(?:有)?\s*(?:\d+|[一两二三四五六七八九十])\s*年(?:以上|及以上)?(?:的)?(?:相关)?(?:工作)?(?:经验|经历)?(?:者)?(?:优先)?$",
    r"^(?:工作经验不限|经验不限|应届生?(?:亦可|也可)?|接受应届(?:生|毕业生)?)$",
)]


def clauses(text: str) -> list:
    t = unicodedata.normalize("NFKC", text)
    return [c.strip() for c in CLAUSE.split(t) if c.strip()]


def rule_filter(text: str):
    keep, drop = [], []
    for c in clauses(text):
        (drop if any(p.search(c) for p in NON_SKILL) else keep).append(c)
    return keep, drop


# ——— 2. LLM 剔除 ———
SYSTEM = """你在整理岗位招聘信息的人工标注。标注员从一条招聘 JD 里复制了写有技能要求的文字，分「必需」和「加分」两栏。
复制时可能多带了一些不是技能的内容，格式也没有整理。你的任务是把每一栏整理成技能清单。

什么算技能：工具、软件、编程语言、平台；专业技能和领域知识；通用能力和职业素质（如沟通能力、学习能力、责任心）；
外语能力；证书和执照；JD 明确要求的行业或职能经验（如「半导体行业经验」）。
什么不算：学历、专业、工作年限本身、年龄性别、身体条件、工作时间和地点、出差倒班、薪资福利、
笼统的工作内容（如「完成领导交办的工作」）。

规则：
1. 只能切分和删除，不能新增。每一条输出都必须是该栏原文里连续出现的一段文字，原样照抄，不改写、不翻译、不加字。
2. 唯一的例外：原文省略了共用部分时可以补全，例如「英语或日语口语」输出「英语口语」「日语口语」，「机台安装、调试」输出「机台安装」「机台调试」。补全用到的字必须都来自同一句原文。
3. 几个并列的技能分开输出；「数据结构与算法」「问题分析与解决能力」这类习惯上连在一起说的保持原样。
4. 原文写了「如」「例如」「包括」「等」并举了具体例子的，输出这些例子，不输出前面的上位词；只给了上位词的，输出上位词。
5. 要求语气和程度词（熟练、熟悉、掌握、较强、良好等）可以留着，不必删。
6. 拿不准是不是技能的，保留。
7. 不能把一栏的内容放到另一栏；某一栏没有技能就输出空列表。"""


class Cleaned(BaseModel):
    required: List[str]
    preferred: List[str]


Cleaned.model_rebuild()   # 被其他脚本按文件导入时也能解析类型


OFFICIAL = ENDPOINT == "api.anthropic.com"
JSON_ONLY = ("\n\n只输出一个 JSON 对象，不要任何其他文字、不要代码块标记，格式："
             '{"required": ["技能", ...], "preferred": ["技能", ...]}')


def _parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    d = json.loads(m.group(0) if m else text)
    if not isinstance(d.get("required"), list) or not isinstance(d.get("preferred"), list):
        raise ValueError("JSON 缺少 required / preferred 列表")
    return {"required": [str(x) for x in d["required"]], "preferred": [str(x) for x in d["preferred"]]}


def call_claude(required: str, preferred: str) -> dict:
    """一次调用整理两栏。返回 {"required": [...], "preferred": [...], "served_model": ...}；拒答时 {"refused": True}。
    官方接口用结构化输出；第三方网关不支持结构化输出，改为提示词要求只输出 JSON、本地解析。"""
    import anthropic
    client = anthropic.Anthropic()
    user = f"必需栏原文：\n{required or '（空）'}\n\n加分栏原文：\n{preferred or '（空）'}"
    if OFFICIAL:
        resp = client.messages.parse(model=MODEL, max_tokens=16000, output_config={"effort": "medium"},
                                     system=SYSTEM, messages=[{"role": "user", "content": user}], output_format=Cleaned)
        if resp.stop_reason == "refusal":
            return {"refused": True, "served_model": resp.model}
        return {**resp.parsed_output.model_dump(), "served_model": resp.model}
    resp = client.messages.create(model=MODEL, max_tokens=16000, system=SYSTEM + JSON_ONLY,
                                  messages=[{"role": "user", "content": user}])
    if resp.stop_reason == "refusal":
        return {"refused": True, "served_model": resp.model}
    text = "".join(b.text for b in resp.content if b.type == "text")
    return {**_parse_json(text), "served_model": resp.model}


# ——— 3. 原文校验 ———
def norm(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s))


def validate(item: str, source_clauses: list) -> str:
    """'verbatim'：原文连续片段；'completed'：补全省略部分，每个字都出自同一小句；''：不合格。"""
    it = norm(item)
    if not it:
        return ""
    joined = [norm(c) for c in source_clauses]
    if any(it in c for c in joined):
        return "verbatim"
    for c in joined:
        if len(it) <= len(c) and not (collections.Counter(it) - collections.Counter(c)):
            return "completed"
    return ""


# ——— 整理一条标注 ———
def clean_annotation(texts: dict, llm: Callable, cache: dict, stats: collections.Counter) -> dict:
    """texts = {"skills_required": [原文...], "skills_preferred": [...]} → 每栏的清单与审计信息。"""
    kept, dropped_by_rule = {}, {}
    for f in FIELDS:
        k, d = rule_filter("\n".join(texts.get(f) or []))
        kept[f], dropped_by_rule[f] = k, d
        stats["rule_dropped_clauses"] += len(d)
    out = {f: {"items": [], "rule_dropped": dropped_by_rule[f], "rejected": [], "completed": []} for f in FIELDS}
    if not any(kept.values()):
        return out
    req, pre = "\n".join(kept["skills_required"]), "\n".join(kept["skills_preferred"])
    key = hashlib.sha256(f"{MODEL}|{PROMPT_VERSION}|{req}\x00{pre}".encode("utf-8")).hexdigest()
    if key in cache:
        res = cache[key]
        stats["cache_hits"] += 1
    else:
        try:
            res = llm(req, pre)
        except Exception as e:  # noqa: BLE001  —— 出错时保留规则剔除后的原文，宁多勿漏
            res = {"error": type(e).__name__}
        if "error" not in res and not res.get("refused"):
            cache[key] = res
        stats["llm_calls"] += 1
        if res.get("served_model") and res["served_model"] != MODEL:
            stats["model_mismatch"] += 1
    if res.get("refused") or "error" in res:
        stats["refused" if res.get("refused") else "errors"] += 1
        for f in FIELDS:
            out[f]["items"] = list(kept[f])
        return out
    for f, name in (("skills_required", "required"), ("skills_preferred", "preferred")):
        for item in res.get(name) or []:
            v = validate(item, kept[f])
            if v:
                out[f]["items"].append(item.strip())
                if v == "completed":
                    out[f]["completed"].append(item.strip())
                    stats["completed"] += 1
                stats["kept"] += 1
            else:
                out[f]["rejected"].append(item)
                stats["rejected_by_validation"] += 1
    return out


def texts_of(annotation) -> dict:
    t = {f: [] for f in FIELDS}
    for x in annotation.get("result") or []:
        if x.get("from_name") in FIELDS:
            t[x["from_name"]] += [str(s) for s in (x.get("value") or {}).get("text") or [] if str(s).strip()]
    return t


def run(export_path: str, llm: Callable = call_claude, out_dir: str = OUT, cache_path: str = CACHE,
        audit_path: str = AUDIT, audit_n: int = AUDIT_N, limit: int | None = None) -> dict:
    tasks = json.load(io.open(export_path, encoding="utf-8"))
    if limit:
        tasks = tasks[:limit]
    cache = json.load(io.open(cache_path, encoding="utf-8")) if os.path.exists(cache_path) else {}
    stats, audit_rows = collections.Counter(), []
    try:
        for t in tasks:
            for a in t.get("annotations") or []:
                if a.get("was_cancelled"):
                    continue
                texts = texts_of(a)
                res = clean_annotation(texts, llm, cache, stats)
                stats["annotations"] += 1
                for x in a.get("result") or []:
                    if x.get("from_name") in FIELDS:
                        x["value"]["text"] = res[x["from_name"]]["items"]
                a["_skill_cleaning"] = {"model": MODEL, "prompt_version": PROMPT_VERSION, "endpoint": ENDPOINT, "mode": "structured" if OFFICIAL else "json_prompt",
                                        **{f: {k: v for k, v in res[f].items() if k != "items"} for f in FIELDS}}
                for f in FIELDS:
                    if texts[f]:
                        audit_rows.append({"task_id": t.get("id"), "annotation_id": a.get("id"), "field": f,
                                           "raw": " / ".join(texts[f]), "rule_dropped": " / ".join(res[f]["rule_dropped"]),
                                           "kept": "、".join(res[f]["items"]), "rejected": "、".join(res[f]["rejected"])})
    finally:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        json.dump(cache, io.open(cache_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if stats["model_mismatch"]:
        raise SystemExit(f"有 {stats['model_mismatch']} 次返回的模型不是 {MODEL}（接口 {ENDPOINT}）。"
                         "可能被中转平台换了模型，结果不能用于论文；没有写剔除结果。")
    bad = stats["errors"] + stats["refused"]
    if stats["llm_calls"] and bad >= 3 and bad / stats["llm_calls"] > 0.2:
        raise SystemExit(f"{stats['llm_calls']} 次调用里有 {stats['errors']} 次出错、{stats['refused']} 次拒答，比例过高，"
                         f"可能是接口不支持结构化输出或参数（接口 {ENDPOINT}）。没有写剔除结果；先用 --limit 排查。")
    base = os.path.splitext(os.path.basename(export_path))[0] + ("_trial" if limit else "")
    cleaned = os.path.join(out_dir, f"{base}_cleaned.json")
    json.dump(tasks, io.open(cleaned, "w", encoding="utf-8"), ensure_ascii=False)
    ids = sorted({(r["task_id"], r["annotation_id"]) for r in audit_rows}, key=str)
    pick = set(random.Random(SEED).sample(ids, min(audit_n, len(ids))))
    with io.open(audit_path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["任务ID", "标注ID", "栏", "标注员复制的原文", "规则删掉的", "模型留下的技能", "校验丢弃的",
                    "留下的里面删错了（不是技能）几条", "原文里漏删 / 被误删的技能几条", "备注"])
        for r in audit_rows:
            if (r["task_id"], r["annotation_id"]) in pick:
                w.writerow([r["task_id"], r["annotation_id"], "必需" if r["field"] == "skills_required" else "加分",
                            r["raw"], r["rule_dropped"], r["kept"], r["rejected"], "", "", ""])
    return {"cleaned": cleaned, "audit": audit_path, "audit_annotations": len(pick), **stats}


def audit_summary(path: str) -> None:
    """人工填完抽检表后：模型留下的条目里有多少不是技能（精确），有多少技能被删掉了（召回损失）。"""
    kept = wrong = lost = rows = 0
    for r in csv.DictReader(io.open(path, encoding="utf-8-sig")):
        if not (r["留下的里面删错了（不是技能）几条"].strip() or r["原文里漏删 / 被误删的技能几条"].strip()):
            continue
        rows += 1
        kept += len([s for s in r["模型留下的技能"].split("、") if s.strip()])
        wrong += int(r["留下的里面删错了（不是技能）几条"] or 0)
        lost += int(r["原文里漏删 / 被误删的技能几条"] or 0)
    if not rows:
        raise SystemExit("抽检表还没填：每行至少在两个计数列里填一个数（没有问题就填 0）")
    print(f"已核对 {rows} 栏：模型留下 {kept} 条，其中不是技能的 {wrong} 条（精确 {1 - wrong / kept:.1%}）；"
          f"被删掉的真技能 {lost} 条（占应有技能 {lost / (kept - wrong + lost):.1%}）")


def self_test() -> int:
    def fake_llm(req, pre):
        if "拒答" in req:
            return {"refused": True}
        return {"required": ["熟悉Java", "Go", "英语口语", "日语口语", "Kubernetes"], "preferred": ["CPA"]}

    tmp = tempfile.mkdtemp(prefix="t5_clean_")
    tasks = [
        {"id": 1, "annotations": [{"id": 11, "result": [
            {"from_name": "skills_required", "type": "textarea", "value": {"text": [
                "本科及以上学历，计算机相关专业；熟悉Java、Go等语言，英语或日语口语佳；能接受出差"]}},
            {"from_name": "skills_preferred", "type": "textarea", "value": {"text": ["持有CPA证书者优先"]}}]}]},
        {"id": 2, "annotations": [{"id": 21, "result": [
            {"from_name": "skills_required", "type": "textarea", "value": {"text": ["拒答测试：熟悉SAP"]}}]}]},
        {"id": 3, "annotations": [{"id": 31, "result": [
            {"from_name": "skills_required", "type": "textarea", "value": {"text": ["3年以上工作经验，五险一金"]}}]}]},
    ]
    exp = os.path.join(tmp, "export.json")
    json.dump(tasks, io.open(exp, "w", encoding="utf-8"), ensure_ascii=False)
    s = run(exp, llm=fake_llm, out_dir=tmp, cache_path=os.path.join(tmp, "cache.json"),
            audit_path=os.path.join(tmp, "audit.csv"))
    out = json.load(io.open(s["cleaned"], encoding="utf-8"))
    req1 = out[0]["annotations"][0]["result"][0]["value"]["text"]
    pre1 = out[0]["annotations"][0]["result"][1]["value"]["text"]
    assert req1 == ["熟悉Java", "Go", "英语口语", "日语口语"], req1          # Kubernetes 原文里没有 → 丢弃
    assert pre1 == ["CPA"], pre1
    assert out[0]["annotations"][0]["_skill_cleaning"]["skills_required"]["rejected"] == ["Kubernetes"]
    assert set(out[0]["annotations"][0]["_skill_cleaning"]["skills_required"]["rule_dropped"]) == {
        "本科及以上学历", "计算机相关专业", "能接受出差"}
    assert out[1]["annotations"][0]["result"][0]["value"]["text"] == ["拒答测试:熟悉SAP"]  # 拒答：保留原文
    assert out[2]["annotations"][0]["result"][0]["value"]["text"] == []                # 全被规则删掉，不调用模型
    assert s["llm_calls"] == 2 and s["refused"] == 1 and s["rejected_by_validation"] == 1 and s["completed"] == 1  # 「日语口语」本身是原文片段
    s2 = run(exp, llm=lambda *a: (_ for _ in ()).throw(RuntimeError("模拟网络错误")), out_dir=tmp,
             cache_path=os.path.join(tmp, "cache.json"), audit_path=os.path.join(tmp, "audit.csv"))
    assert s2["cache_hits"] == 1 and s2["llm_calls"] == 1          # 成功的走缓存；拒答的不缓存、会重试
    try:
        run(exp, llm=lambda *a: {"required": ["Go"], "preferred": [], "served_model": "some-other-model"}, out_dir=tmp,
            cache_path=os.path.join(tmp, "cache2.json"), audit_path=os.path.join(tmp, "audit.csv"))
        raise AssertionError("换了模型却没有停下")
    except SystemExit as e:
        assert "不是" in str(e)
    print("自检通过：规则剔除、原文校验（丢弃新增、允许补全）、拒答保留原文、缓存、模型被替换时停下都正常；未调用 API。")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--export", help="T5 项目的 Label Studio JSON 导出")
    p.add_argument("--limit", type=int, help="只处理前 N 条任务（试跑；输出文件名带 _trial）")
    p.add_argument("--audit-summary", help="人工填好的抽检表")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return self_test()
    if a.audit_summary:
        audit_summary(a.audit_summary)
        return 0
    if not a.export:
        raise SystemExit("需要 --export <T5 的 Label Studio JSON 导出>")
    print(f"接口：{ENDPOINT}；模型：{MODEL}；提示词版本：{PROMPT_VERSION}")
    s = run(a.export, limit=a.limit)
    print(f"整理了 {s['annotations']} 条标注；调用模型 {s['llm_calls']} 次（缓存命中 {s['cache_hits']}）；"
          f"规则删掉 {s['rule_dropped_clauses']} 个小句；模型留下 {s['kept']} 条技能（其中补全省略 {s['completed']} 条）；"
          f"校验丢弃 {s['rejected_by_validation']} 条；拒答 {s['refused']} 次、出错 {s['errors']} 次（这些栏保留原文）")
    print(f"剔除后的导出：{s['cleaned']}\n抽检表（{s['audit_annotations']} 条标注）：{s['audit']}")
    print("评测：python scripts/t17_eval_t5.py --export <剔除后的导出> --raw-export <原始导出>")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
