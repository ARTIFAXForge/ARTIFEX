# -*- coding: utf-8 -*-
"""T8 · 用语料抽取时的那版抽取器，在 T8 的 300 条上换一个模型再抽一遍（目前是智谱 GLM-4.7-Flash）

语料里 DeepSeek 的结果是 2026-07-24 用 llm-job-extractor/1.2.0（prompt 1.2.0、schema 1.2.0）抽的。跨模型比较要
「只换模型」，所以不用现在的后端（prompt 已到 1.3.3），而是把当时的抽取器代码原样取出来用：
  - 代码：提交 f00a493（07-23，抽取前最后一次改动抽取代码）的 backend/src/artifex，用 git archive 取到
    data/t8/_legacy_backend/f00a493/（已在 .gitignore）；启动时核对三个版本号都是 1.2.0
  - 领域目录：语料每条记录存着当时传给模型的 field_catalog，原样用
  - 输入：T8_docs.jsonl 的清洗结果，与语料逐字相同
  - 解码：与语料里的 DeepSeek 一致，贪心（智谱用 do_sample=false；temperature=0.0 照传）、不开思考；
    GLM-5.3 系列不能关思考，只能开着并把强度设为 low（reasoning_effort），这一点与语料不同，论文里要写明；
    输出走 pydantic-ai 的工具调用 final_result，语料里的 DeepSeek 也是；智谱只接受 tool_choice=auto；
    GLM 读不懂工具 schema 里的 $ref，所以把 $defs 原样展开成内联写法（等价，自检核对）
  - 重试：校验失败重试 2 次（当时的设置）；限流、超时、连不上、服务端 5xx 另外等待重试，不算抽取失败；
    连等 5 次仍不行就停下（这条不记失败），恢复后用同样的命令续跑
  - 连接：直连 open.bigmodel.cn，不走代理。导入旧代码时 magika（markitdown 的依赖）会 load_dotenv()，把后端
    backend/.env 读进环境变量（含本机代理 127.0.0.1:7897），导入完立即还原，这次运行不受后端配置影响
只换了「怎么连上模型」这一层；prompt、schema、校验和规范化都是当时的代码。

结果写 data/t8/runs/<label>.jsonl，格式与 t8_run_extraction.py 相同（T17 自动读取）；配置写 <label>.meta.json，续跑时核对。
每次请求和智谱的原始回复另记在 data/t8/runs/_raw/<label>/<record_id>.jsonl（不含请求头，所以没有密钥；已在 .gitignore），
抽取失败时可以查模型到底回了什么（被截断、没调工具、字段不合 schema……）。
密钥：环境变量 ZHIPU_API_KEY，或运行时从隐藏输入框粘贴（不回显、不写盘、不打印）。发给智谱的只有清洗后的 JD 文本和领域目录。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t8_run_legacy.py --self-test                      离线自检：语料里 DeepSeek 的输出回放必须原样通过；不联网
  python scripts/t8_run_legacy.py --label glm47flash_r1 --limit 3  先跑 3 条确认
  python scripts/t8_run_legacy.py --label glm47flash_r1            300 条（免费版一次只能一条，约几小时）
  python scripts/t8_run_legacy.py --label glm47flash_r2            同模型重跑：r1 vs r2
  python scripts/t8_run_legacy.py --label glm53flash_pool --docs data/t33/pool_docs.jsonl --runs-dir data/t33/glm_pool --limit 1000
                                                                   T33 文档池的前 1,000 条（第二对尺子，见 t33 分析计划改动 1）
"""
from __future__ import annotations

import argparse
import asyncio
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
import types

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
LEGACY_COMMIT = "f00a4937d0244a8542dc4f0c99b7dd51606ea619"
LEGACY_DIR = os.path.join(W, "data", "t8", "_legacy_backend", LEGACY_COMMIT[:7])
DOCS = os.path.join(W, "data", "t8", "T8_docs.jsonl")
RUNS = os.path.join(W, "data", "t8", "runs")
RUNNER_VERSION = "t8-legacy/1.4.0"
ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"
DEFAULT_MODEL = "glm-5.3-flash"                      # 新用户送了它 1500 万 token；免费的 glm-4.7-flash 高峰期一直 1305 排队
EXTRA_BODY = {"do_sample": False, "thinking": {"type": "disabled"}}


