# -*- coding: utf-8 -*-
"""T8 · 在同一批 JD 上跑一次抽取（一个模型、一种 prompt），结果只写到 paper/ 下

每次运行 = 一个模型 × 一种 prompt × 一批 JD，结果写 data/t8/runs/<label>.jsonl（可断点续跑）。
建议的四次运行（见 data/t8/README.md）：

  A1    模型 A，默认 prompt，300 条
  B1    模型 B，默认 prompt，300 条                    → A1 vs B1 = 跨模型
  A2    模型 A，默认 prompt，100 条子集，再跑一次       → A1 vs A2 = 同模型重跑
  A1op / B1op（可选）  补定义 prompt，100 条子集        → 干预：补定义能否降低跨模型分歧

调用的是仓库里的生产抽取器 `JobPostingExtractor`（prompt、schema、技能名规范化都与生产一致），
只通过参数传入 prompt 变体，**不改后端任何文件**。领域目录直接读 `configs/occupation_fields.yaml`，不需要数据库。

用法：
  python t8_run_extraction.py --self-test                          离线自检（假模型），不调用任何 API
  python t8_run_extraction.py --dry-run --label A1 --profile <名>  只打印配置指纹，不调用 API
  python t8_run_extraction.py --label A1 --profile <名>            真跑（会花 API 费用）

`--profile` 是本机 LLM 配置（后端 .env 指向的那份 git-ignored JSON）里的配置名；本脚本不读取、不打印任何密钥。
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
REPO = paths.REPO
BACKEND = os.path.join(REPO, "backend")
W = paths.PAPER
sys.path.insert(0, os.path.join(BACKEND, "src"))
sys.path.insert(0, BACKEND)                         # 自检时导入 tests.fakes.llm

import yaml  # noqa: E402
from artifex.extraction import JobPostingExtractor  # noqa: E402
from artifex.extraction.job_posting import JobExtractionError  # noqa: E402
from artifex.llm.prompts import (  # noqa: E402
    JOB_POSTING_EXTRACTION_INSTRUCTIONS,
    JOB_POSTING_EXTRACTION_PROMPT_VERSION,
)
from artifex.ontology import FieldCatalogEntry  # noqa: E402

DOCS = os.path.join(W, "data", "t8", "T8_docs.jsonl")
RUNS = os.path.join(W, "data", "t8", "runs")
ADDENDUM = os.path.join(W, "prompts", "operationalized_addendum.md")
OP_SUFFIX = "+op1"


def load_fields() -> tuple[FieldCatalogEntry, ...]:
    y = yaml.safe_load(io.open(os.path.join(REPO, "configs", "occupation_fields.yaml"), encoding="utf-8"))
    return tuple(FieldCatalogEntry(f["code"], f["display_name"], f.get("description")) for f in y["fields"])


def load_docs(subset: str) -> list[dict]:
    docs = [json.loads(l) for l in io.open(DOCS, encoding="utf-8") if l.strip()]
    return [d for d in docs if d["within_subset"]] if subset == "within" else docs


def prompt_for(variant: str) -> tuple[str, str]:
    if variant == "default":
        return JOB_POSTING_EXTRACTION_INSTRUCTIONS, JOB_POSTING_EXTRACTION_PROMPT_VERSION
    addendum = io.open(ADDENDUM, encoding="utf-8").read().strip()
    return JOB_POSTING_EXTRACTION_INSTRUCTIONS + "\n\n" + addendum, JOB_POSTING_EXTRACTION_PROMPT_VERSION + OP_SUFFIX


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fingerprint(label, extractor, instructions, variant, subset, docs) -> dict:
    ms = {k: v for k, v in getattr(extractor, "_model_settings", {}).items()
          if isinstance(v, (int, float, str, bool)) or v is None}
    return {
        "label": label, "model_name": extractor.model_name, "provider": extractor.runtime_provider,
        "endpoint_hostname": extractor.endpoint_hostname, "output_strategy": extractor.output_strategy,
        "route_config_version": extractor.route_config_version, "prompt_variant": variant,
        "prompt_version": extractor.prompt_version, "prompt_sha256": sha(instructions),
        "schema_version": extractor.schema_version, "extractor_version": extractor.extractor_version,
        "runtime_version": extractor.runtime_version, "model_settings": ms, "subset": subset,
        "docs": len(docs), "docs_sha256": hashlib.sha256(open(DOCS, "rb").read()).hexdigest(),
        "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


async def run_docs(extractor, docs, fields, out_path, concurrency) -> dict:
    done = set()
    if os.path.exists(out_path):
        for line in io.open(out_path, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r.get("status") == "succeeded":
                    done.add(r["record_id"])
    todo = [d for d in docs if d["record_id"] not in done]
    sem = asyncio.Semaphore(concurrency)
    lock = asyncio.Lock()
    stats = {"skipped_already_done": len(done), "succeeded": 0, "failed": 0}

    async def one(doc):
        async with sem:
            try:
                o = await extractor.extract(doc["cleaning_result"], fields=fields)
                row = {"record_id": doc["record_id"], "status": "succeeded",
                       "annotation": o.result.model_dump(mode="json"),
                       "input_tokens": o.input_tokens, "output_tokens": o.output_tokens, "latency_ms": o.latency_ms}
            except JobExtractionError as error:
                row = {"record_id": doc["record_id"], "status": "failed", "error": str(error)[:500]}
        async with lock:
            with io.open(out_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            stats[row["status"]] += 1
            n = stats["succeeded"] + stats["failed"]
            if n % 10 == 0 or n == len(todo):
                print(f"  {n}/{len(todo)}  成功 {stats['succeeded']}  失败 {stats['failed']}", flush=True)

    await asyncio.gather(*(one(d) for d in todo))
    return stats


async def close_runtime(runtime) -> None:
    for name in ("aclose", "close"):
        fn = getattr(runtime, name, None)
        if fn is not None:
            res = fn()
            if asyncio.iscoroutine(res):
                await res
            return


# ———————————————————————————— 离线自检 ————————————————————————————

def _fake_result(doc: dict, field_code: str) -> dict:
    segs = [s["segment_id"] for s in doc["cleaning_result"]["segments"]]
    title, body = segs[0], (segs[1:] or segs[:1])
    return {
        "schema_version": "1.3.0",
        "normalized_title": doc["title"][:40] or "岗位", "normalized_title_confidence": 0.9,
        "normalized_title_evidence_segment_ids": [title],
        "field": field_code, "field_confidence": 0.8, "field_evidence_segment_ids": [body[0]],
        "level": "junior", "level_confidence": 0.7, "level_evidence_segment_ids": [title],
        "definition": {"text": "岗位定义。", "confidence": 0.8, "evidence_segment_ids": [body[0]]},
        "responsibilities": [{"text": "完成岗位职责。", "confidence": 0.8, "evidence_segment_ids": [body[0]]}],
        "skills": [{"name": "沟通能力", "category": "interpersonal", "requirement_type": "required",
                    "weight": 0.6, "confidence": 0.8, "evidence_segment_ids": [body[-1]]},
                   {"name": "Excel", "category": "digital_tools", "requirement_type": "preferred",
                    "weight": 0.5, "confidence": 0.8, "evidence_segment_ids": [body[-1]]}],
        "application_scenarios": [], "overall_confidence": 0.8, "warnings": [],
    }


async def self_test() -> int:
    from artifex.core.settings import LLMProfileSettings
    from tests.fakes.llm import FakeStructuredLLMRuntime

    fields = load_fields()
    docs = load_docs("all")[:3]
    profile = LLMProfileSettings(base_url="https://llm.example.com/v1", api_key="not-a-real-key",
                                 model="selftest-model", timeout_seconds=60.0, max_retries=0,
                                 temperature=0.0, thinking_enabled=None, reasoning_effort=None)
    out_dir = tempfile.mkdtemp(prefix="t8_selftest_")
    for variant in ("default", "operationalized"):
        runtime = FakeStructuredLLMRuntime(responses=[_fake_result(d, fields[0].code) for d in docs],
                                           model_name="selftest-model")
        instructions, version = prompt_for(variant)
        ex = JobPostingExtractor(runtime, profile, prompt_instructions=instructions, prompt_version=version)
        fp = fingerprint(f"selftest-{variant}", ex, instructions, variant, "all", docs)
        out = os.path.join(out_dir, f"selftest-{variant}.jsonl")
        stats = await run_docs(ex, docs, fields, out, 2)
        rows = [json.loads(l) for l in io.open(out, encoding="utf-8")]
        assert stats["succeeded"] == 3 and all(r["status"] == "succeeded" for r in rows), stats
        sent = runtime.calls[0]["instructions"]
        assert (OP_SUFFIX in fp["prompt_version"]) == (variant == "operationalized")
        assert ("【补充定义】" in sent) == (variant == "operationalized"), "prompt 变体没有传进抽取器"
        assert rows[0]["annotation"]["schema_version"] == "1.3.0"
        # 断点续跑：再跑一次应全部跳过
        runtime2 = FakeStructuredLLMRuntime(responses=[], model_name="selftest-model")
        ex2 = JobPostingExtractor(runtime2, profile, prompt_instructions=instructions, prompt_version=version)
        stats2 = await run_docs(ex2, docs, fields, out, 2)
        assert stats2["skipped_already_done"] == 3 and stats2["succeeded"] == 0, stats2
        print(f"  [{variant}] prompt_version={fp['prompt_version']}  3/3 成功；续跑正确跳过 3 条")
    shutil.rmtree(out_dir, ignore_errors=True)
    print("自检通过：生产抽取器、prompt 变体、结果落盘、断点续跑均正常（临时输出已清理）。")
    return 0


# ———————————————————————————— 主程序 ————————————————————————————

async def main_async(args) -> int:
    if args.self_test:
        return await self_test()
    from artifex.core.settings import Settings
    from artifex.llm import create_llm_runtime

    if not args.label or not args.profile:
        raise SystemExit("真跑或预演都需要 --label 和 --profile")
    settings = Settings(_env_file=args.env_file, llm_job_extraction_profile=args.profile)
    runtime = create_llm_runtime(settings, scenario="job_extraction")
    try:
        instructions, version = prompt_for(args.prompt_variant)
        ex = JobPostingExtractor(runtime, settings, prompt_instructions=instructions, prompt_version=version)
        docs = load_docs(args.subset)
        if args.limit:
            docs = docs[: args.limit]
        fields = load_fields()
        fp = fingerprint(args.label, ex, instructions, args.prompt_variant, args.subset, docs)
        print(json.dumps(fp, ensure_ascii=False, indent=1))
        if args.dry_run:
            print("预演结束：未调用任何 API。确认 model_name / temperature / prompt_version 无误后去掉 --dry-run 真跑。")
            return 0
        os.makedirs(RUNS, exist_ok=True)
        meta_path = os.path.join(RUNS, f"{args.label}.meta.json")
        if os.path.exists(meta_path):
            old = json.load(io.open(meta_path, encoding="utf-8"))
            keys = ("model_name", "prompt_version", "prompt_sha256", "schema_version", "extractor_version",
                    "docs_sha256", "subset", "model_settings")
            diff = [k for k in keys if old.get(k) != fp.get(k)]
            if diff:
                raise SystemExit(f"{args.label} 已有结果，但配置变了：{diff}。换一个 --label，不要混在一起。")
        json.dump(fp, io.open(meta_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        stats = await run_docs(ex, docs, fields, os.path.join(RUNS, f"{args.label}.jsonl"), args.concurrency)
        print("完成：", stats)
        return 0
    finally:
        await close_runtime(runtime)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    p.add_argument("--label", help="这次运行的名字，例如 A1、B1、A2、A1op")
    p.add_argument("--profile", help="本机 LLM 配置里的配置名（决定用哪个模型）")
    p.add_argument("--prompt-variant", choices=("default", "operationalized"), default="default")
    p.add_argument("--subset", choices=("all", "within"), default="all", help="all=300 条；within=100 条子集")
    p.add_argument("--limit", type=int, help="只跑前 N 条（先用 3 条确认配置）")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--env-file", default=paths.external("backend_env", os.path.join(BACKEND, ".env")))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--self-test", action="store_true")
    return asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
