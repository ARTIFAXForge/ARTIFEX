# -*- coding: utf-8 -*-
"""T8 · 用语料抽取时的那版抽取器，在 T8 的 300 条上换一个模型再抽一遍（智谱 GLM-4.7/5.3-Flash；DeepSeek 同名重跑）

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
  - DeepSeek（T43 改动 2「同名重跑」）：--model deepseek-v4-flash 时连官方地址 api.deepseek.com，模型的建法照搬当时的
    artifex.llm.model.create_llm_model（DeepSeekProvider，不加任何设置；自检核对发出的请求与它逐字相同），只放宽超时。
    官方现在默认开思考（强度 high），当时的代码不传思考参数，照样不传；--no-thinking 只多传 thinking: disabled。
    DeepSeek 要花钱：--budget-yuan 按高峰价估算花费（只往高里算），到了就停
  - 并发：--concurrency N 同时跑 N 条（默认 1，与原来逐条顺序跑完全相同），只改同时发几条，不改请求内容；
    每次启动的并发数记在 _sessions/<label>.sessions.jsonl
只换了「怎么连上模型」这一层；prompt、schema、校验和规范化都是当时的代码。

结果写 data/t8/runs/<label>.jsonl，格式与 t8_run_extraction.py 相同（T17 自动读取）；配置写 <label>.meta.json，续跑时核对。
每次请求和接口的原始回复另记在 data/t8/runs/_raw/<label>/<record_id>.jsonl（不含请求头，所以没有密钥；已在 .gitignore），
抽取失败时可以查模型到底回了什么（被截断、没调工具、字段不合 schema……）。
密钥：环境变量 ZHIPU_API_KEY（DeepSeek 用 DEEPSEEK_API_KEY），或运行时从隐藏输入框粘贴（不回显、不写盘、不打印）。
发给接口的只有清洗后的 JD 文本和领域目录。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t8_run_legacy.py --self-test                      离线自检：语料里 DeepSeek 的输出回放必须原样通过；不联网
  python scripts/t8_run_legacy.py --label glm47flash_r1 --limit 3  先跑 3 条确认
  python scripts/t8_run_legacy.py --label glm47flash_r1            300 条（免费版一次只能一条，约几小时）
  python scripts/t8_run_legacy.py --label glm47flash_r2            同模型重跑：r1 vs r2
  python scripts/t8_run_legacy.py --label glm53flash_pool --docs data/t33/pool_docs.jsonl --runs-dir data/t33/glm_pool --limit 1000
                                                                   T33 文档池的前 1,000 条（第二对尺子，见 t33 分析计划改动 1）
  python scripts/t8_run_legacy.py --label dsv4flash_samename_r1 --model deepseek-v4-flash --concurrency 10
                                                                   T43 改动 2：7 月的代码、同一个模型名，原样再跑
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
import types

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
LEGACY_COMMIT = "f00a4937d0244a8542dc4f0c99b7dd51606ea619"
LEGACY_DIR = os.path.join(W, "data", "t8", "_legacy_backend", LEGACY_COMMIT[:7])
DOCS = os.path.join(W, "data", "t8", "T8_docs.jsonl")
RUNS = os.path.join(W, "data", "t8", "runs")
RUNNER_VERSION = "t8-legacy/1.7.0"
ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"       # 7 月语料抽取用的官方地址（语料里 model_provider = api.deepseek.com）
DEEPSEEK_PEAK_YUAN = {"hit": 0.04, "miss": 2.0, "out": 8.0}   # 每百万 token 的高峰价（官网 2026-10-29；空闲时段半价）
DEFAULT_MODEL = "glm-5.3-flash"                      # 新用户送了它 1500 万 token；免费的 glm-4.7-flash 高峰期一直 1305 排队
EXTRA_BODY = {"do_sample": False, "thinking": {"type": "disabled"}}
PROVIDER_NAME = {"zhipu": "智谱", "deepseek": "DeepSeek"}


def provider_of(model_name: str) -> str:
    return "deepseek" if model_name.startswith("deepseek") else "zhipu"


def extra_body(model_name: str, no_thinking: bool = False) -> dict:
    """GLM-5.3 系列只能开思考（传 disabled 会报错），强度用最低的 low；其余智谱模型关思考。
    DeepSeek 照 7 月的代码什么都不传（官方现在默认开思考、强度 high）；no_thinking 时只多传 thinking: disabled。"""
    if provider_of(model_name) == "deepseek":
        return {"thinking": {"type": "disabled"}} if no_thinking else {}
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
from artifex.llm import model as legacy_llm  # noqa: E402  当时建模型的代码，自检拿它核对 DeepSeek 的请求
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


# 补定义臂（T54，10-31 加）：7 月提示词讲 soft_skill 的那一行后面多一句定义，别的一个字不改。主研究照旧用原提示词。
DEFINITION_ANCHOR = "engineering_practice 用于工程工具、协议、方法和其他专业技术；soft_skill 用于沟通、协作等软技能。\n"
DEFINITION_V1 = "岗位原文写明的品格和通用能力要求（如「有责任心」「吃苦耐劳」「抗压能力强」）也算技能，按原文抽出来；原文没写的不要补。\n"
# 等级补定义臂（T57，11-03 加）：7 月提示词讲枚举值的那一行后面多一段等级的判定规则，原文照搬 prompts/operationalized_addendum.md
# 的等级那一段，别的一个字不改；不加 T54 的品格定义，也不加技能粒度规则。
LEVEL_ANCHOR = "level、skill category 和 requirement_type 必须使用输出 Schema 允许的枚举值。\n"
LEVEL_DEFINITION_V1 = (
    "岗位等级 level 按以下顺序判定，前一条能判定就不再看后一条：\n"
    "1. 岗位名称或正文写明实习、实习生：intern。\n"
    "2. 正文写明经验年限下限：应届、经验不限或 1–2 年为 junior；3–4 年为 intermediate；5–7 年为 senior；8 年及以上为 expert。"
    "年限取下限，例如「3-5 年」按 3 年，「1 年以上」按 1 年。\n"
    "3. 没写年限，但岗位名称中有明确的资历词：初级为 junior；中级为 intermediate；高级、资深为 senior；专家、首席为 expert。"
    "经理、主管、专员、工程师本身不算资历词。\n"
    "4. 以上都没有时，按职责判断：以执行、协助为主为 junior；独立负责完整模块或项目为 intermediate；带领团队或制定策略、标准为 senior。"
    "不得因为证据不足而默认 intermediate。\n"
    "年限与岗位名称冲突时，以年限为准。\n")


def instructions_for(definition: bool = False, level: bool = False) -> str:
    text = JOB_POSTING_EXTRACTION_INSTRUCTIONS
    for on, anchor, extra in ((definition, DEFINITION_ANCHOR, DEFINITION_V1), (level, LEVEL_ANCHOR, LEVEL_DEFINITION_V1)):
        if on:
            if JOB_POSTING_EXTRACTION_INSTRUCTIONS.count(anchor) != 1:
                raise SystemExit("7 月提示词里找不到插定义的那一行")
            text = text.replace(anchor, anchor + extra)
    return text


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


RECORD = contextvars.ContextVar("record_id", default="_unknown")   # 当前这一路在抽哪条；并发时各路互不干扰


class RawLog:
    """httpx 的 response 钩子：把请求体和接口的原始回复追加到 <目录>/<当前 record_id>.jsonl。请求头不记，所以没有密钥。
    顺带数接口报的模型名、带思考内容的回复有几条（同名重跑要看）。"""

    def __init__(self, directory: str):
        self.directory, self.served, self.with_reasoning = directory, collections.Counter(), 0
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
        body = row["response"]
        if isinstance(body, dict) and body.get("choices"):
            self.served[body.get("model")] += 1
            self.with_reasoning += bool((body["choices"][0].get("message") or {}).get("reasoning_content"))
        with io.open(os.path.join(self.directory, f"{RECORD.get()}.jsonl"), "a", encoding="utf-8") as f:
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


def deepseek_model(model_name: str, api_key: str, http_client=None, raw_log: RawLog | None = None, no_thinking: bool = False):
    """照搬 7 月的 artifex.llm.model.create_llm_model：官方地址 → DeepSeekProvider，模型不加任何设置（自检逐字核对请求）。
    只换了客户端：超时放宽、不自动重试（由 run_docs 等待重试）、直连、记原始回复。"""
    from openai import AsyncOpenAI, DefaultAsyncHttpxClient
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.deepseek import DeepSeekProvider

    hooks = {"response": [raw_log]} if raw_log else {}
    client = AsyncOpenAI(base_url=DEEPSEEK_BASE_URL, api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=0,
                         http_client=http_client or DefaultAsyncHttpxClient(trust_env=False, event_hooks=hooks))
    extra = extra_body(model_name, no_thinking)
    return OpenAIChatModel(model_name, provider=DeepSeekProvider(openai_client=client),
                           settings={"extra_body": extra} if extra else None)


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


def make_extractor(model, model_name: str, instructions: str | None = None):
    settings = types.SimpleNamespace(llm_model=model_name, llm_max_retries=VALIDATION_RETRIES, llm_temperature=TEMPERATURE)
    if instructions is None or instructions == JOB_POSTING_EXTRACTION_INSTRUCTIONS:
        return JobPostingExtractor(model, settings)       # 当时的构造方式：只读这三项设置
    from artifex.extraction import job_posting           # 补定义臂：只在构造时换掉系统提示，构造完还原
    original = job_posting.JOB_POSTING_EXTRACTION_INSTRUCTIONS
    job_posting.JOB_POSTING_EXTRACTION_INSTRUCTIONS = instructions
    try:
        return JobPostingExtractor(model, settings)
    finally:
        job_posting.JOB_POSTING_EXTRACTION_INSTRUCTIONS = original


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


def wait_schedule(patient: bool = False):
    """限流、超时、5xx 时每次等多久。免费模型常年排队（1305），patient 时一直等下去，不放弃：整张表试完再从头来。
    10-31 改：之前试完一遍后一直每 5 分钟一次。几个窗口抢同一个排队的模型时，隔 5 分钟才试一次的那条几乎抢不到
    （10-30 21 点后 USAJOBS 第 1 份手上的两条各试了二三十次，一个窗口停了三个多小时）。只影响等多久，不影响抽取内容。"""
    yield from TRANSIENT_WAITS
    while patient:
        yield from TRANSIENT_WAITS


def quota_stop(error) -> str | None:
    """智谱的 429 里有两种等也没用：1113 账号额度用完（欠费），1304 当天调用次数到上限。直接停下，换号或改天续跑。"""
    text = describe(error) + " "
    if " 1113 " in text:
        return f"这个账号的额度用完了（{describe(error)}）：换下一个号的 key，用同样的命令续跑，已成功的会跳过"
    if " 1304 " in text:
        return f"这个账号今天的调用次数到上限了（{describe(error)}）：明天或换一个号的 key 续跑，已成功的会跳过"
    return None


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


class StopRun(Exception):
    """整批停下（密钥无效、参数不对、余额不足、等够了还不行、预算到了）：不再取新的，别的几路写完手上那条再停。"""


async def run_pool(todo: list, one, out_path: str, stats: dict, concurrency: int = 1, check=None) -> None:
    """同时跑 concurrency 路：one(doc) 返回要写的一行，按完成顺序追加到 out_path（concurrency=1 时与逐条顺序跑完全相同）。
    one 抛 StopRun，或写完一行后 check() 返回停下的理由，就不再取新的；跑完手上的以后抛 SystemExit。"""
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
                print(f"  {n[0]}/{len(todo)}  成功 {stats['succeeded']}  失败 {stats['failed']}  等待重试 {stats['transient_retries']} 次"
                      + (f"  估计花费 ≤ {stats['cost_yuan']:.2f} 元" if "cost_yuan" in stats else ""), flush=True)
            reason = check() if check else None
            if reason:
                stop.append(reason)
    await asyncio.gather(*(worker() for _ in range(max(1, min(concurrency, len(todo))))))
    if stop:
        raise SystemExit(stop[0])


def cost_yuan(o) -> float:
    """按 DeepSeek 高峰价估这一条花了多少（思考的 token 算在输出里）；空闲时段实际是一半。"""
    p = DEEPSEEK_PEAK_YUAN
    return (o.prompt_cache_hit_tokens * p["hit"] + o.prompt_cache_miss_tokens * p["miss"] + o.output_tokens * p["out"]) / 1e6


async def run_docs(extractor, docs, catalogs, out_path, sleep=asyncio.sleep, raw_log: RawLog | None = None,
                   concurrency: int = 1, provider: str = "zhipu", budget_yuan: float | None = None,
                   patient: bool = False) -> dict:
    done = set()
    if os.path.exists(out_path):
        for line in io.open(out_path, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r.get("status") == "succeeded":
                    done.add(r["record_id"])
    todo = [d for d in docs if d["record_id"] not in done]
    stats = {"skipped_already_done": len(done), "succeeded": 0, "failed": 0, "transient_retries": 0}
    if budget_yuan is not None:
        stats["cost_yuan"] = 0.0
    name = PROVIDER_NAME[provider]

    async def one(doc):
        waits = wait_schedule(patient)
        while True:
            try:
                o = await extractor.extract(doc["cleaning_result"], fields=catalogs[doc["record_id"]])
            except JobExtractionError as error:
                status = http_status(error)
                if status in (401, 403):
                    raise StopRun(f"{name}拒绝了请求（HTTP {status}）：密钥无效或没有这个模型的权限") from None
                if status == 402:
                    raise StopRun("DeepSeek 说余额不足（HTTP 402）：充值后用同样的命令续跑，已成功的会跳过") from None
                quota = quota_stop(error)
                if quota:
                    raise StopRun(quota) from None
                # 1301 是智谱的内容审核，只关这一条；DeepSeek 已有成功的之后再遇到 400，多半是这一条的内容问题，也只记这一条
                if status == 422 or (status == 400 and " 1301 " not in describe(error) + " "
                                     and not (provider == "deepseek" and stats["succeeded"])):
                    raise StopRun(f"{name}说请求参数不对（{describe(error)}），后面的也会一样：先停下") from None
                if transient(error):
                    wait = next(waits, None)
                    if wait is None:                  # 网络或额度的问题，后面的也会一样：停下，不记失败
                        raise StopRun(f"{doc['record_id']} 等了 {len(TRANSIENT_WAITS)} 次仍不行（{describe(error)}），先停下。"
                                      "恢复后用同样的命令续跑，已成功的会跳过。") from None
                    stats["transient_retries"] += 1
                    print(f"  {doc['record_id']}：{describe(error)}，{wait} 秒后重试", flush=True)
                    await sleep(wait)
                    continue
                print(f"  {doc['record_id']} 抽取失败：{str(error)[:200]}"
                      + (f"（原始回复见 {os.path.join(raw_log.directory, doc['record_id'] + '.jsonl')}）" if raw_log else ""), flush=True)
                return {"record_id": doc["record_id"], "status": "failed", "error": str(error)[:500]}
            row = {"record_id": doc["record_id"], "status": "succeeded", "annotation": o.result.model_dump(mode="json"),
                   "input_tokens": o.input_tokens, "output_tokens": o.output_tokens, "latency_ms": o.latency_ms}
            if provider == "deepseek":                # 和语料里 7 月的同名字段对得上
                row.update(prompt_cache_hit_tokens=o.prompt_cache_hit_tokens, prompt_cache_miss_tokens=o.prompt_cache_miss_tokens,
                           reasoning_tokens=o.usage_details.get("reasoning_tokens", 0),
                           served_model=o.raw_response.get("model_name"),
                           part_kinds=[p.get("part_kind") for p in o.raw_response.get("parts", [])])
            if budget_yuan is not None:
                stats["cost_yuan"] += cost_yuan(o)
            return row

    def over_budget():
        if budget_yuan is not None and stats["cost_yuan"] > budget_yuan:
            return (f"按高峰价估算已花约 {stats['cost_yuan']:.2f} 元，到了预算 {budget_yuan:g} 元，先停下。"
                    "要继续就加大 --budget-yuan，用同样的命令续跑。")
    await run_pool(todo, one, out_path, stats, concurrency, check=over_budget)
    return stats


def label_in_cmdline(cmdline: str, label: str) -> bool:
    """这条命令是不是在跑这个 label 的运行脚本（run_with_key 这类外壳的参数里也有 label，但它自己不写结果，不算）。"""
    import re
    return "run_with_key" not in cmdline and re.search(rf"--label\s+{re.escape(label)}(\s|$)", cmdline) is not None


def others_running(label: str) -> list:
    """本进程以外，正在跑同一个 label 的 python 进程。venv 的 python.exe 会再起一个同命令行的子进程，所以父进程也排除。"""
    cmd = ("Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
           "Select-Object ProcessId, CommandLine | ConvertTo-Json -Compress")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout
    try:
        procs = json.loads(out or "[]")
    except ValueError:
        return []
    procs = [procs] if isinstance(procs, dict) else procs
    mine = {os.getpid(), os.getppid()}
    return [p["ProcessId"] for p in procs
            if p.get("CommandLine") and p["ProcessId"] not in mine and label_in_cmdline(p["CommandLine"], label)]


def hold_label(runs: str, label: str, sleep=None, poll: int = 60, others=others_running):
    """同一个 label 同一时间只让一个进程跑：锁住 <label>.lock 的第一个字节（进程退出时系统自动放开），
    再按进程看一遍（加锁功能之前就开着的窗口不认锁）。别的窗口正在跑同一个 label，就每分钟看一次，
    等它停了再接着跑（比如等前一个号的额度用完，再用这个号续）。返回打开着的锁文件，调用方要一直拿着它。"""
    import msvcrt
    import time
    f = io.open(os.path.join(runs, f"{label}.lock"), "a+b")
    told = False
    while True:
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            if not others(label):
                return f
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        if not told:
            print(f"另一个窗口正在跑 {label}：这个窗口每分钟看一次，等它停了再接着跑。不想等就关掉这个窗口。", flush=True)
            told = True
        (sleep or time.sleep)(poll)


# ─── 分份（10-31 加，规则同 t43_english 的分份）：一个 label 分成 n 份，各用一个 key、一个窗口同时跑，跑完合并回 <label>.jsonl ───

def shard_files(runs_dir: str, label: str) -> list:
    import re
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


def shard_conflict(cmdline: str, label: str, spec: str) -> bool:
    """另一个进程和这一份冲突：同一个 label 不分份跑，跑的是同一份，或者分的份数不同（份数不同时两边有重叠的岗位）。"""
    import re
    if not label_in_cmdline(cmdline, label):
        return False
    m = re.search(r"--shard\s+(\d+/\d+)", cmdline)
    return m is None or m.group(1) == spec or m.group(1).split("/")[1] != spec.split("/")[1]


def shard_others(label: str, spec: str) -> list:
    cmd = ("Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
           "Select-Object ProcessId, CommandLine | ConvertTo-Json -Compress")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout
    try:
        procs = json.loads(out or "[]")
    except ValueError:
        return []
    procs = [procs] if isinstance(procs, dict) else procs
    mine = {os.getpid(), os.getppid()}
    return [p["ProcessId"] for p in procs if p.get("CommandLine") and p["ProcessId"] not in mine
            and shard_conflict(p["CommandLine"], label, spec)]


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


def config_diff(old: dict, new: dict) -> list:
    """续跑时核对配置：并发数、脚本版本、开始时间不影响抽取内容，不算变了（每次启动另记在 sessions.jsonl）。"""
    def strip(d):
        return {**d, "request": {k: v for k, v in (d.get("request") or {}).items() if k != "concurrency"}}
    old, new = strip(old), strip(new)
    return [k for k in new if k not in ("started_at", "runner_version") and old.get(k) != new[k]]


def fingerprint(label, model_name, subset, docs, catalogs, docs_path: str = DOCS, concurrency: int = 1,
                no_thinking: bool = False, definition: bool = False, level_definition: bool = False) -> dict:
    import openai
    import pydantic_ai
    cats = sorted({json.dumps([[f.code, f.display_name, f.description] for f in c], ensure_ascii=False)
                   for c in catalogs.values()})
    deepseek = provider_of(model_name) == "deepseek"
    request = {"temperature": TEMPERATURE, "extra_body": extra_body(model_name, no_thinking), "tool_choice": "auto",
               "output": "tool final_result",
               "tool_schema": "as in 2026-07 (DeepSeekProvider default)" if deepseek else "$defs inlined",
               "validation_retries": VALIDATION_RETRIES, "timeout_seconds": TIMEOUT_SECONDS, "concurrency": concurrency}
    if deepseek:
        request["client"] = f"artifex.llm.model.create_llm_model ({LEGACY_COMMIT[:7]}), timeout widened"
    fp = {
        "label": label, "runner_version": RUNNER_VERSION, "model_name": model_name,
        "endpoint_hostname": "api.deepseek.com" if deepseek else "open.bigmodel.cn", "legacy_commit": LEGACY_COMMIT,
        "extractor_version": EXTRACTOR_VERSION, "prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION,
        "prompt_sha256": sha(instructions_for(definition, level_definition)),
        "field_catalog_sha256": sha("\n".join(cats)), "field_catalogs_distinct": len(cats),
        "request": request,
        "versions": {"pydantic_ai": pydantic_ai.__version__, "openai": openai.__version__,
                     "python": platform.python_version()},
        "subset": subset, "docs": len(docs), "docs_sha256": hashlib.sha256(open(docs_path, "rb").read()).hexdigest(),
        "started_at": now(),
    }
    variants = [v for on, v in ((definition, "definition-v1 (T54)"), (level_definition, "level-definition-v1 (T57)")) if on]
    if variants:                         # 只有补定义臂才多这一项，原来各次运行的指纹不变、照样能续跑
        fp["prompt_variant"] = " + ".join(variants)
    return fp


async def run(a, key: str) -> int:
    runs = a.runs_dir
    all_docs = load_docs(a.subset, a.docs)
    catalogs = field_catalogs(corpus_records(d["record_id"] for d in all_docs))
    provider = provider_of(a.model)
    fp = fingerprint(a.label, a.model, a.subset, all_docs, catalogs, a.docs,    # 指纹按全部文档算，--limit 试跑后可以接着跑
                     a.concurrency, a.no_thinking, a.definition, a.level_definition)
    docs = all_docs[: a.limit] if a.limit else all_docs
    os.makedirs(runs, exist_ok=True)
    part = a.label
    if a.shard:
        k, n = (int(x) for x in a.shard.split("/"))
        if not 1 <= k <= n:
            raise SystemExit("--shard 写成 k/n，1 ≤ k ≤ n")
        part = f"{a.label}.s{k}of{n}"
        lock = hold_label(runs, part, others=lambda _l: shard_others(a.label, a.shard))   # noqa: F841
        docs = shard_docs(docs, runs, a.label, k, n)
    else:
        if shard_files(runs, a.label):
            raise SystemExit(f"{a.label} 还有没合并的分份结果：先跑 --merge-shards --label {a.label}，免得重复抽取")
        lock = hold_label(runs, a.label)   # noqa: F841  拿到锁才往下走；进程结束自动放开
    meta_path = os.path.join(runs, f"{a.label}.meta.json")
    if os.path.exists(meta_path):
        diff = config_diff(json.load(io.open(meta_path, encoding="utf-8")), fp)
        if diff:
            raise SystemExit(f"{a.label} 已有结果，但配置变了：{diff}。换一个 --label，不要混在一起。")
    else:
        json.dump(fp, io.open(meta_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    budget = a.budget_yuan if provider == "deepseek" else None
    os.makedirs(os.path.join(runs, "_sessions"), exist_ok=True)   # 放子目录：T17 会读 runs 下所有的 *.jsonl
    with io.open(os.path.join(runs, "_sessions", f"{a.label}.sessions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"started_at": now(), "runner_version": RUNNER_VERSION, "concurrency": a.concurrency,
                            "budget_yuan": budget, "patient": a.patient, "shard": a.shard, "definition": a.definition,
                            "level_definition": a.level_definition},
                           ensure_ascii=False) + "\n")
    print(f"{a.model} · 抽取器 {EXTRACTOR_VERSION}（提交 {LEGACY_COMMIT[:7]}）" + (" · 补定义臂的提示词" if a.definition else "") +
          (" · 等级补定义臂的提示词" if a.level_definition else "") +
          f" · {len(docs)} 条 → {part}.jsonl · 并发 {a.concurrency}" +
          (f" · 预算 {budget:g} 元（按高峰价估）" if budget is not None else ""), flush=True)
    raw_log = RawLog(os.path.join(runs, "_raw", a.label))
    model = (deepseek_model(a.model, key, raw_log=raw_log, no_thinking=a.no_thinking) if provider == "deepseek"
             else zhipu_model(a.model, key, raw_log=raw_log))
    try:
        stats = await run_docs(make_extractor(model, a.model, instructions_for(a.definition, a.level_definition)), docs, catalogs,
                               os.path.join(runs, f"{part}.jsonl"),
                               raw_log=raw_log, concurrency=a.concurrency, provider=provider, budget_yuan=budget,
                               patient=a.patient)
        print("完成：", stats)
    finally:
        if raw_log.served:
            print(f"接口报的模型名：{dict(raw_log.served)}；带思考内容的回复 {raw_log.with_reasoning} 条", flush=True)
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

        # 1b. 补定义臂（T54）：系统提示只多一行定义，插在讲 soft_skill 的那一行后面；之后建的抽取器仍是原提示词
        dfn = instructions_for(True)
        assert dfn.count(DEFINITION_V1) == 1 and dfn.replace(DEFINITION_V1, "", 1) == JOB_POSTING_EXTRACTION_INSTRUCTIONS
        assert dfn.index(DEFINITION_V1) == dfn.index(DEFINITION_ANCHOR) + len(DEFINITION_ANCHOR)
        seen.clear()
        stats_d = await run_docs(make_extractor(FunctionModel(replay), "fake", dfn), docs[:2], catalogs,
                                 os.path.join(tmp, "definition.jsonl"), sleep=no_sleep)
        assert stats_d["succeeded"] == 2 and seen[0][0].instructions == dfn, "补定义臂的系统提示不对"
        seen.clear()
        await run_docs(make_extractor(FunctionModel(replay), "fake"), docs[:1], catalogs,
                       os.path.join(tmp, "after_definition.jsonl"), sleep=no_sleep)
        assert seen[0][0].instructions == JOB_POSTING_EXTRACTION_INSTRUCTIONS, "补定义臂之后原提示词应当还原"
        fp0 = fingerprint("x", "glm-4.7-flash", "all", docs, catalogs)
        fp1 = fingerprint("x", "glm-4.7-flash", "all", docs, catalogs, definition=True)
        assert "prompt_variant" not in fp0 and fp0["prompt_sha256"] == sha(JOB_POSTING_EXTRACTION_INSTRUCTIONS)
        assert fp1["prompt_sha256"] == sha(dfn) and config_diff(fp0, fp1) == ["prompt_sha256", "prompt_variant"], \
            config_diff(fp0, fp1)
        # 1b′. 等级补定义臂（T57）：定义原文与 prompts/operationalized_addendum.md 的等级那一段逐字相同，只插在讲枚举值的那一行后面
        add = io.open(os.path.join(W, "prompts", "operationalized_addendum.md"), encoding="utf-8").read()
        tail = "年限与岗位名称冲突时，以年限为准。"
        assert add[add.index("岗位等级 level"): add.index(tail) + len(tail)] + "\n" == LEVEL_DEFINITION_V1, "等级定义与补充定义文件对不上"
        lvl = instructions_for(level=True)
        assert lvl.count(LEVEL_DEFINITION_V1) == 1 and lvl.replace(LEVEL_DEFINITION_V1, "", 1) == JOB_POSTING_EXTRACTION_INSTRUCTIONS
        assert lvl.index(LEVEL_DEFINITION_V1) == lvl.index(LEVEL_ANCHOR) + len(LEVEL_ANCHOR) and DEFINITION_V1 not in lvl
        seen.clear()
        stats_l = await run_docs(make_extractor(FunctionModel(replay), "fake", lvl), docs[:2], catalogs,
                                 os.path.join(tmp, "level_definition.jsonl"), sleep=no_sleep)
        assert stats_l["succeeded"] == 2 and seen[0][0].instructions == lvl, "等级补定义臂的系统提示不对"
        fp2 = fingerprint("x", "glm-4.7-flash", "all", docs, catalogs, level_definition=True)
        assert fp2["prompt_sha256"] == sha(lvl) and fp2["prompt_variant"] == "level-definition-v1 (T57)"
        assert config_diff(fp0, fp2) == ["prompt_sha256", "prompt_variant"] and config_diff(fp1, fp2) == ["prompt_sha256", "prompt_variant"]

        # 1c. 分份：已成功的不管在哪个文件都跳过，失败的再试；份数不同会重叠，要等；合并后份文件移进 _merged/
        sd = tempfile.mkdtemp(prefix="t8_shard_", dir=tmp)
        six = [{"record_id": f"d{i}"} for i in range(6)]
        with io.open(os.path.join(sd, "L.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"record_id": "d0", "status": "succeeded"}) + "\n")
        with io.open(os.path.join(sd, "L.s1of2.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"record_id": "d2", "status": "succeeded"}) + "\n" +
                    json.dumps({"record_id": "d4", "status": "failed"}) + "\n")
        assert [d["record_id"] for d in shard_docs(six, sd, "L", 1, 2)] == ["d4"]
        assert [d["record_id"] for d in shard_docs(six, sd, "L", 2, 2)] == ["d1", "d3", "d5"]
        assert [d["record_id"] for d in shard_docs(six, sd, "L", 1, 4)] == ["d4"]
        assert shard_conflict("py t8_run_legacy.py --label L --shard 1/4", "L", "1/4")
        assert not shard_conflict("py t8_run_legacy.py --label L --shard 2/4", "L", "1/4")
        assert shard_conflict("py t8_run_legacy.py --label L --shard 1/2", "L", "3/4"), "份数不同会重叠，要等"
        assert shard_conflict("py t8_run_legacy.py --label L --model x", "L", "1/4")
        assert not shard_conflict("py run_with_key.py t8_run_legacy.py --label L --shard 1/4", "L", "1/4")
        assert merge_shards(sd, "L") == 2 and not shard_files(sd, "L")
        assert [json.loads(l)["record_id"] for l in io.open(os.path.join(sd, "L.jsonl"), encoding="utf-8")] == \
            ["d0", "d2", "d4"]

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
        flaky = {"n": 0}

        def busy_then_ok(messages, info):                      # 耐心模式：一直排队也不放弃，等到恢复为止
            flaky["n"] += 1
            if flaky["n"] <= 12:
                raise ModelHTTPError(status_code=429, model_name="fake", body={"error": {"code": "1305"}})
            return replay(messages, info)
        waited.clear()
        stats_p = await run_docs(make_extractor(FunctionModel(busy_then_ok), "fake"), docs[:1], catalogs,
                                 os.path.join(tmp, "patient.jsonl"), sleep=no_sleep, patient=True)
        assert stats_p["succeeded"] == 1 and waited == list(TRANSIENT_WAITS) + list(TRANSIENT_WAITS[:4]), waited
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

        def out_of_quota(messages, info):
            raise ModelHTTPError(status_code=429, model_name="fake", body={"error": {"code": "1113", "message": "您的账户已欠费"}})
        waited.clear()
        try:
            await run_docs(make_extractor(FunctionModel(out_of_quota), "fake"), docs, catalogs,
                           os.path.join(tmp, "1113.jsonl"), sleep=no_sleep, concurrency=3)
            raise AssertionError("额度用完应当停下")
        except SystemExit as stop:
            assert "额度用完" in str(stop) and waited == [], (str(stop), waited)   # 不白等
        assert not os.path.exists(os.path.join(tmp, "1113.jsonl")), "额度用完不应逐条记失败"
        assert quota_stop(ModelHTTPError(status_code=429, model_name="fake", body={"error": {"code": "1304"}}))
        assert quota_stop(ModelHTTPError(status_code=429, model_name="fake", body={"error": {"code": "1305"}})) is None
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
        RECORD.set(rid)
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

        # 6. DeepSeek：发出的请求必须与 7 月的 create_llm_model 建出的模型逐字相同；--no-thinking 只多一个 thinking
        from pydantic import SecretStr
        ds = "deepseek-v4-flash"

        def ds_reply(annotation):
            return {"id": "x", "object": "chat.completion", "created": 0, "model": "deepseek-v4.1-flash-1017",
                    "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                        "role": "assistant", "content": "", "reasoning_content": "先看岗位职责……",
                        "tool_calls": [{"id": "c1", "type": "function", "function": {
                            "name": "final_result", "arguments": json.dumps(annotation, ensure_ascii=False)}}]}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150,
                              "prompt_cache_hit_tokens": 60, "prompt_cache_miss_tokens": 40,
                              "completion_tokens_details": {"reasoning_tokens": 30}}}

        def user_text(body):
            return "".join(m.get("content") or "" for m in body["messages"] if m["role"] == "user")

        def recorder(store):
            def handler(request: httpx.Request) -> httpx.Response:
                store.append((str(request.url), json.loads(request.content)))
                return httpx.Response(200, json=ds_reply(records[rid]["annotation"]))
            return handler
        ours, legacy, nothink = [], [], []
        orig = legacy_llm.AsyncOpenAI
        legacy_llm.AsyncOpenAI = lambda **kw: orig(**kw, http_client=httpx.AsyncClient(transport=httpx.MockTransport(recorder(legacy))))
        try:
            legacy_model, _ = legacy_llm.create_llm_model(types.SimpleNamespace(
                llm_api_key=SecretStr("not-a-real-key"), llm_base_url=DEEPSEEK_BASE_URL, llm_timeout_seconds=60.0,
                llm_max_retries=VALIDATION_RETRIES, llm_model=ds))
        finally:
            legacy_llm.AsyncOpenAI = orig
        for m in (legacy_model,
                  deepseek_model(ds, "not-a-real-key", http_client=httpx.AsyncClient(transport=httpx.MockTransport(recorder(ours)))),
                  deepseek_model(ds, "not-a-real-key", no_thinking=True,
                                 http_client=httpx.AsyncClient(transport=httpx.MockTransport(recorder(nothink))))):
            o = await make_extractor(m, ds).extract(docs[0]["cleaning_result"], fields=catalogs[rid])
            assert o.result.model_dump(mode="json") == records[rid]["annotation"]
        assert ours[0] == legacy[0], "DeepSeek 的请求应与 7 月的 create_llm_model 逐字相同"
        url, ds_body = ours[0]
        assert url == "https://api.deepseek.com/chat/completions" and ds_body["model"] == ds, url
        assert "thinking" not in ds_body and "reasoning_effort" not in ds_body and ds_body.get("temperature") == 0.0
        assert ds_body.get("tool_choice", "auto") == "auto" and [t["function"]["name"] for t in ds_body["tools"]] == ["final_result"]
        assert nothink[0][1]["thinking"] == {"type": "disabled"}
        assert {k: v for k, v in nothink[0][1].items() if k != "thinking"} == ds_body, "关思考那一轮只应多一个 thinking"
        assert deepseek_model(ds, "not-a-real-key").client._client._trust_env is False, "应当直连"

        # 7. 并发：3 路同时跑 5 条（回复有先有后），结果与语料相同，原始回复各进各的文件，模型名、思考内容、花费都记到
        import random
        rng = random.Random(0)

        async def ds_handler(request: httpx.Request) -> httpx.Response:
            hits = [r for r, mark in marks.items() if mark in user_text(json.loads(request.content))]
            assert len(hits) == 1, hits
            await asyncio.sleep(rng.random() / 50)
            return httpx.Response(200, json=ds_reply(records[hits[0]]["annotation"]))
        raw_log = RawLog(os.path.join(tmp, "_raw_ds"))
        conc = deepseek_model(ds, "not-a-real-key", http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(ds_handler), event_hooks={"response": [raw_log]}))
        out = os.path.join(tmp, "ds.jsonl")
        stats = await run_docs(make_extractor(conc, ds), docs, catalogs, out, raw_log=raw_log, concurrency=3,
                               provider="deepseek", budget_yuan=100.0)
        rows = {r["record_id"]: r for r in map(json.loads, io.open(out, encoding="utf-8"))}
        assert stats["succeeded"] == 5 and len(rows) == 5, stats
        assert all(rows[r]["annotation"] == records[r]["annotation"] for r in rows), "并发跑的结果与语料不一致"
        assert {rows[r]["served_model"] for r in rows} == {"deepseek-v4.1-flash-1017"} and rows[rid]["reasoning_tokens"] == 30
        assert rows[rid]["prompt_cache_hit_tokens"] == 60 and rows[rid]["part_kinds"] == ["thinking", "tool-call"], rows[rid]
        assert abs(stats["cost_yuan"] - 5 * (60 * 0.04 + 40 * 2 + 50 * 8) / 1e6) < 1e-12, stats
        for r in rows:
            logged = [json.loads(l) for l in io.open(os.path.join(tmp, "_raw_ds", f"{r}.jsonl"), encoding="utf-8")]
            assert len(logged) == 1 and marks[r] in user_text(logged[0]["request"]), f"{r} 的原始回复记错了文件"
        assert raw_log.served == {"deepseek-v4.1-flash-1017": 5} and raw_log.with_reasoning == 5

        # 8. 预算到了就停（只写完手上这一条）；余额不足立刻停；已有成功的之后遇到 400 只记这一条失败，第一条就 400 则停下
        budget_out = os.path.join(tmp, "budget.jsonl")
        try:
            await run_docs(make_extractor(conc, ds), docs, catalogs, budget_out, raw_log=raw_log, provider="deepseek",
                           budget_yuan=0.0004)
            raise AssertionError("超预算应当停下")
        except SystemExit as stop:
            assert "预算" in str(stop), stop
        assert sum(1 for _ in io.open(budget_out, encoding="utf-8")) == 1

        def broke(messages, info):
            raise ModelHTTPError(status_code=402, model_name="fake", body={"error": {"message": "Insufficient Balance"}})
        try:
            await run_docs(make_extractor(FunctionModel(broke), "fake"), docs, catalogs, os.path.join(tmp, "402.jsonl"),
                           sleep=no_sleep, provider="deepseek")
            raise AssertionError("402 应当停下")
        except SystemExit as stop:
            assert "余额不足" in str(stop), stop
        risky = {"n": 0}

        def content_risk(messages, info):
            risky["n"] += 1
            if risky["n"] == 2:
                raise ModelHTTPError(status_code=400, model_name="fake", body={"error": {"message": "Content Exists Risk"}})
            return replay(messages, info)
        stats = await run_docs(make_extractor(FunctionModel(content_risk), "fake"), docs, catalogs,
                               os.path.join(tmp, "risk.jsonl"), sleep=no_sleep, provider="deepseek")
        assert stats["succeeded"] == 4 and stats["failed"] == 1, stats
        risky["n"] = 1
        try:
            await run_docs(make_extractor(FunctionModel(content_risk), "fake"), docs, catalogs,
                           os.path.join(tmp, "risk_first.jsonl"), sleep=no_sleep, provider="deepseek")
            raise AssertionError("第一条就 400 应当停下")
        except SystemExit:
            pass

        # 9. 同一个 label 只让一个进程跑：锁被占着、或别的进程（加锁前就开着的）在跑同一个 label，都等；放开后能拿到
        none = lambda label: []   # noqa: E731
        first = hold_label(tmp, "x", others=none)
        polls = []

        class Waited(Exception):
            pass

        def one_poll(s):
            polls.append(s)
            raise Waited
        try:
            hold_label(tmp, "x", sleep=one_poll, others=none)
            raise AssertionError("已被锁住时应当等待")
        except Waited:
            pass
        first.close()
        busy = iter([[123], []])
        hold_label(tmp, "x", sleep=polls.append, others=lambda label: next(busy)).close()
        assert polls == [60, 60], polls                       # 锁一次、旧窗口一次，各等一分钟
        assert label_in_cmdline(r"python.exe scripts\t8_run_legacy.py --concurrency 32 --label glm53flash_pool --docs x", "glm53flash_pool")
        assert not label_in_cmdline(r"python.exe scripts\t8_run_legacy.py --label glm53flash_pool2", "glm53flash_pool")
        assert not label_in_cmdline(r"python.exe scripts\run_with_key.py scripts\t8_run_legacy.py --label glm53flash_pool", "glm53flash_pool")
        assert others_running("no_such_label_for_self_test") == []

        # 10. 续跑核对：只改并发数或脚本版本不算配置变了，改模型算
        fp1 = {"model_name": "m", "runner_version": "a", "started_at": "x", "request": {"temperature": 0.0, "concurrency": 1}}
        assert config_diff(fp1, {**fp1, "runner_version": "b", "request": {"temperature": 0.0, "concurrency": 8}}) == []
        assert config_diff(fp1, {**fp1, "model_name": "n"}) == ["model_name"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"自检通过（未联网）：导入的是 {EXTRACTOR_VERSION}（提交 {LEGACY_COMMIT[:7]}）；语料里 DeepSeek 的 5 条输出回放后与语料逐字相同；"
          f"限流会等待重试、一直不行就停下不记失败、续跑跳过已完成、密钥无效立即停下；直连智谱，不带后端 .env 的代理；"
          f"发给智谱的请求（{DEFAULT_MODEL}）：{json.dumps(extra_body(DEFAULT_MODEL), ensure_ascii=False)}、"
          f"temperature=0.0、tool_choice={body.get('tool_choice', '（不传，默认 auto）')}、工具 final_result（strict={strict}，"
          f"schema 的 $ref 已展开、与原 schema 等价）、"
          f"系统提示为当时的 prompt。DeepSeek：请求与 7 月的 create_llm_model 逐字相同（{url}，不传思考参数，"
          f"--no-thinking 只多 thinking: disabled）；3 路并发结果与逐条相同、原始回复各归各条；预算、余额不足、400 的处理都对。")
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
    p.add_argument("--concurrency", type=int, default=1, help="同时跑几条（默认 1）；只改同时发几条请求，不改请求内容")
    p.add_argument("--no-thinking", action="store_true", help="只用于 DeepSeek：多传 thinking: disabled（T43 改动 2 的附带一轮）")
    p.add_argument("--budget-yuan", type=float, default=40.0, help="只用于 DeepSeek：按高峰价估算的花费到了就停（默认 40 元）")
    p.add_argument("--patient", action="store_true", help="排队、限流（如免费模型的 1305）时一直等下去，不放弃")
    p.add_argument("--definition", action="store_true",
                   help="补定义臂（T54）：提示词讲 soft_skill 的那一行后面多一句品格类的定义；要用新的 --label")
    p.add_argument("--level-definition", action="store_true",
                   help="等级补定义臂（T57）：提示词讲枚举值的那一行后面多一段等级判定规则；要用新的 --label")
    p.add_argument("--shard", help="k/n：只跑第 k 份（序号除以 n 余 k − 1），写到 <label>.s<k>of<n>.jsonl；几份各开一个窗口")
    p.add_argument("--merge-shards", action="store_true", help="把 --label 的各份接回 <label>.jsonl，份文件移进 _merged/")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return asyncio.run(self_test())
    if not a.label:
        raise SystemExit("需要 --label")
    if a.merge_shards:
        merge_shards(a.runs_dir, a.label)
        return 0
    if a.concurrency < 1:
        raise SystemExit("--concurrency 至少是 1")
    if a.no_thinking and provider_of(a.model) != "deepseek":
        raise SystemExit("--no-thinking 只用于 DeepSeek")
    if provider_of(a.model) == "deepseek":
        key = os.environ.get("DEEPSEEK_API_KEY") or getpass.getpass("粘贴 DeepSeek 开放平台的 API Key（不会显示）：").strip()
    else:
        key = os.environ.get("ZHIPU_API_KEY") or getpass.getpass("粘贴智谱开放平台的 API Key（不会显示）：").strip()
    if not key:
        raise SystemExit("没有读到密钥")
    return asyncio.run(run(a, key))


if __name__ == "__main__":
    raise SystemExit(main())
