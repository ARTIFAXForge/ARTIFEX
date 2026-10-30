# -*- coding: utf-8 -*-
"""T43 · 英文复现：把公开的英文招聘启事整理成统一格式，用同一段英文提示让不同模型抽技能

分析计划见 artifacts/t43_generality_plan.md（先定后跑）。这里只做两件事：
  一、--prepare-skillspan：SkillSpan（Zhang et al., NAACL 2022，MIT）公开的两个子集共 263 份，
      按 (split, source, idx) 把句子拼回原文（句内词用空格连，句与句换行），专家标注的技能、知识片段一起存下
      → data/english/skillspan_docs.jsonl（record_id = ss_<split>_<source>_<idx>）
  二、--label：用 prompts/english_skills_v1.md 的提示，通过智谱官方接口抽技能（只输出技能名和原文证据），
      结果写 <runs-dir>/<label>.jsonl；同名即续跑；配置记在 <label>.meta.json，续跑时核对。
      接口、直连、原始回复日志、限流等待、出错停下的规则都直接用 t8_run_legacy.py 的实现（同一套），
      模型设置也一样：glm-5.3 开低强度思考，其余模型关思考，温度 0、do_sample false。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t43_english.py --prepare-skillspan
  python scripts/t43_english.py --label ss_glm53_r1 --model glm-5.3-flash --docs data/english/skillspan_docs.jsonl
  python scripts/t43_english.py --label ss_glm47_r1 --model glm-4.7-flash --docs data/english/skillspan_docs.jsonl
  python scripts/t43_english.py --self-test
读下载数据的那一步用的是数据文件本身，不运行包里的任何代码。
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import getpass
import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
EN = os.path.join(W, "data", "english")
SKILLSPAN_DIR = os.path.join(EN, "skillspan")
SKILLSPAN_DOCS = os.path.join(EN, "skillspan_docs.jsonl")
RUNS = os.path.join(EN, "runs")
PROMPT = os.path.join(W, "prompts", "english_skills_v1.md")
RUNNER_VERSION = "t43-english/1.3.0"


def _t8():
    """t8_run_legacy 导入时会接上当时的后端（并还原环境变量），只在真跑或自检时才导入。"""
    spec = importlib.util.spec_from_file_location("t8_run_legacy", os.path.join(W, "scripts", "t8_run_legacy.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ─── 英文技能类别（Deming & Kahn 2018 的十类关键词，加外语；先匹配到的为准，顺序与中文规则 t40 相同） ───

import re  # noqa: E402

EN_RULES = [  # 每组是若干正则片段；整组两侧要求不是字母数字（c++、c#、.net 这类以符号结尾的词也能匹配）
    ("software", r"python|java|javascript|typescript|c\+\+|c#|\.net|sql|mysql|postgres\w*|nosql|mongodb|oracle|sas|stata|"
                 r"spss|matlab|scala|golang|ruby|php|swift|kotlin|rust|perl|html|css|react|angular|vue|node\.?js|django|"
                 r"spring boot|aws|azure|gcp|docker|kubernetes|linux|unix|git|github|jenkins|terraform|ansible|spark|hadoop|"
                 r"kafka|tableau|power ?bi|sap|salesforce|erp|autocad|cad|photoshop|illustrator|tensorflow|pytorch|"
                 r"machine learning|deep learning|apis?|rest(ful)? apis?|restful|graphql|devops|ci/cd|microservices|selenium|"
                 r"shell script\w*|bash|(?<![&])r(?![&])"),
    ("computer", r"computers?|microsoft office|ms office|excel|microsoft word|ms word|word processing|powerpoint|outlook|"
                 r"spreadsheets?|office suite|google (workspace|sheets|docs)|data entry|typing"),
    ("language", r"english|spanish|french|german|chinese|mandarin|japanese|korean|arabic|portuguese|russian|bilingual|"
                 r"foreign languages?"),
    ("writing", r"writing|written|documentation"),
    ("project_management", r"project management"),
    ("people_management", r"supervis\w*|leadership|leading teams?|team lead\w*|people management|staff management|"
                          r"mentor\w*|coaching|managing (staff|people|teams?)"),
    ("financial", r"budget\w*|accounting|financ\w*|costs?|costing"),
    ("customer_service", r"customers?|clients?|sales|patients?"),
    ("social", r"communicat\w*|teamwork|team work|team player|collaborat\w*|negotiat\w*|presentations?|presenting|"
               r"interpersonal|relationship building|listening|stakeholders?"),
    ("cognitive", r"problem[- ]solving|research|analytical|analysis|analy[sz]e|critical thinking|math\w*|statistic\w*|"
                  r"quantitative|troubleshoot\w*|decision[- ]making|logical|reasoning"),
    ("character", r"organi[sz]ed|organi[sz]ational|detail[- ]oriented|attention to detail|multi-?task\w*|time management|"
                  r"deadlines?|energetic|self[- ]motivated|motivated|initiative|reliab\w*|dependab\w*|flexib\w*|adaptab\w*|"
                  r"independent\w*|proactive|integrity|punctual\w*|hard[- ]?working|responsib\w*|accountab\w*|ownership|"
                  r"resilien\w*|work ethic|self[- ]starter"),
]
EN_RULES = [(c, re.compile(rf"(?<![a-z0-9])(?:{p})(?![a-z0-9])", re.IGNORECASE)) for c, p in EN_RULES]


def category_en(skill: str) -> str:
    """英文技能名 → 类别；规则覆盖不到的归 domain（行业职能技能）。"""
    for cat, pat in EN_RULES:
        if pat.search(skill):
            return cat
    return "domain"


# ─── 一、SkillSpan ──────────────────────────────────────────────────

def bio_spans(tokens: list, tags: list) -> list:
    """BIO 标注 → 片段文本（词用空格连）。I 前面没有 B 的也当作开头。"""
    out, cur = [], []
    for tok, tag in zip(tokens, tags):
        if tag.startswith("B") or (tag.startswith("I") and not cur):
            if cur:
                out.append(" ".join(cur))
            cur = [tok]
        elif tag.startswith("I"):
            cur.append(tok)
        else:
            if cur:
                out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def prepare_skillspan() -> int:
    posts = collections.OrderedDict()
    for split in ("train", "dev", "test"):
        for line in io.open(os.path.join(SKILLSPAN_DIR, f"{split}.json"), encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            key = (split, r["source"], r["idx"])          # idx 在每个 split 里各自从头编号
            p = posts.setdefault(key, {"record_id": f"ss_{split}_{r['source']}_{r['idx']}", "source": r["source"],
                                       "split": split, "sentences": [], "spans_skill": [], "spans_knowledge": []})
            p["sentences"].append(" ".join(r["tokens"]))
            p["spans_skill"] += bio_spans(r["tokens"], r["tags_skill"])
            p["spans_knowledge"] += bio_spans(r["tokens"], r["tags_knowledge"])
    os.makedirs(EN, exist_ok=True)
    with io.open(SKILLSPAN_DOCS, "w", encoding="utf-8", newline="\n") as f:
        for p in posts.values():
            f.write(json.dumps({"record_id": p["record_id"], "source": p["source"], "split": p["split"],
                                "text": "\n".join(p["sentences"]), "spans_skill": p["spans_skill"],
                                "spans_knowledge": p["spans_knowledge"]}, ensure_ascii=False) + "\n")
    digest = hashlib.sha256(open(SKILLSPAN_DOCS, "rb").read()).hexdigest()
    print(f"已写出 {os.path.relpath(SKILLSPAN_DOCS, W)}：{len(posts)} 份，sha256 {digest}")
    return 0


NYC_CSV = os.path.join(EN, "nycjobs_dl", "Jobs_NYC_Postings_20261029.csv")
NYC_DOCS = os.path.join(EN, "nycjobs_docs.jsonl")
MAX_CHARS = 8000          # 每份岗位文本最多取这么多字符（先定好，控制 token）


def prepare_nycjobs() -> int:
    """NYC Jobs（纽约市开放数据 kpav-sd4t，2026-10-29 下载）：只取对外发布的（同一职位的对内版本是重复的），
    文本 = 职位名 + 职位描述 + 最低资格 + 偏好技能，超过 MAX_CHARS 截断；记下发布日期供真实月份比较。"""
    import pandas as pd
    d = pd.read_csv(NYC_CSV, dtype=str).fillna("")
    d = d[d["Posting Type"] == "External"].drop_duplicates("Job ID")
    d["posting_iso"] = pd.to_datetime(d["Posting Date"], format="%m/%d/%Y").dt.strftime("%Y-%m-%d")
    rows = []
    for _, r in d.sort_values("Job ID").iterrows():
        parts = [f"Title: {r['Business Title'].strip()}", f"Job description:\n{r['Job Description'].strip()}",
                 f"Minimum qualifications:\n{r['Minimum Qual Requirements'].strip()}",
                 f"Preferred skills:\n{r['Preferred Skills'].strip()}"]
        rows.append({"record_id": f"nyc_{r['Job ID']}", "posting_date": r["posting_iso"],
                     "job_category": r["Job Category"], "text": "\n\n".join(parts)[:MAX_CHARS]})
    with io.open(NYC_DOCS, "w", encoding="utf-8", newline="\n") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    digest = hashlib.sha256(open(NYC_DOCS, "rb").read()).hexdigest()
    months = collections.Counter(x["posting_date"][:7] for x in rows)
    print(f"已写出 {os.path.relpath(NYC_DOCS, W)}：{len(rows)} 份，sha256 {digest}；发布月份 {dict(sorted(months.items()))}")
    return 0


USAJOBS_DIR = os.path.join(EN, "usajobs_hf")
USAJOBS_DOCS = os.path.join(EN, "usajobs_docs.jsonl")
USAJOBS_MONTHS, USAJOBS_N, USAJOBS_SEED = ("2025_03", "2026_03"), 500, 20261103


def prepare_usajobs() -> int:
    """USAJOBS（Hugging Face loyoladatamining/usajobs，MIT，按月存的全文；经代理从官方地址下载，sha256 与官方校验值一致）。
    要用带 pyarrow 的 Python（D:\\artifex-paper-venv）。T43 B 部分写定的规则：每个月先去掉正文完全相同的
    （按控制号排序后留第一条），再用固定种子随机抽 500 份；文本 = 职位名 + 正文，超过 MAX_CHARS 截断。"""
    import random
    import pyarrow.parquet as pq
    rng = random.Random(USAJOBS_SEED)
    rows = []
    for month in USAJOBS_MONTHS:
        table = pq.read_table(os.path.join(USAJOBS_DIR, f"{month}-00000-of-00001.parquet"),
                              columns=["usajobsControlNumber", "title", "text"]).to_pylist()
        seen, uniq = set(), []
        for r in sorted(table, key=lambda r: str(r["usajobsControlNumber"])):
            text = (r.get("text") or "").strip()
            if text and text not in seen:
                seen.add(text)
                uniq.append(r)
        pick = sorted(rng.sample(uniq, USAJOBS_N), key=lambda r: str(r["usajobsControlNumber"]))
        for r in pick:
            body = f"Title: {(r.get('title') or '').strip()}\n\n{r['text'].strip()}"
            rows.append({"record_id": f"uj_{r['usajobsControlNumber']}", "month": month.replace("_", "-"),
                         "text": body[:MAX_CHARS]})
        print(f"{month}：{len(table)} 份，去重后 {len(uniq)} 份，抽 {len(pick)} 份")
    with io.open(USAJOBS_DOCS, "w", encoding="utf-8", newline="\n") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    digest = hashlib.sha256(open(USAJOBS_DOCS, "rb").read()).hexdigest()
    print(f"已写出 {os.path.relpath(USAJOBS_DOCS, W)}：{len(rows)} 份，sha256 {digest}")
    return 0


# ─── 二、抽取 ───────────────────────────────────────────────────────

def output_type():
    from pydantic import BaseModel, Field

    class Skill(BaseModel):
        name: str = Field(description="short skill name, two to five words")
        evidence: str = Field(description="verbatim quote from the posting, at most 20 words")

    class SkillList(BaseModel):
        skills: list[Skill]
    return SkillList


def prompt_text() -> str:
    """提示按 LF 换行读：git 在 Windows 上可能把文件改成 CRLF，内容和哈希都不应因此改变。"""
    return io.open(PROMPT, encoding="utf-8", newline="").read().replace("\r\n", "\n")


def make_agent(model, t8):
    from pydantic_ai import Agent
    return Agent(model, output_type=output_type(), instructions=prompt_text(),
                 retries=t8.VALIDATION_RETRIES, model_settings={"temperature": t8.TEMPERATURE})


def load_docs(path: str) -> list:
    return [json.loads(l) for l in io.open(path, encoding="utf-8") if l.strip()]


async def run_docs(agent, docs, out_path, t8, sleep=asyncio.sleep, concurrency: int = 1, patient: bool = False) -> dict:
    """与 t8_run_legacy.run_docs 同一套规则：限流、超时、5xx 等一会儿再试，等够了就停下（不记失败）；
    401/403 和参数错误（400，除了 1301 内容审核）立即停下；其余错误记为这一条抽取失败。并发也用 t8 的 run_pool。"""
    from pydantic_ai.exceptions import UnexpectedModelBehavior
    done = set()
    if os.path.exists(out_path):
        for line in io.open(out_path, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r.get("status") == "succeeded":
                    done.add(r["record_id"])
    todo = [d for d in docs if d["record_id"] not in done]
    stats = {"skipped_already_done": len(done), "succeeded": 0, "failed": 0, "transient_retries": 0}

    async def one(doc):
        waits = t8.wait_schedule(patient)
        while True:
            try:
                res = await agent.run(doc["text"])
            except Exception as error:   # noqa: BLE001  分类处理，和 t8 一样
                status = t8.http_status(error)
                if status in (401, 403):
                    raise t8.StopRun(f"智谱拒绝了请求（HTTP {status}）：密钥无效或没有这个模型的权限") from None
                if status == 400 and " 1301 " not in t8.describe(error) + " ":
                    raise t8.StopRun(f"智谱说请求参数不对（{t8.describe(error)}），后面的也会一样：先停下") from None
                if status is not None and t8.quota_stop(error):        # 额度用完、当天次数到上限：等也没用
                    raise t8.StopRun(t8.quota_stop(error)) from None
                if t8.transient(error):
                    wait = next(waits, None)
                    if wait is None:
                        raise t8.StopRun(f"{doc['record_id']} 等了 {len(t8.TRANSIENT_WAITS)} 次仍不行（{t8.describe(error)}），"
                                         "先停下。恢复后用同样的命令续跑，已成功的会跳过。") from None
                    stats["transient_retries"] += 1
                    print(f"  {doc['record_id']}：{t8.describe(error)}，{wait} 秒后重试", flush=True)
                    await sleep(wait)
                    continue
                if not isinstance(error, (UnexpectedModelBehavior,)) and status is None:
                    raise
                print(f"  {doc['record_id']} 抽取失败：{str(error)[:200]}", flush=True)
                return {"record_id": doc["record_id"], "status": "failed", "error": str(error)[:500]}
            usage = res.usage() if callable(res.usage) else res.usage     # 新版 pydantic-ai 改成了属性
            return {"record_id": doc["record_id"], "status": "succeeded",
                    "skills": [s.model_dump() for s in res.output.skills],
                    "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}
    await t8.run_pool(todo, one, out_path, stats, concurrency)
    return stats


def fingerprint(label: str, model_name: str, docs_path: str, t8, concurrency: int = 1) -> dict:
    import openai
    import pydantic_ai
    return {"label": label, "runner_version": RUNNER_VERSION, "model_name": model_name,
            "endpoint_hostname": "open.bigmodel.cn",
            "prompt_file": os.path.relpath(PROMPT, W).replace("\\", "/"),
            "prompt_sha256": hashlib.sha256(prompt_text().encode("utf-8")).hexdigest(),
            "request": {"temperature": t8.TEMPERATURE, "extra_body": t8.extra_body(model_name), "tool_choice": "auto",
                        "output": "tool final_result", "validation_retries": t8.VALIDATION_RETRIES,
                        "timeout_seconds": t8.TIMEOUT_SECONDS, "concurrency": concurrency},
            "versions": {"pydantic_ai": pydantic_ai.__version__, "openai": openai.__version__},
            "docs": os.path.relpath(docs_path, W).replace("\\", "/"),
            "docs_sha256": hashlib.sha256(open(docs_path, "rb").read()).hexdigest()}


# ─── 分份（10-30 加）：一个 label 分成 n 份，各用一个 key、一个窗口同时跑，跑完合并回 <label>.jsonl ───

def shard_files(runs_dir: str, label: str) -> list:
    pat = re.compile(rf"{re.escape(label)}\.s\d+of\d+\.jsonl")
    return sorted(os.path.join(runs_dir, f) for f in os.listdir(runs_dir) if pat.fullmatch(f)) if os.path.isdir(runs_dir) else []


def shard_docs(docs: list, runs_dir: str, label: str, k: int, n: int) -> list:
    """第 k 份（共 n 份）：全部岗位里序号除以 n 余 k − 1 的，去掉这个 label 在主文件和各份文件里已成功的。"""
    done = set()
    for p in [os.path.join(runs_dir, f"{label}.jsonl")] + shard_files(runs_dir, label):
        if os.path.exists(p):
            for line in io.open(p, encoding="utf-8"):
                if line.strip():
                    r = json.loads(line)
                    if r.get("status") == "succeeded":
                        done.add(r["record_id"])
    return [d for i, d in enumerate(docs) if i % n == k - 1 and d["record_id"] not in done]


def shard_conflict(cmdline: str, label: str, spec: str | None, t8) -> bool:
    """另一个进程和这一份冲突：同一个 label 不分份跑，跑的是同一份，或者分的份数不同（份数不同时两边有重叠的岗位，
    例如 1/2 和 3/4；10-31 从两份改成四份时加的）。"""
    if not t8.label_in_cmdline(cmdline, label):
        return False
    m = re.search(r"--shard\s+(\d+/\d+)", cmdline)
    return m is None or m.group(1) == spec or (spec is not None and m.group(1).split("/")[1] != spec.split("/")[1])


def shard_others(label: str, spec: str, t8) -> list:
    import subprocess
    cmd = "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | Select-Object ProcessId, CommandLine | ConvertTo-Json -Compress"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout
    try:
        procs = json.loads(out or "[]")
    except ValueError:
        return []
    procs = [procs] if isinstance(procs, dict) else procs
    mine = {os.getpid(), os.getppid()}
    return [p["ProcessId"] for p in procs if p.get("CommandLine") and p["ProcessId"] not in mine
            and shard_conflict(p["CommandLine"], label, spec, t8)]


def merge_shards(runs_dir: str, label: str) -> int:
    """各份的行原样接到 <label>.jsonl 后面，份文件移进 _merged/（不删）。分析脚本只读主文件。"""
    parts, main = shard_files(runs_dir, label), os.path.join(runs_dir, f"{label}.jsonl")
    if os.path.exists(main) and os.path.getsize(main):
        with io.open(main, "rb") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                raise SystemExit(f"{main} 最后一行没写完，先处理好再合并")
    n = 0
    with io.open(main, "a", encoding="utf-8") as out:
        for p in parts:
            for line in io.open(p, encoding="utf-8"):
                if line.strip():
                    out.write(line.rstrip("\r\n") + "\n")
                    n += 1
    os.makedirs(os.path.join(runs_dir, "_merged"), exist_ok=True)
    for p in parts:
        os.replace(p, os.path.join(runs_dir, "_merged", os.path.basename(p)))
    print(f"{label}：{len(parts)} 份共 {n} 行接到 {os.path.basename(main)} 后面，份文件移进 _merged/")
    return n


async def run(a, key: str) -> int:
    t8 = _t8()
    docs = load_docs(a.docs)
    docs = docs[: a.limit] if a.limit else docs
    os.makedirs(a.runs_dir, exist_ok=True)
    part = a.label
    if a.shard:
        k, n = (int(x) for x in a.shard.split("/"))
        if not 1 <= k <= n:
            raise SystemExit("--shard 写成 k/n，1 ≤ k ≤ n")
        part = f"{a.label}.s{k}of{n}"
        lock = t8.hold_label(a.runs_dir, part, others=lambda _l: shard_others(a.label, a.shard, t8))   # noqa: F841
    else:
        if shard_files(a.runs_dir, a.label):
            raise SystemExit(f"{a.label} 还有没合并的分份结果：先跑 --merge-shards --label {a.label}，免得重复抽取")
        lock = t8.hold_label(a.runs_dir, a.label)   # noqa: F841  同一个 label 只让一个窗口跑，进程结束自动放开
    fp = fingerprint(a.label, a.model, a.docs, t8, a.concurrency)
    meta = os.path.join(a.runs_dir, f"{a.label}.meta.json")
    if os.path.exists(meta):
        diff = t8.config_diff(json.load(io.open(meta, encoding="utf-8")), fp)   # 并发数、脚本版本不算配置变了
        if diff:
            raise SystemExit(f"{a.label} 已有结果，但配置变了：{diff}。换一个 --label，不要混在一起。")
    else:
        json.dump({**fp, "started_at": t8.now()}, io.open(meta, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.makedirs(os.path.join(a.runs_dir, "_sessions"), exist_ok=True)   # 与 t8 相同，放子目录
    with io.open(os.path.join(a.runs_dir, "_sessions", f"{a.label}.sessions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"started_at": t8.now(), "runner_version": RUNNER_VERSION, "concurrency": a.concurrency,
                            "patient": a.patient, "shard": a.shard}) + "\n")
    if a.shard:
        docs = shard_docs(docs, a.runs_dir, a.label, k, n)
    raw_log = t8.RawLog(os.path.join(a.runs_dir, "_raw", a.label))
    agent = make_agent(t8.zhipu_model(a.model, key, raw_log=raw_log), t8)   # 嵌套的 Skill 会生成 $ref：照 T8 展开
    print(f"{a.model} · 英文提示 v1 · {len(docs)} 份 → {part}.jsonl · 并发 {a.concurrency}", flush=True)
    stats = await run_docs(agent, docs, os.path.join(a.runs_dir, f"{part}.jsonl"), t8, concurrency=a.concurrency,
                           patient=a.patient)
    print("完成：", stats)
    return 0


async def self_test() -> int:
    from pydantic_ai.exceptions import ModelHTTPError
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel
    t8 = _t8()
    assert bio_spans(["Strong", "Python", "and", "team", "work"], ["O", "B", "O", "B", "I"]) == ["Python", "team work"]
    assert bio_spans(["a", "b"], ["I", "I"]) == ["a b"]
    cases = {"Python": "software", "R": "software", "Microsoft Excel": "computer", "written communication": "writing",
             "customer communication": "customer_service", "teamwork": "social", "team leadership": "people_management",
             "attention to detail": "character", "problem solving": "cognitive", "financial analysis": "financial",
             "Spanish": "language", "project management": "project_management", "pipeline welding": "domain",
             "C++": "software", "C#": "software", ".NET": "software", "REST APIs": "software", "R&D": "domain",
             "excellent judgment": "domain", "digital marketing": "domain", "rest of the team": "domain"}
    wrong = {k: category_en(k) for k, v in cases.items() if category_en(k) != v}
    assert not wrong, wrong
    docs = [{"record_id": f"d{i}", "text": f"We need Python and teamwork. Posting {i}."} for i in range(3)]
    calls = {"n": 0}

    def fake(messages, info):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ModelHTTPError(status_code=429, model_name="fake", body={"error": {"code": "1305", "message": "busy"}})
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"skills": [
            {"name": "Python", "evidence": "We need Python"}, {"name": "teamwork", "evidence": "and teamwork"}]})])
    tmp = tempfile.mkdtemp(prefix="t43_selftest_")
    out = os.path.join(tmp, "x.jsonl")
    waited = []

    async def no_sleep(s):
        waited.append(s)
    stats = await run_docs(make_agent(FunctionModel(fake), t8), docs, out, t8, sleep=no_sleep)
    rows = [json.loads(l) for l in io.open(out, encoding="utf-8")]
    assert stats["succeeded"] == 3 and stats["transient_retries"] == 1 and waited == [t8.TRANSIENT_WAITS[0]], stats
    assert rows[0]["skills"][0] == {"name": "Python", "evidence": "We need Python"}
    stats2 = await run_docs(make_agent(FunctionModel(fake), t8), docs, out, t8, sleep=no_sleep)
    assert stats2["skipped_already_done"] == 3 and stats2["succeeded"] == 0, "续跑应跳过已成功的"
    out3 = os.path.join(tmp, "c.jsonl")
    stats3 = await run_docs(make_agent(FunctionModel(fake), t8), docs, out3, t8, sleep=no_sleep, concurrency=2)
    assert stats3["succeeded"] == 3, stats3
    assert sorted(json.loads(l)["record_id"] for l in io.open(out3, encoding="utf-8")) == ["d0", "d1", "d2"], "并发应每条恰好一行"

    def unauthorized(messages, info):
        raise ModelHTTPError(status_code=401, model_name="fake", body={"error": {"code": "1000"}})
    try:
        await run_docs(make_agent(FunctionModel(unauthorized), t8), docs, os.path.join(tmp, "y.jsonl"), t8, sleep=no_sleep)
        raise AssertionError("401 应当停下")
    except SystemExit:
        pass
    assert t8.extra_body("glm-4.7-flash")["thinking"] == {"type": "disabled"}
    sd = tempfile.mkdtemp(prefix="t43_shard_")                    # 分份：已成功的不管在哪个文件都跳过，失败的再试
    six = [{"record_id": f"d{i}", "text": "x"} for i in range(6)]
    with io.open(os.path.join(sd, "L.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"record_id": "d0", "status": "succeeded"}) + "\n" + json.dumps({"record_id": "d1", "status": "failed"}) + "\n")
    with io.open(os.path.join(sd, "L.s1of2.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"record_id": "d2", "status": "succeeded"}) + "\n")
    assert [d["record_id"] for d in shard_docs(six, sd, "L", 1, 2)] == ["d4"]
    assert [d["record_id"] for d in shard_docs(six, sd, "L", 2, 2)] == ["d1", "d3", "d5"]
    assert shard_conflict("py t43_english.py --label L --shard 1/2", "L", "1/2", t8)
    assert not shard_conflict("py t43_english.py --label L --shard 1/2", "L", "2/2", t8)
    assert shard_conflict("py t43_english.py --label L --model x", "L", "2/2", t8)
    assert not shard_conflict("py t43_english.py --label L2 --shard 1/2", "L", "1/2", t8)
    assert shard_conflict("py t43_english.py --label L --shard 1/2", "L", "3/4", t8), "份数不同会重叠，要等"
    assert not shard_conflict("py t43_english.py --label L --shard 1/4", "L", "3/4", t8)
    assert merge_shards(sd, "L") == 1 and not shard_files(sd, "L")
    assert [json.loads(l)["record_id"] for l in io.open(os.path.join(sd, "L.jsonl"), encoding="utf-8")] == ["d0", "d1", "d2"]
    assert os.path.exists(os.path.join(sd, "_merged", "L.s1of2.jsonl"))
    print("自检通过")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prepare-skillspan", action="store_true")
    p.add_argument("--prepare-nycjobs", action="store_true")
    p.add_argument("--prepare-usajobs", action="store_true")
    p.add_argument("--label")
    p.add_argument("--model", default="glm-5.3-flash")
    p.add_argument("--docs", default=SKILLSPAN_DOCS)
    p.add_argument("--runs-dir", default=RUNS)
    p.add_argument("--limit", type=int)
    p.add_argument("--concurrency", type=int, default=1, help="同时跑几条（默认 1）；只改同时发几条请求，不改请求内容")
    p.add_argument("--patient", action="store_true", help="排队、限流（如免费模型的 1305）时一直等下去，不放弃")
    p.add_argument("--shard", help="k/n：只跑这个 label 的第 k 份（序号除以 n 余 k − 1），写 <label>.s<k>of<n>.jsonl")
    p.add_argument("--merge-shards", action="store_true", help="各份都跑完后，把份文件接回 <label>.jsonl")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return asyncio.run(self_test())
    if a.merge_shards:
        t8 = _t8()
        if not a.label or t8.others_running(a.label):
            raise SystemExit("需要 --label，而且这个 label 的窗口都停了才能合并")
        merge_shards(a.runs_dir, a.label)
        return 0
    if a.prepare_skillspan:
        return prepare_skillspan()
    if a.prepare_nycjobs:
        return prepare_nycjobs()
    if a.prepare_usajobs:
        return prepare_usajobs()
    if not a.label:
        raise SystemExit("需要 --label")
    key = os.environ.get("ZHIPU_API_KEY") or getpass.getpass("粘贴智谱开放平台的 API Key（不会显示）：").strip()
    if not key:
        raise SystemExit("没有读到密钥")
    return asyncio.run(run(a, key))


if __name__ == "__main__":
    raise SystemExit(main())