def extra_body(model_name: str) -> dict:
    """GLM-5.3 系列只能开思考（传 disabled 会报错），强度用最低的 low；其余模型关思考。"""
    if model_name.startswith("glm-5.3"):
        return {"do_sample": False, "thinking": {"type": "enabled"}, "reasoning_effort": "low"}
    return EXTRA_BODY
TEMPERATURE, VALIDATION_RETRIES = 0.0, 2           # 当时 Settings 的默认值（llm_temperature、llm_max_retries）
TIMEOUT_SECONDS = 600                               # 当时是 60 秒；高峰期和开着思考都慢，放宽只影响等多久，不影响抽取内容
                                                    # （太短反而有害：我们放弃了，智谱那边还在算，下一次就撞上 1302 速率限制）
TRANSIENT_WAITS = (15, 30, 60, 120, 240, 300, 300, 300)   # 限流、超时、5xx：等这么多秒再试（免费版高峰常报 1305 访问量过大，合计等约 23 分钟）


def legacy_src() -> str:
    """把当时的后端代码取出来（只取一次），返回要放进 sys.path 的目录。"""
    src = os.path.join(LEGACY_DIR, "backend", "src")
    if not os.path.isdir(os.path.join(src, "artifex")):
        blob = subprocess.run(["git", "-C", paths.REPO, "archive", "--format=tar", LEGACY_COMMIT, "backend/src/artifex"],
                              capture_output=True, check=True).stdout
        os.makedirs(LEGACY_DIR, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(blob)) as tf:
            tf.extractall(LEGACY_DIR, filter="data")
    return src


ENV_BEFORE_LEGACY = dict(os.environ)
sys.path.insert(0, legacy_src())
import artifex  # noqa: E402
from artifex.extraction import EXTRACTOR_VERSION, PROMPT_VERSION, SCHEMA_VERSION, JobPostingExtractor  # noqa: E402
from artifex.extraction.job_posting import JobExtractionError  # noqa: E402
from artifex.llm.prompts import JOB_POSTING_EXTRACTION_INSTRUCTIONS  # noqa: E402
from artifex.ontology import FieldCatalogEntry  # noqa: E402

for _k in set(os.environ) - set(ENV_BEFORE_LEGACY):   # 上面导入时 magika 读进来的后端 .env（代理、各家密钥），还原
    del os.environ[_k]
os.environ.update(ENV_BEFORE_LEGACY)

if not os.path.abspath(artifex.__file__).startswith(os.path.abspath(LEGACY_DIR)):
    raise SystemExit(f"导入的不是当时的后端：{artifex.__file__}")
if (EXTRACTOR_VERSION, PROMPT_VERSION, SCHEMA_VERSION) != ("llm-job-extractor/1.2.0", "1.2.0", "1.2.0"):
    raise SystemExit(f"版本号对不上：{EXTRACTOR_VERSION} / {PROMPT_VERSION} / {SCHEMA_VERSION}")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_docs(subset: str, path: str = DOCS) -> list[dict]:
    docs = [json.loads(l) for l in io.open(path, encoding="utf-8") if l.strip()]
    return [d for d in docs if d.get("within_subset")] if subset == "within" else docs


def corpus_records(record_ids) -> dict:
    want, out = set(record_ids), {}
    for line in io.open(paths.external("corpus"), encoding="utf-8"):
        r = json.loads(line)
        if r.get("record_id") in want:
            out[r["record_id"]] = r
    if want - set(out):
        raise SystemExit(f"语料里找不到 {len(want - set(out))} 条记录")
    return out


