# -*- coding: utf-8 -*-
"""T58 · 用团队现行的抽取流程（主分支 7d8ac4d）在 T8 的 300 条上再抽一遍：模型不变（GLM-5.3-Flash），只换流程

计划：artifacts/t58_pipeline_switch_plan.md。对照是 t8_run_legacy.py 用 7 月流程（f00a493）跑的 glm53flash_r1。
  - 代码：提交 7d8ac4d 的 backend/src/artifex，用 git archive 取到 data/t8/_legacy_backend/7d8ac4d/（已在 .gitignore），
    一行不改；启动时核对版本号（llm-job-extractor/1.6.0、prompt 1.3.3、schema 1.3.0、structured-llm-langgraph/1.2.0）。
    两个版本的 artifex 不能在同一个进程里导入，所以另写这个脚本，t8_run_legacy 不动
  - 设置：只有地址、模型、推理强度 low、do_sample=false、temperature 0.0、重试预算 2、超时 600 秒由我们给
    （团队的模型配置在 git 忽略的文件里，不读）；其余用现行流程自己的默认：JSON 对象输出、系统提示末尾附 JSON Schema、
    输出上限 4,096 token、修复和重新生成的提示。现行流程对智谱不发送 temperature=0，这是它自己的规则
  - 连接：调用层照 create_llm_runtime 的构造（自检逐项核对），只换客户端：直连、不走代理、SDK 不自动重试、记原始回复。
    导入代码时 magika 会 load_dotenv() 把后端 .env 读进环境变量，导入完立即还原（同 t8_run_legacy）
  - 输入与 r1 相同：T8_docs.jsonl 的清洗结果（现行流程的输入校验 300 条都通过）、语料里每条 7 月的领域目录
  - 限流、超时、连不上、5xx：等待重试，不算抽取失败（等待表同 t8_run_legacy）；连等 8 次仍不行就停下，续跑时已成功的跳过
  - 每条最多两次机会：启动一次跑一遍没成功的；启动文件里跑两遍
结果写 data/t8/head_runs/<label>.jsonl（T17 不读）；配置写 <label>.meta.json，续跑时核对；每次请求的请求体和接口的原始回复
记在 data/t8/head_runs/_raw/<label>/<record_id>.jsonl（不含请求头，所以没有密钥）。
密钥：环境变量 ZHIPU_API_KEY，或运行时从隐藏输入框粘贴（不回显、不写盘、不打印）。发给接口的只有清洗后的 JD 文本和领域目录。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t58_run_current.py --self-test                                   离线自检，不联网
  python scripts/t58_run_current.py --label glm53flash_head_r1 --concurrency 32
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import contextvars
import datetime
import getpass
import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
HEAD_COMMIT = "7d8ac4d48563ec05e02ff769de1b09f51c551cbe"
HEAD_DIR = os.path.join(W, "data", "t8", "_legacy_backend", HEAD_COMMIT[:7])
DOCS = os.path.join(W, "data", "t8", "T8_docs.jsonl")
RUNS = os.path.join(W, "data", "t8", "head_runs")
RUNNER_VERSION = "t58-head/1.0.0"
BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"
MODEL = "glm-5.3-flash"
PROFILE = {"temperature": 0.0, "max_retries": 2, "timeout_seconds": 600.0, "reasoning_effort": "low",
           "body": {"do_sample": False}}                     # 计划第二节：只有这几项由我们给
EXPECTED_VERSIONS = ("llm-job-extractor/1.6.0", "1.3.3", "1.3.0", "structured-llm-langgraph/1.2.0", "structured-output-graph/1.1.0")
TRANSIENT_WAITS = (15, 30, 60, 120, 240, 300, 300, 300)     # 同 t8_run_legacy


def head_src() -> str:
    """把现行的后端代码取出来（只取一次），返回要放进 sys.path 的目录。"""
    src = os.path.join(HEAD_DIR, "backend", "src")
    if not os.path.isdir(os.path.join(src, "artifex")):
        blob = subprocess.run(["git", "-C", paths.REPO, "archive", "--format=tar", HEAD_COMMIT, "backend/src/artifex"],
                              capture_output=True, check=True).stdout
        os.makedirs(HEAD_DIR, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(blob)) as tf:
            tf.extractall(HEAD_DIR, filter="data")
    return src


ENV_BEFORE_HEAD = dict(os.environ)
sys.path.insert(0, head_src())
import artifex  # noqa: E402
from artifex.core.settings import LLMProfileSettings  # noqa: E402
from artifex.extraction import (EXTRACTOR_VERSION, PROMPT_VERSION, SCHEMA_VERSION, JobExtractionError,  # noqa: E402
                                JobExtractionResult, JobPostingExtractor)
from artifex.extraction import job_posting as head_job_posting  # noqa: E402
from artifex.llm import model as head_llm  # noqa: E402
from artifex.llm import runtime as head_runtime  # noqa: E402
from artifex.llm.prompts import (JOB_POSTING_EXTRACTION_INSTRUCTIONS,  # noqa: E402
                                 JOB_POSTING_EXTRACTION_REGENERATION_INSTRUCTIONS)
from artifex.ontology import FieldCatalogEntry  # noqa: E402

for _k in set(os.environ) - set(ENV_BEFORE_HEAD):   # 上面导入时 magika 读进来的后端 .env（代理、各家密钥），还原
    del os.environ[_k]
os.environ.update(ENV_BEFORE_HEAD)

if not os.path.abspath(artifex.__file__).startswith(os.path.abspath(HEAD_DIR)):
    raise SystemExit(f"导入的不是 7d8ac4d 的后端：{artifex.__file__}")
if (EXTRACTOR_VERSION, PROMPT_VERSION, SCHEMA_VERSION, head_runtime.RUNTIME_VERSION, head_runtime.GRAPH_VERSION) != EXPECTED_VERSIONS:
    raise SystemExit(f"版本号对不上：{EXTRACTOR_VERSION} / {PROMPT_VERSION} / {SCHEMA_VERSION} / {head_runtime.RUNTIME_VERSION}")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def load_docs(path: str = DOCS) -> list[dict]:
    return [json.loads(l) for l in io.open(path, encoding="utf-8") if l.strip()]


def field_catalogs(record_ids) -> dict:
    """语料里每条记录 7 月抽取时传给模型的领域目录 → {record_id: (FieldCatalogEntry, ...)}，同 r1。"""
    want, out = set(record_ids), {}
    for line in io.open(paths.external("corpus"), encoding="utf-8"):
        r = json.loads(line)
        if r.get("record_id") in want:
            out[r["record_id"]] = tuple(FieldCatalogEntry(f["code"], f["display_name"], f.get("description"))
                                        for f in r["field_catalog"])
    if want - set(out):
        raise SystemExit(f"语料里找不到 {len(want - set(out))} 条记录")
    return out


def profile(key: str) -> LLMProfileSettings:
    return LLMProfileSettings(base_url=BASE_URL, api_key=key, model=MODEL, **PROFILE)


RECORD = contextvars.ContextVar("record_id", default="_unknown")   # 当前这一路在抽哪条；并发时各路互不干扰


class RawLog:
    """httpx 的 response 钩子：把请求体和接口的原始回复追加到 <目录>/<当前 record_id>.jsonl。请求头不记，所以没有密钥。"""

    def __init__(self, directory: str):
        self.directory, self.served = directory, collections.Counter()
        os.makedirs(directory, exist_ok=True)

    async def __call__(self, response) -> None:
        await response.aread()

        def load(raw: bytes):
            try:
                return json.loads(raw)
            except ValueError:
                return raw.decode("utf-8", "replace")
        row = {"at": now(), "status": response.status_code, "request": load(response.request.content),
               "response": load(response.content)}
        if isinstance(row["response"], dict) and row["response"].get("choices"):
            self.served[row["response"].get("model")] += 1
        with io.open(os.path.join(self.directory, f"{RECORD.get()}.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def make_runtime(config: LLMProfileSettings, http_client):
    """照 head_llm.create_llm_runtime 的构造（自检逐项核对），只换客户端：直连、SDK 不自动重试（由 run_docs 等待重试）、记原始回复。"""
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=config.api_key.get_secret_value(), base_url=config.base_url, timeout=config.timeout_seconds,
                         max_retries=0, default_headers=config.headers or None, http_client=http_client)
    backend = head_llm.detect_llm_backend(config.base_url)
    host = head_llm._endpoint_hostname(config.base_url) or "openai-compatible"

    def strategy(model_name):
        return head_llm.structured_output_strategy(backend, model_name, endpoint_hostname=host)

    def capabilities(model_name):
        return head_llm.model_request_capabilities(backend, model_name, endpoint_hostname=host)
    return head_runtime.OpenAICompatibleRuntime(
        client, model_name=config.model, provider=(config.provider_id if config.provider_id != "unknown" else backend),
        request_provider=backend, endpoint_hostname=host, base_url=config.base_url, timeout_seconds=config.timeout_seconds,
        default_retries=config.max_retries, default_model_settings=head_llm.build_llm_model_settings(config),
        route_config_version=config.route_config_version, output_strategy=strategy(config.model),
        request_capabilities=capabilities(config.model), output_strategy_resolver=strategy,
        request_capabilities_resolver=capabilities)


RUNTIME_FIELDS = ("model_name", "provider", "_request_provider", "endpoint_hostname", "base_url", "timeout_seconds", "max_retries",
                  "_default_model_settings", "route_config_version", "output_strategy", "request_capabilities")


def system_prompt() -> str:
    """现行调用层 run() 拼出的系统提示（自检核对与实际请求逐字相同）。"""
    return (f"{JOB_POSTING_EXTRACTION_INSTRUCTIONS.strip()}\n\n"
            "Always respond with a JSON object that matches the supplied JSON "
            "Schema. Do not wrap it in Markdown or add explanatory text.\n"
            f"JSON Schema:\n{head_runtime._render_schema(JobExtractionResult)}").strip()


def _causes(error):
    while error is not None:
        yield error
        error = error.__cause__ or error.__context__


def api_error(error):
    import openai
    return next((e for e in _causes(error) if isinstance(e, openai.APIStatusError)), None)


def http_status(error):
    e = api_error(error)
    return None if e is None else e.status_code


def transient(error) -> bool:
    """限流、超时、连不上、服务端 5xx：基础设施问题，等一会儿再试；其余（含校验失败）记为抽取失败。"""
    import httpx
    import openai
    status = http_status(error)
    if status is not None:
        return status == 429 or status >= 500
    return any(isinstance(e, (openai.APITimeoutError, openai.APIConnectionError, httpx.TransportError, TimeoutError))
               for e in _causes(error))


def describe(error) -> str:
    """打印用：HTTP 状态码加智谱的错误码和说明，或最底层的异常。"""
    e = api_error(error)
    if e is not None:
        body = e.body if isinstance(e.body, dict) else {}
        body = body["error"] if isinstance(body.get("error"), dict) else body
        return " ".join([f"HTTP {e.status_code}"] + [str(body[k]) for k in ("code", "message") if body.get(k)])[:200]
    root = list(_causes(error))[-1]
    return f"{type(root).__name__}: {root}"[:160]


def quota_stop(error) -> str | None:
    """智谱的 429 里有两种等也没用：1113 账号额度用完，1304 当天调用次数到上限。直接停下，换号或改天续跑。"""
    text = describe(error) + " "
    if " 1113 " in text:
        return f"这个账号的额度用完了（{describe(error)}）：换下一个号的 key，用同样的命令续跑，已成功的会跳过"
    if " 1304 " in text:
        return f"这个账号今天的调用次数到上限了（{describe(error)}）：明天或换一个号的 key 续跑，已成功的会跳过"
    return None


class StopRun(Exception):
    """整批停下（密钥无效、参数不对、额度用完、等够了还不行）：不再取新的，别的几路写完手上那条再停。"""


async def run_pool(todo: list, one, out_path: str, stats: dict, concurrency: int = 1) -> None:
    """同时跑 concurrency 路（同 t8_run_legacy）：one(doc) 返回要写的一行，按完成顺序追加到 out_path。"""
    queue, stop, n = list(reversed(todo)), [], [0]

    async def worker():
        while queue and not stop:
            doc = queue.pop()
            RECORD.set(doc["record_id"])
            try:
                row = await one(doc)
            except StopRun as error:
                stop.append(str(error))
                return
            row["finished_at"] = now()
            with io.open(out_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            stats[row["status"]] += 1
            n[0] += 1
            if n[0] == 1 or n[0] % 10 == 0 or n[0] == len(todo):
                print(f"  {n[0]}/{len(todo)}  成功 {stats['succeeded']}  失败 {stats['failed']}  等待重试 {stats['transient_retries']} 次",
                      flush=True)
    await asyncio.gather(*(worker() for _ in range(max(1, min(concurrency, len(todo))))))
    if stop:
        raise SystemExit(stop[0])


async def run_docs(extractor, docs, catalogs, out_path, sleep=asyncio.sleep, concurrency: int = 1) -> dict:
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
        waits = iter(TRANSIENT_WAITS)
        while True:
            try:
                o = await extractor.extract(doc["cleaning_result"], fields=catalogs[doc["record_id"]])
            except JobExtractionError as error:
                status = http_status(error)
                if status in (401, 403):
                    raise StopRun(f"智谱拒绝了请求（HTTP {status}）：密钥无效或没有这个模型的权限") from None
                quota = quota_stop(error)
                if quota:
                    raise StopRun(quota) from None
                # 1301 是智谱的内容审核，只关这一条；别的 400、422 后面的也会一样
                if status == 422 or (status == 400 and " 1301 " not in describe(error) + " "):
                    raise StopRun(f"智谱说请求参数不对（{describe(error)}），后面的也会一样：先停下") from None
                if transient(error):
                    wait = next(waits, None)
                    if wait is None:
                        raise StopRun(f"{doc['record_id']} 等了 {len(TRANSIENT_WAITS)} 次仍不行（{describe(error)}），先停下。"
                                      "恢复后用同样的命令续跑，已成功的会跳过。") from None
                    stats["transient_retries"] += 1
                    print(f"  {doc['record_id']}：{describe(error)}，{wait} 秒后重试", flush=True)
                    await sleep(wait)
                    continue
                print(f"  {doc['record_id']} 抽取失败：{str(error)[:200]}", flush=True)
                return {"record_id": doc["record_id"], "status": "failed", "error": str(error)[:500]}
            env = o.raw_response or {}
            return {"record_id": doc["record_id"], "status": "succeeded", "annotation": o.result.model_dump(mode="json"),
                    "input_tokens": o.input_tokens, "output_tokens": o.output_tokens, "latency_ms": o.latency_ms,
                    "usage_details": o.usage_details or {}, "attempts": env.get("attempt"),
                    "retry_mode": (env.get("retry") or {}).get("mode"), "finish_reason": env.get("finish_reason"),
                    "served_model": env.get("actual_model")}
    await run_pool(todo, one, out_path, stats, concurrency)
    return stats


def fingerprint(label: str, docs: list, catalogs: dict, concurrency: int = 1) -> dict:
    import langgraph
    import openai
    import pydantic
    from importlib.metadata import version
    config = profile("x")
    cats = sorted({json.dumps([[f.code, f.display_name, f.description] for f in c], ensure_ascii=False) for c in catalogs.values()})
    extractor = JobPostingExtractor(make_runtime(config, None), config)
    return {
        "label": label, "runner_version": RUNNER_VERSION, "model_name": MODEL, "endpoint_hostname": "open.bigmodel.cn",
        "head_commit": HEAD_COMMIT, "extractor_version": EXTRACTOR_VERSION, "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION, "runtime_version": head_runtime.RUNTIME_VERSION, "graph_version": head_runtime.GRAPH_VERSION,
        "system_prompt_sha256": sha(system_prompt()), "regeneration_instructions_sha256": sha(JOB_POSTING_EXTRACTION_REGENERATION_INSTRUCTIONS),
        "field_catalog_sha256": sha("\n".join(cats)), "field_catalogs_distinct": len(cats),
        "profile": {**PROFILE, "base_url": BASE_URL, "model": MODEL},
        "request": {"model_settings": extractor._model_settings, "retries": extractor._retries,
                    "output_strategy": extractor.output_strategy, "client": "AsyncOpenAI direct, max_retries 0",
                    "concurrency": concurrency},
        "versions": {"openai": openai.__version__, "langgraph": version("langgraph"), "pydantic": pydantic.__version__,
                     "python": platform.python_version()},
        "docs": len(docs), "docs_sha256": hashlib.sha256(open(DOCS, "rb").read()).hexdigest(), "started_at": now(),
    }


def config_diff(old: dict, new: dict) -> list:
    """续跑时核对配置：并发数、脚本版本、开始时间不影响抽取内容，不算变了（每次启动另记在 _sessions/）。"""
    def strip(d):
        return {**d, "request": {k: v for k, v in (d.get("request") or {}).items() if k != "concurrency"}}
    old, new = strip(old), strip(new)
    return [k for k in new if k not in ("started_at", "runner_version") and old.get(k) != new[k]]


def hold_label(runs: str, label: str, poll: int = 60):
    """同一个 label 同一时间只让一个进程跑：锁住 <label>.lock 的第一个字节（进程退出时系统自动放开）；
    被别的窗口锁着就每分钟看一次。返回打开着的锁文件，调用方要一直拿着它。"""
    import msvcrt
    import time
    f = io.open(os.path.join(runs, f"{label}.lock"), "a+b")
    told = False
    while True:
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return f
        except OSError:
            if not told:
                print(f"另一个窗口正在跑 {label}：这个窗口每分钟看一次，等它停了再接着跑。不想等就关掉这个窗口。", flush=True)
                told = True
            time.sleep(poll)


async def run(a, key: str) -> int:
    from openai import DefaultAsyncHttpxClient
    docs = load_docs()
    catalogs = field_catalogs(d["record_id"] for d in docs)
    fp = fingerprint(a.label, docs, catalogs, a.concurrency)
    docs = docs[: a.limit] if a.limit else docs
    os.makedirs(RUNS, exist_ok=True)
    lock = hold_label(RUNS, a.label)   # noqa: F841  拿到锁才往下走；进程结束自动放开
    meta_path = os.path.join(RUNS, f"{a.label}.meta.json")
    if os.path.exists(meta_path):
        diff = config_diff(json.load(io.open(meta_path, encoding="utf-8")), fp)
        if diff:
            raise SystemExit(f"{a.label} 已有结果，但配置变了：{diff}。换一个 --label，不要混在一起。")
    else:
        json.dump(fp, io.open(meta_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.makedirs(os.path.join(RUNS, "_sessions"), exist_ok=True)
    with io.open(os.path.join(RUNS, "_sessions", f"{a.label}.sessions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"started_at": now(), "runner_version": RUNNER_VERSION, "concurrency": a.concurrency,
                            "limit": a.limit}) + "\n")
    print(f"{MODEL} · 现行流程 {EXTRACTOR_VERSION}（提交 {HEAD_COMMIT[:7]}，prompt {PROMPT_VERSION}、schema {SCHEMA_VERSION}）"
          f" · {len(docs)} 条 → {a.label}.jsonl · 并发 {a.concurrency}", flush=True)
    raw_log = RawLog(os.path.join(RUNS, "_raw", a.label))
    http_client = DefaultAsyncHttpxClient(trust_env=False, event_hooks={"response": [raw_log]})   # 直连，不读环境变量里的代理
    config = profile(key)
    extractor = JobPostingExtractor(make_runtime(config, http_client), config)
    try:
        stats = await run_docs(extractor, docs, catalogs, os.path.join(RUNS, f"{a.label}.jsonl"), concurrency=a.concurrency)
        print("完成：", stats)
    finally:
        if raw_log.served:
            print(f"接口报的模型名：{dict(raw_log.served)}", flush=True)
    return 0


def fake_result(doc: dict, catalog: tuple, skill: str = "沟通能力强") -> dict:
    """自检用：一份能通过 1.3.0 校验的回复（证据引用这条岗位真实的第一个片段，领域取目录里的第一个）。"""
    seg = [doc["cleaning_result"]["segments"][0]["segment_id"]]
    text = {"text": "负责岗位的日常工作", "confidence": 0.7, "evidence_segment_ids": seg}
    return {"schema_version": "1.3.0", "normalized_title": doc["cleaning_result"].get("normalized_title") or "岗位",
            "normalized_title_confidence": 0.9, "normalized_title_evidence_segment_ids": seg,
            "field": catalog[0].code, "field_confidence": 0.8, "field_evidence_segment_ids": seg,
            "level": "junior", "level_confidence": 0.6, "level_evidence_segment_ids": seg,
            "definition": text, "responsibilities": [text],
            "skills": [{"name": skill, "category": "interpersonal", "requirement_type": "required", "weight": 0.5,
                        "confidence": 0.8, "evidence_segment_ids": seg}],
            "application_scenarios": [], "overall_confidence": 0.8, "warnings": []}


async def self_test() -> int:
    import httpx
    docs = load_docs()[:4]
    catalogs = field_catalogs(d["record_id"] for d in docs)
    ids = [d["record_id"] for d in docs]
    config = profile("dummy-key-for-self-test")
    # 1. 调用层的构造与 create_llm_runtime 逐项相同（只换了客户端）
    ref, mine = head_llm.create_llm_runtime(config), make_runtime(config, None)
    for k in RUNTIME_FIELDS:
        assert getattr(ref, k) == getattr(mine, k), (k, getattr(ref, k), getattr(mine, k))
    assert mine._client.max_retries == 0 and mine.output_strategy == "json_object"
    # 2. 回放：按 record_id 给不同的回复（429 一次后成功；规范化；三次校验都不过；内容审核）
    calls, bad_left = collections.Counter(), {"x": 2}

    def handler(request: httpx.Request) -> httpx.Response:
        rid = RECORD.get()
        calls[rid] += 1
        body = json.loads(request.content)
        seen.append((rid, body))
        if rid == ids[0] and calls[rid] == 1:
            return httpx.Response(429, json={"error": {"code": "1302", "message": "并发过高"}})
        if rid == ids[3]:
            return httpx.Response(400, json={"error": {"code": "1301", "message": "内容不安全"}})
        if rid == ids[2] and bad_left["x"]:
            content = "{}"
        else:
            content = json.dumps(fake_result(docs[ids.index(rid)], catalogs[rid]), ensure_ascii=False)
        return httpx.Response(200, json={"id": "r", "object": "chat.completion", "created": 0, "model": "glm-5.3-flash",
                                         "choices": [{"index": 0, "finish_reason": "stop",
                                                      "message": {"role": "assistant", "content": content}}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})
    seen, waited = [], []

    async def no_sleep(s):
        waited.append(s)
    tmp = tempfile.mkdtemp(prefix="t58_selftest_")
    try:
        raw = RawLog(os.path.join(tmp, "_raw"))
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler), event_hooks={"response": [raw]})
        extractor = JobPostingExtractor(make_runtime(config, client), config)
        out = os.path.join(tmp, "run.jsonl")
        stats = await run_docs(extractor, docs, catalogs, out, sleep=no_sleep, concurrency=2)
        rows = {json.loads(l)["record_id"]: json.loads(l) for l in io.open(out, encoding="utf-8")}
        assert stats["succeeded"] == 2 and stats["failed"] == 2 and stats["transient_retries"] == 1 and waited == [15], stats
        assert rows[ids[1]]["annotation"]["skills"][0]["name"] == "沟通能力", "现行流程自己的技能名规范化应当生效"
        assert rows[ids[1]]["attempts"] == 1 and rows[ids[1]]["served_model"] == "glm-5.3-flash"
        assert calls[ids[2]] == 3 and rows[ids[2]]["status"] == "failed", "校验不过时按重试预算 2 再试两次，然后记失败"
        assert calls[ids[3]] == 1 and rows[ids[3]]["status"] == "failed", "内容审核只关这一条，不重试、不停下"
        # 3. 请求：只多这几项；系统提示与现行调用层拼出的逐字相同；用户提示是现行流程渲染的
        rid, body = next(x for x in seen if x[0] == ids[1])
        assert {k: v for k, v in body.items() if k != "messages"} == {
            "model": "glm-5.3-flash", "do_sample": False, "max_tokens": 4096, "reasoning_effort": "low",
            "response_format": {"type": "json_object"}, "thinking": {"type": "enabled", "clear_thinking": False}}, body
        assert [m["role"] for m in body["messages"]] == ["system", "user"] and body["messages"][0]["content"] == system_prompt()
        assert body["messages"][1]["content"].startswith("请抽取以下岗位信息：\n{\"schema_version\": \"1.3.0\"")
        seg_text = docs[1]["cleaning_result"]["segments"][0]["text"]
        assert json.dumps(seg_text, ensure_ascii=False)[1:-1] in body["messages"][1]["content"]
        # 4. 续跑：已成功的跳过，失败的再给一次机会
        bad_left["x"] = 0
        stats2 = await run_docs(extractor, docs, catalogs, out, sleep=no_sleep)
        assert stats2["skipped_already_done"] == 2 and stats2["succeeded"] == 1 and stats2["failed"] == 1, stats2
        # 5. 密钥无效：整批停下
        bad = JobPostingExtractor(make_runtime(config, httpx.AsyncClient(transport=httpx.MockTransport(
            lambda r: httpx.Response(401, json={"error": {"code": "1000", "message": "身份验证失败"}})))), config)
        try:
            await run_docs(bad, docs[:1], catalogs, os.path.join(tmp, "bad.jsonl"), sleep=no_sleep)
            raise AssertionError("401 应当停下")
        except SystemExit as e:
            assert "401" in str(e)
        # 6. 原始记录里没有密钥；配置指纹不含密钥，续跑核对忽略并发数
        for p in os.listdir(os.path.join(tmp, "_raw")):
            assert "dummy-key" not in io.open(os.path.join(tmp, "_raw", p), encoding="utf-8").read()
        fp1, fp2 = fingerprint("x", docs, catalogs, 1), fingerprint("x", docs, catalogs, 32)
        assert config_diff(fp1, fp2) == [] and "dummy" not in json.dumps(fp1)
        assert fp1["request"]["model_settings"] == {"extra_body": {"do_sample": False}, "thinking": True,
                                                    "reasoning_effort": "low", "max_tokens": 4096}, fp1["request"]
        # 7. 300 条清洗结果都能通过现行流程的输入校验
        for d in load_docs():
            head_job_posting._CLEANING_RESULT_ADAPTER.validate_python(d["cleaning_result"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("自检通过：调用层与 create_llm_runtime 逐项相同；请求只多 do_sample、max_tokens、reasoning_effort、response_format、"
          "thinking；系统提示逐字相同；限流等待重试，校验不过按预算再试后记失败，内容审核只关这一条，401 整批停下；"
          "续跑跳过已成功的；原始记录和指纹里没有密钥；300 条清洗结果都通过输入校验")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", help="这次运行的名字，例如 glm53flash_head_r1；同名即续跑")
    p.add_argument("--limit", type=int, help="只跑前 N 条（先用 3 条确认）")
    p.add_argument("--concurrency", type=int, default=1, help="同时跑几条（默认 1）；只改同时发几条请求，不改请求内容")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return asyncio.run(self_test())
    if not a.label:
        raise SystemExit("需要 --label")
    if a.concurrency < 1:
        raise SystemExit("--concurrency 至少是 1")
    key = os.environ.get("ZHIPU_API_KEY") or getpass.getpass("粘贴智谱开放平台的 API Key（不会显示）：").strip()
    if not key:
        raise SystemExit("没有读到密钥")
    return asyncio.run(run(a, key))


if __name__ == "__main__":
    raise SystemExit(main())