def field_catalogs(records: dict) -> dict:
    """语料里每条记录抽取时传给模型的领域目录 → {record_id: (FieldCatalogEntry, ...)}"""
    return {rid: tuple(FieldCatalogEntry(f["code"], f["display_name"], f.get("description")) for f in r["field_catalog"])
            for rid, r in records.items()}


class RawLog:
    """httpx 的 response 钩子：把请求体和智谱的原始回复追加到 <目录>/<当前 record_id>.jsonl。请求头不记，所以没有密钥。"""

    def __init__(self, directory: str):
        self.directory, self.record_id = directory, "_unknown"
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
        with io.open(os.path.join(self.directory, f"{self.record_id}.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def zhipu_model(model_name: str, api_key: str, http_client=None, raw_log: RawLog | None = None, inline_defs: bool = True):
    from openai import AsyncOpenAI, DefaultAsyncHttpxClient
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.profiles import InlineDefsJsonSchemaTransformer, merge_profile
    from pydantic_ai.profiles.openai import OpenAIModelProfile
    from pydantic_ai.providers.zai import ZaiProvider

    hooks = {"response": [raw_log]} if raw_log else {}
    client = AsyncOpenAI(base_url=ZHIPU_BASE_URL, api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=0,
                         http_client=http_client or DefaultAsyncHttpxClient(trust_env=False, event_hooks=hooks))   # 直连，不读环境变量里的代理
    class InlineDefsNoTitles(InlineDefsJsonSchemaTransformer):
        def transform(self, schema):                    # 原请求里没有 title（类型名），展开时也不带进来
            schema.pop("title", None)
            return schema

    provider = ZaiProvider(openai_client=client)       # pydantic-ai 自带的智谱配置；地址换成国内站
    extra = {"json_schema_transformer": InlineDefsNoTitles, "openai_supports_strict_tool_definition": False} if inline_defs else {}
    # 智谱只接受 tool_choice=auto；GLM 读不懂工具 schema 里的 $ref（10-28 试跑：引用类型的字段被填成字符串，连错 3 次），
    # 所以把 $defs 原样展开成内联写法，字段、类型、约束都不变（自检核对）。展开后 pydantic-ai 会给工具加 strict=true，
    # 原请求没有，所以关掉，请求的其余部分与不展开时逐字相同
    profile = merge_profile(provider.model_profile(model_name),
                            OpenAIModelProfile(openai_supports_tool_choice_required=False, **extra))
    return OpenAIChatModel(model_name, provider=provider, profile=profile, settings={"extra_body": extra_body(model_name)})


def resolve_refs(schema):
    """把 JSON Schema 里的 $ref 换成 $defs 里对应的定义（自检用：展开后的 schema 必须与此相同）。"""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk({**defs[node["$ref"].split("/")[-1]], **{k: v for k, v in node.items() if k != "$ref"}})
            return {k: walk(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node
    return walk(schema)


def make_extractor(model, model_name: str):
    settings = types.SimpleNamespace(llm_model=model_name, llm_max_retries=VALIDATION_RETRIES, llm_temperature=TEMPERATURE)
    return JobPostingExtractor(model, settings)       # 当时的构造方式：只读这三项设置


def _causes(error):
    while error is not None:
        yield error
        error = error.__cause__ or error.__context__


def http_status(error):
    from pydantic_ai.exceptions import ModelHTTPError
    return next((e.status_code for e in _causes(error) if isinstance(e, ModelHTTPError)), None)


def transient(error) -> bool:
    """限流、超时、连不上、服务端 5xx：基础设施问题，等一会儿再试；其余（含校验失败）记为抽取失败。"""
    import openai
    from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
    status = http_status(error)
    if status is not None:
        return status == 429 or status >= 500
    return any(isinstance(e, (openai.APITimeoutError, openai.APIConnectionError))
               or (isinstance(e, ModelAPIError) and not isinstance(e, ModelHTTPError)) for e in _causes(error))


def describe(error) -> str:
    """打印用：HTTP 状态码加智谱的错误码和说明（429 有好几种：并发、频率、当日额度、欠费……），或最底层的异常。"""
    from pydantic_ai.exceptions import ModelHTTPError
    http = next((e for e in _causes(error) if isinstance(e, ModelHTTPError)), None)
    if http is not None:
        body = http.body if isinstance(http.body, dict) else {}
        body = body["error"] if isinstance(body.get("error"), dict) else body
        return " ".join([f"HTTP {http.status_code}"] + [str(body[k]) for k in ("code", "message") if body.get(k)])[:200]
    root = list(_causes(error))[-1]
    return f"{type(root).__name__}: {root}"[:160]


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


async def run_docs(extractor, docs, catalogs, out_path, sleep=asyncio.sleep, raw_log: RawLog | None = None) -> dict:
    done = set()
    if os.path.exists(out_path):
        for line in io.open(out_path, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r.get("status") == "succeeded":
                    done.add(r["record_id"])
    todo = [d for d in docs if d["record_id"] not in done]
    stats = {"skipped_already_done": len(done), "succeeded": 0, "failed": 0, "transient_retries": 0}
    for i, doc in enumerate(todo, 1):                 # 免费版一次只能一条：顺序跑
        waits = list(TRANSIENT_WAITS)
        if raw_log:
            raw_log.record_id = doc["record_id"]
        while True:
            try:
                o = await extractor.extract(doc["cleaning_result"], fields=catalogs[doc["record_id"]])
                row = {"record_id": doc["record_id"], "status": "succeeded", "annotation": o.result.model_dump(mode="json"),
                       "input_tokens": o.input_tokens, "output_tokens": o.output_tokens, "latency_ms": o.latency_ms}
                break
            except JobExtractionError as error:
                if http_status(error) in (401, 403):
                    raise SystemExit(f"智谱拒绝了请求（HTTP {http_status(error)}）：密钥无效或没有这个模型的权限") from None
                if http_status(error) == 400 and " 1301 " not in describe(error) + " ":   # 1301 是内容审核，只关这一条
                    raise SystemExit(f"智谱说请求参数不对（{describe(error)}），后面的也会一样：先停下") from None
                if transient(error):
                    if not waits:                     # 网络或额度的问题，后面的也会一样：停下，不记失败
                        raise SystemExit(f"{doc['record_id']} 等了 {len(TRANSIENT_WAITS)} 次仍不行（{describe(error)}），先停下。"
                                         "恢复后用同样的命令续跑，已成功的会跳过。") from None
                    wait = waits.pop(0)
                    stats["transient_retries"] += 1
                    print(f"  {doc['record_id']}：{describe(error)}，{wait} 秒后重试", flush=True)
                    await sleep(wait)
                    continue
                row = {"record_id": doc["record_id"], "status": "failed", "error": str(error)[:500]}
                print(f"  {doc['record_id']} 抽取失败：{str(error)[:200]}"
                      + (f"（原始回复见 {os.path.join(raw_log.directory, doc['record_id'] + '.jsonl')}）" if raw_log else ""), flush=True)
                break
        row["finished_at"] = now()
        with io.open(out_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        stats[row["status"]] += 1
        if i == 1 or i % 10 == 0 or i == len(todo):
            print(f"  {i}/{len(todo)}  成功 {stats['succeeded']}  失败 {stats['failed']}  等待重试 {stats['transient_retries']} 次",
                  flush=True)
    return stats


def fingerprint(label, model_name, subset, docs, catalogs, docs_path: str = DOCS) -> dict:
    import openai
    import pydantic_ai
    cats = sorted({json.dumps([[f.code, f.display_name, f.description] for f in c], ensure_ascii=False)
                   for c in catalogs.values()})
    return {
        "label": label, "runner_version": RUNNER_VERSION, "model_name": model_name,
        "endpoint_hostname": "open.bigmodel.cn", "legacy_commit": LEGACY_COMMIT,
        "extractor_version": EXTRACTOR_VERSION, "prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION,
        "prompt_sha256": sha(JOB_POSTING_EXTRACTION_INSTRUCTIONS),
        "field_catalog_sha256": sha("\n".join(cats)), "field_catalogs_distinct": len(cats),
        "request": {"temperature": TEMPERATURE, "extra_body": extra_body(model_name), "tool_choice": "auto",
                    "output": "tool final_result", "tool_schema": "$defs inlined", "validation_retries": VALIDATION_RETRIES,
                    "timeout_seconds": TIMEOUT_SECONDS, "concurrency": 1},
        "versions": {"pydantic_ai": pydantic_ai.__version__, "openai": openai.__version__,
                     "python": platform.python_version()},
        "subset": subset, "docs": len(docs), "docs_sha256": hashlib.sha256(open(docs_path, "rb").read()).hexdigest(),
        "started_at": now(),
    }


async def run(a, key: str) -> int:
    runs = a.runs_dir
    all_docs = load_docs(a.subset, a.docs)
    catalogs = field_catalogs(corpus_records(d["record_id"] for d in all_docs))
    fp = fingerprint(a.label, a.model, a.subset, all_docs, catalogs, a.docs)   # 指纹按全部文档算，--limit 试跑后可以接着跑
    docs = all_docs[: a.limit] if a.limit else all_docs
    os.makedirs(runs, exist_ok=True)
    meta_path = os.path.join(runs, f"{a.label}.meta.json")
    if os.path.exists(meta_path):
        old = json.load(io.open(meta_path, encoding="utf-8"))
        diff = [k for k in fp if k != "started_at" and old.get(k) != fp[k]]
        if diff:
            raise SystemExit(f"{a.label} 已有结果，但配置变了：{diff}。换一个 --label，不要混在一起。")
    else:
        json.dump(fp, io.open(meta_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"{a.model} · 抽取器 {EXTRACTOR_VERSION}（提交 {LEGACY_COMMIT[:7]}）· {len(docs)} 条 → {a.label}.jsonl", flush=True)
    raw_log = RawLog(os.path.join(runs, "_raw", a.label))
    stats = await run_docs(make_extractor(zhipu_model(a.model, key, raw_log=raw_log), a.model), docs, catalogs,
                           os.path.join(runs, f"{a.label}.jsonl"), raw_log=raw_log)
    print("完成：", stats)
    return 0


async def self_test() -> int:
    import httpx
    from pydantic_ai.exceptions import ModelHTTPError
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel

    docs = load_docs("all")[:5]
    records = corpus_records(d["record_id"] for d in docs)
    catalogs = field_catalogs(records)
    tmp = tempfile.mkdtemp(prefix="t8_legacy_selftest_")
    try:
        # 1. 回放：把语料里 DeepSeek 当时的输出原样交给当时的抽取器，必须原样通过校验和规范化
        seen, fail_once = [], {"429": 1}
        marks = {d["record_id"]: json.dumps(max((s["text"] for s in d["cleaning_result"]["segments"]), key=len),
                                            ensure_ascii=False)[1:-1] for d in docs}   # 每条最长的一段，用来认出是哪条 JD

        def replay(messages, info):
            seen.append(messages)
            if fail_once["429"]:
                fail_once["429"] -= 1
                raise ModelHTTPError(status_code=429, model_name="fake", body={"error": {"code": "1302"}})
            prompt = "".join(p.content for m in messages for p in getattr(m, "parts", [])
                             if getattr(p, "part_kind", "") == "user-prompt" and isinstance(p.content, str))
            hits = [rid for rid, mark in marks.items() if mark in prompt]
            assert len(hits) == 1, hits
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, records[hits[0]]["annotation"])])

        out = os.path.join(tmp, "replay.jsonl")
        waited = []

        async def no_sleep(s):
            waited.append(s)
        stats = await run_docs(make_extractor(FunctionModel(replay), "fake"), docs, catalogs, out, sleep=no_sleep)
        rows = [json.loads(l) for l in io.open(out, encoding="utf-8")]
        assert stats["succeeded"] == 5 and stats["transient_retries"] == 1 and waited == [TRANSIENT_WAITS[0]], stats
        assert all(r["annotation"] == records[r["record_id"]]["annotation"] for r in rows), "回放结果与语料不一致"
        assert seen[0][0].instructions == JOB_POSTING_EXTRACTION_INSTRUCTIONS, "系统提示不是当时的 prompt"
        stats2 = await run_docs(make_extractor(FunctionModel(replay), "fake"), docs, catalogs, out, sleep=no_sleep)
        assert stats2["skipped_already_done"] == 5 and stats2["succeeded"] == 0, "续跑应跳过已成功的"

        # 2. 密钥无效：立刻停下，不逐条记失败
        def unauthorized(messages, info):
            raise ModelHTTPError(status_code=401, model_name="fake", body={})
        try:
            await run_docs(make_extractor(FunctionModel(unauthorized), "fake"), docs, catalogs,
                           os.path.join(tmp, "401.jsonl"), sleep=no_sleep)
            raise AssertionError("401 应当停下")
        except SystemExit:
            pass

        # 3. 一直 503（或一直连不上）：等完 5 次就停下，这条不记失败，恢复后续跑
        def busy(messages, info):
            raise ModelHTTPError(status_code=503, model_name="fake", body={})
        waited.clear()
        busy_out = os.path.join(tmp, "503.jsonl")
        try:
            await run_docs(make_extractor(FunctionModel(busy), "fake"), docs, catalogs, busy_out, sleep=no_sleep)
            raise AssertionError("一直 503 应当停下")
        except SystemExit:
            pass
        assert waited == list(TRANSIENT_WAITS) and not os.path.exists(busy_out), waited
        def bad_request(messages, info):
            raise ModelHTTPError(status_code=400, model_name="fake", body={"error": {"code": "1210", "message": "参数有误"}})
        try:
            await run_docs(make_extractor(FunctionModel(bad_request), "fake"), docs, catalogs,
                           os.path.join(tmp, "400.jsonl"), sleep=no_sleep)
            raise AssertionError("参数被拒应当停下")
        except SystemExit:
            pass
        assert not os.path.exists(os.path.join(tmp, "400.jsonl")), "参数被拒不应逐条记失败"
        assert describe(ModelHTTPError(status_code=429, model_name="fake", body={"code": "1302", "message": "并发过高"})) == "HTTP 429 1302 并发过高"
        assert describe(ModelHTTPError(status_code=429, model_name="fake", body={"error": {"code": "1305"}})) == "HTTP 429 1305"

        # 4. 线上请求的样子：用真实的智谱模型对象，换成本地假接口，核对发出去的参数
        sent = []
        rid = docs[0]["record_id"]

        def handler(request: httpx.Request) -> httpx.Response:
            sent.append(json.loads(request.content))
            args = json.dumps(records[rid]["annotation"], ensure_ascii=False)
            return httpx.Response(200, json={
                "id": "x", "object": "chat.completion", "created": 0, "model": DEFAULT_MODEL,
                "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                    "role": "assistant", "content": "",
                    "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "final_result", "arguments": args}}]}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
        raw_log = RawLog(os.path.join(tmp, "_raw"))
        raw_log.record_id = rid
        model = zhipu_model(DEFAULT_MODEL, "not-a-real-key", http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler), event_hooks={"response": [raw_log]}))
        o = await make_extractor(model, DEFAULT_MODEL).extract(docs[0]["cleaning_result"], fields=catalogs[rid])
        body = sent[0]
        raw = [json.loads(l) for l in io.open(os.path.join(tmp, "_raw", f"{rid}.jsonl"), encoding="utf-8")]
        assert len(raw) == 1 and raw[0]["request"] == body and raw[0]["response"]["choices"][0]["finish_reason"] == "tool_calls"
        assert "not-a-real-key" not in json.dumps(raw), "原始记录里不能有密钥"
        # 工具 schema：展开 $ref 后必须与不展开时（把引用代回去）完全相同，只是写法变了
        sent_plain = []

        def handler_plain(request: httpx.Request) -> httpx.Response:
            sent_plain.append(json.loads(request.content))
            return handler(request)
        plain = zhipu_model(DEFAULT_MODEL, "not-a-real-key", inline_defs=False,
                            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler_plain)))
        await make_extractor(plain, DEFAULT_MODEL).extract(docs[0]["cleaning_result"], fields=catalogs[rid])
        inlined, original = body["tools"][0]["function"]["parameters"], sent_plain[0]["tools"][0]["function"]["parameters"]
        assert "$ref" in json.dumps(original) and "$ref" not in json.dumps(inlined) and "$defs" not in inlined
        assert inlined == resolve_refs(original), "展开后的 schema 与原 schema 不等价"
        sent_plain[0]["tools"][0]["function"]["parameters"] = inlined
        assert sent_plain[0] == body, "除了 schema 的写法，请求的其余部分应完全相同"
        assert o.result.model_dump(mode="json") == records[rid]["annotation"]
        assert body["model"] == DEFAULT_MODEL and body.get("do_sample") is False
        assert {k: body.get(k) for k in extra_body(DEFAULT_MODEL)} == extra_body(DEFAULT_MODEL), {k: body.get(k) for k in ("thinking", "reasoning_effort")}
        assert extra_body("glm-4.7-flash")["thinking"] == {"type": "disabled"} and extra_body("glm-5.3-flash")["thinking"] == {"type": "enabled"}
        assert body.get("temperature") == 0.0 and body.get("tool_choice", "auto") == "auto", {k: body.get(k) for k in ("temperature", "tool_choice")}
        assert [t["function"]["name"] for t in body["tools"]] == ["final_result"]
        assert body["messages"][0]["content"] == JOB_POSTING_EXTRACTION_INSTRUCTIONS
        strict = body["tools"][0]["function"].get("strict")

        # 5. 直连：真跑时的客户端不读环境变量里的代理；抽完一条后环境变量仍与导入旧代码前相同（没留下后端 .env）
        assert zhipu_model(DEFAULT_MODEL, "not-a-real-key").client._client._trust_env is False, "应当直连"
        assert dict(os.environ) == ENV_BEFORE_LEGACY, sorted(set(os.environ) ^ set(ENV_BEFORE_LEGACY))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"自检通过（未联网）：导入的是 {EXTRACTOR_VERSION}（提交 {LEGACY_COMMIT[:7]}）；语料里 DeepSeek 的 5 条输出回放后与语料逐字相同；"
          f"限流会等待重试、一直不行就停下不记失败、续跑跳过已完成、密钥无效立即停下；直连智谱，不带后端 .env 的代理；"
          f"发给智谱的请求（{DEFAULT_MODEL}）：{json.dumps(extra_body(DEFAULT_MODEL), ensure_ascii=False)}、"
          f"temperature=0.0、tool_choice={body.get('tool_choice', '（不传，默认 auto）')}、工具 final_result（strict={strict}，"
          f"schema 的 $ref 已展开、与原 schema 等价）、"
          f"系统提示为当时的 prompt。")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", help="这次运行的名字，例如 glm47flash_r1；同名即续跑")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--subset", choices=("all", "within"), default="all", help="all=300 条；within=100 条子集")
    p.add_argument("--limit", type=int, help="只跑前 N 条（先用 3 条确认）")
    p.add_argument("--docs", default=DOCS, help="要抽的岗位（默认 T8 的 300 条）；例如 T33 的文档池 data/t33/pool_docs.jsonl")
    p.add_argument("--runs-dir", default=RUNS,
                   help="结果目录（默认 data/t8/runs，T17 会自动读）；跑别的文档时放到别处，例如 data/t33/glm_pool")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return asyncio.run(self_test())
    if not a.label:
        raise SystemExit("需要 --label")
    key = os.environ.get("ZHIPU_API_KEY") or getpass.getpass("粘贴智谱开放平台的 API Key（不会显示）：").strip()
    if not key:
        raise SystemExit("没有读到密钥")
    return asyncio.run(run(a, key))


if __name__ == "__main__":
    raise SystemExit(main())
