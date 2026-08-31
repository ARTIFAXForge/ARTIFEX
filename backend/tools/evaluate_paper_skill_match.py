"""脚本作用：使用双向 ESCO 召回评估技能字段是否应合并。

工作流程：分别为技能对两端检索 ESCO 候选，按 URI 去重，可选调用 DeepSeek 判定 EXACT、RELATED 或 DIFFERENT，只有 EXACT 生成合并建议。

终端命令（在 ``backend/`` 目录执行）：

    .venv\\Scripts\\python.exe tools/evaluate_paper_skill_match.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit

from artifex.core.settings import LLMProfileSettings, Settings
from artifex.llm.model import (
    build_llm_model_settings,
    detect_llm_backend,
    llm_request_max_output_tokens,
    model_request_capabilities,
)


ROOT = Path(__file__).parents[1]
DEFAULT_DATASET = ROOT / "evaluation" / "skill_embedding_pairs.json"
DEFAULT_MODEL = Path(r"D:\888\embeddingModel\e5-large-v2")
TRANSLATION_FALLBACKS = {
    "数控机床操作": "CNC machine operation",
}
DEFAULT_LLM_BATCH_SIZE = 16
LLM_BATCH_SIZE_ENV = "ARTIFEX_SKILL_RESOLUTION_LLM_BATCH_SIZE"


@dataclass(frozen=True)
class Case:
    case_id: str
    left: str
    right: str
    expected: bool


@dataclass(frozen=True)
class EscoSkill:
    uri: str
    label: str
    description: str
    alt_labels: str


class Progress:
    def __init__(self, total: int) -> None:
        self.total = max(total, 1)
        self.started = time.perf_counter()

    def update(self, done: int, label: str) -> None:
        elapsed = time.perf_counter() - self.started
        rate = done / elapsed if elapsed else 0.0
        eta = (self.total - done) / rate if rate else 0.0
        width = 28
        filled = int(width * done / self.total)
        bar = "#" * filled + "." * (width - filled)
        print(f"\r[{bar}] {done:>3}/{self.total} {label:<22} ETA {eta:6.1f}s", end="", flush=True)
        if done >= self.total:
            print()


def stage_progress(done: int, total: int, label: str) -> None:
    total = max(total, 1)
    width = 28
    filled = min(width, int(width * done / total))
    print(f"\r[{('#' * filled + '.' * (width - filled))}] {done:>5}/{total:<5} {label:<28}", end="", flush=True)
    if done >= total:
        print()


def load_cases(path: Path) -> list[Case]:
    if not path.is_file():
        raise FileNotFoundError(f"dataset not found: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("positive"), list) or not isinstance(payload.get("negative"), list):
        raise ValueError("dataset must contain positive and negative arrays")
    cases = [Case(f"pos-{i:02d}", str(a), str(b), True) for i, (a, b) in enumerate(payload["positive"], 1)]
    cases += [Case(f"neg-{i:02d}", str(a), str(b), False) for i, (a, b) in enumerate(payload["negative"], 1)]
    if len(cases) != 50 or sum(c.expected for c in cases) != 25:
        raise ValueError("dataset must contain exactly 25 positive and 25 negative pairs")
    if any(not c.left.strip() or not c.right.strip() for c in cases):
        raise ValueError("dataset contains an empty skill name")
    return cases


def load_jsonl_pairs(path: Path) -> list[Case]:
    if not path.is_file():
        raise FileNotFoundError(f"JSONL test set not found: {path}")
    cases: list[Case] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON on line {line_no}: {exc}") from exc
        if not isinstance(row, dict) or not str(row.get("term_a", "")).strip() or not str(row.get("term_b", "")).strip():
            raise ValueError(f"line {line_no} must contain non-empty term_a and term_b")
        cases.append(Case(str(row.get("pair_id", f"line-{line_no}")), str(row["term_a"]), str(row["term_b"]), False))
    if not cases:
        raise ValueError("JSONL test set contains no pairs")
    return cases


def load_jsonl_gold(path: Path) -> dict[str, dict[str, Any]]:
    """按 pair_id 加载二值合并标签和可选标注字段。"""
    if not path.is_file():
        raise FileNotFoundError(f"gold JSONL not found: {path}")
    gold: dict[str, dict[str, Any]] = {}
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid gold JSON on line {line_no}: {exc}") from exc
        if not isinstance(row, dict) or not str(row.get("pair_id", "")).strip():
            raise ValueError(f"gold line {line_no} must contain pair_id")
        pair_id = str(row["pair_id"])
        if pair_id in gold:
            raise ValueError(f"duplicate pair_id in gold: {pair_id}")
        label = row.get("label")
        if label not in (0, 1, False, True):
            raise ValueError(f"gold pair {pair_id} must contain binary label 0/1")
        gold[pair_id] = dict(row)
    if not gold:
        raise ValueError("gold JSONL contains no labeled pairs")
    return gold


def attach_gold(cases: list[Case], gold_path: Path) -> tuple[list[Case], dict[str, Any]]:
    gold = load_jsonl_gold(gold_path)
    case_ids = {case.case_id for case in cases}
    gold_ids = set(gold)
    missing = sorted(case_ids - gold_ids)
    extra = sorted(gold_ids - case_ids)
    if missing or extra:
        details = []
        if missing:
            details.append(f"missing labels: {missing[:5]}")
        if extra:
            details.append(f"extra labels: {extra[:5]}")
        raise ValueError("input/gold pair_id mismatch; " + "; ".join(details))
    labeled = [
        Case(case.case_id, case.left, case.right, bool(gold[case.case_id]["label"]))
        for case in cases
    ]
    return labeled, {"path": str(gold_path), "count": len(gold), "positive": sum(bool(row["label"]) for row in gold.values()), "negative": sum(not bool(row["label"]) for row in gold.values())}


def load_esco(path: Path) -> list[EscoSkill]:
    import csv
    if not path.is_file():
        raise FileNotFoundError(f"ESCO CSV not found: {path}")
    skills: list[EscoSkill] = []
    expected_rows = 13960
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            uri = str(row.get("conceptUri", "")).strip()
            label = str(row.get("preferredLabel", "")).strip()
            if not uri or not label:
                continue
            skills.append(EscoSkill(uri, label, str(row.get("description", "")).strip(), str(row.get("altLabels", "")).strip()))
            if len(skills) % 500 == 0:
                stage_progress(min(len(skills), expected_rows), expected_rows, "读取 ESCO skills_en.csv")
    stage_progress(expected_rows, expected_rows, f"ESCO 读取完成：{len(skills)} 条")
    if len(skills) < 1000:
        raise ValueError(f"ESCO CSV contains only {len(skills)} usable skills; expected the full skills_en.csv")
    return skills


def esco_passage(skill: EscoSkill) -> str:
    parts = [skill.label]
    if skill.alt_labels:
        parts.append(f"Alternative labels: {skill.alt_labels}")
    if skill.description:
        parts.append(skill.description)
    return ". ".join(parts)


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[^\w+#.]", "", value, flags=re.UNICODE)


def char_similarity(left: str, right: str) -> float:
    a, b = normalize(left), normalize(right)
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    def grams(value: str) -> set[str]:
        return {
            value[index : index + 2]
            for index in range(max(0, len(value) - 1))
        } or {value}

    ga, gb = grams(a), grams(b)
    return len(ga & gb) / len(ga | gb)


def metrics(rows: list[dict[str, Any]]) -> dict[str, float | int]:
    tp = sum(r["expected"] and r["predicted"] for r in rows)
    fp = sum(not r["expected"] and r["predicted"] for r in rows)
    fn = sum(r["expected"] and not r["predicted"] for r in rows)
    tn = sum(not r["expected"] and not r["predicted"] for r in rows)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    positives = tp + fn
    negatives = tn + fp
    return {"count": len(rows), "positive": positives, "negative": negatives,
            "tp": tp, "fp": fp, "fn": fn, "tn": tn, "accuracy": (tp + tn) / len(rows),
            "precision": precision, "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
            "false_merge_rate": fp / negatives if negatives else 0.0,
            "missed_merge_rate": fn / positives if positives else 0.0}


def metrics_by_field(rows: list[dict[str, Any]], field: str) -> dict[str, dict[str, float | int]]:
    values = sorted({str(row[field]) for row in rows if row.get(field) not in (None, "")})
    return {value: metrics([row for row in rows if str(row.get(field)) == value]) for value in values}


def import_encoder(
    model_path: Path, batch_size: int = 8, *, device: str = "cpu"
) -> Callable[[list[str]], Any]:
    if not model_path.is_dir():
        raise FileNotFoundError(f"model path is not a directory: {model_path}")
    if not (model_path / "config.json").is_file():
        raise FileNotFoundError(
            f"E5 model weights not found under {model_path}. Expected config.json and "
            "model.safetensors/pytorch_model.bin. The current embeddingModel folder "
            "appears to contain Python dependencies only; download Rose/e5-large-v2 "
            "into a separate local model directory."
        )
    sys.path.insert(0, str(model_path))
    try:
        import torch
        import torch.nn.functional as F
        from transformers import AutoModel, AutoTokenizer
    except Exception as exc:
        raise RuntimeError(
            f"cannot import transformers/Torch for {model_path}. "
            "On Windows ensure the Torch environment Python ABI matches the interpreter "
            f"and Torch DLL dependencies are loadable: {exc}"
        ) from exc
    try:
        tokenizer = AutoTokenizer.from_pretrained(str(model_path), local_files_only=True)
        model = AutoModel.from_pretrained(str(model_path), local_files_only=True)
        model.eval()
        if device == "gpu":
            torch_device = "cuda"
        elif device == "mps":
            torch_device = "mps"
        else:
            torch_device = "cpu"
        if torch_device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError(
                "--device gpu was requested, but CUDA is unavailable in the current Python/Torch environment"
            )
        if torch_device == "mps" and (
            not hasattr(torch.backends, "mps")
            or not torch.backends.mps.is_available()
        ):
            raise RuntimeError(
                "--device mps was requested, but MPS is unavailable in the current Python/Torch environment"
            )
        model.to(torch_device)
    except Exception as exc:
        raise RuntimeError(
            f"failed to load local E5 model {model_path}. Check that tokenizer files and "
            f"model weights are complete: {exc}"
        ) from exc

    def encode(texts: list[str], *, progress: Progress | None = None, label: str = "E5 编码") -> Any:
        chunks = []
        with torch.no_grad():
            for start in range(0, len(texts), batch_size):
                inputs = tokenizer(
                    texts[start : start + batch_size], padding=True, truncation=True,
                    max_length=512, return_tensors="pt",
                )
                inputs = {key: value.to(torch_device) for key, value in inputs.items()}
                outputs = model(**inputs)
                mask = inputs["attention_mask"].unsqueeze(-1).expand(outputs.last_hidden_state.size()).float()
                pooled = (outputs.last_hidden_state * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
                chunks.append(F.normalize(pooled, p=2, dim=1).cpu().numpy())
                if progress:
                    progress.update(min(start + batch_size, len(texts)), label)
        import numpy as np
        return np.concatenate(chunks, axis=0)

    return encode


def fallback_encoder(texts: list[str], *, progress: Progress | None = None, label: str = "E5 编码") -> list[list[float]]:
    """确定性的冒烟测试编码器，仅在设置 ``--smoke-fallback`` 时使用。"""
    vocab = sorted({ch for text in texts for ch in normalize(text)})
    index = {ch: i for i, ch in enumerate(vocab)}
    output = []
    for text in texts:
        row = [0.0] * len(vocab)
        for ch in normalize(text):
            row[index[ch]] += 1.0
        norm = math.sqrt(sum(x * x for x in row)) or 1.0
        output.append([x / norm for x in row])
    if progress:
        progress.update(len(texts), label)
    return output


def cosine(left: Iterable[float], right: Iterable[float]) -> float:
    return float(sum(a * b for a, b in zip(left, right, strict=True)))


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def env_value(values: dict[str, str], key: str, default: str = "") -> str:
    return str(__import__("os").environ.get(key) or values.get(key) or default)


def llm_batch_size_from_env(path: Path = ROOT / ".env") -> int:
    raw = env_value(
        read_env(path),
        LLM_BATCH_SIZE_ENV,
        str(DEFAULT_LLM_BATCH_SIZE),
    )
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{LLM_BATCH_SIZE_ENV} must be an integer") from exc
    if not 1 <= value <= 32:
        raise ValueError(f"{LLM_BATCH_SIZE_ENV} must be between 1 and 32")
    return value


def _build_llm_batch_prompt(rows: list[dict[str, Any]]) -> str:
    pair_blocks: list[str] = []
    for row in rows:
        candidate_text = "\n".join(
            f"- {item['name']} (retrieved_for: {item['retrieved_for']})"
            for item in row["candidates"]
        ) or "- NO_CANDIDATE"
        pair_blocks.append(
            f"Case ID: {row['case_id']}\n"
            f"Skill A: {row['left']}\n"
            f"Skill B: {row['right']}\n"
            "ESCO candidates independently retrieved for A or B (deduplicated):\n"
            f"{candidate_text}"
        )
    return (
        "You decide whether each pair of skill fields can be merged.\n"
        "Classify every case independently.\n\n"
        + "\n\n---\n\n".join(pair_blocks)
        + "\n\nClassify each relationship using exactly one label:\n"
        "EXACT = same skill and safe to merge; RELATED = similar or same family but not safe to merge; "
        "DIFFERENT = different skills. Only EXACT may be suggested for merging.\n"
        'Return JSON only with this exact shape: '
        '{"items":[{"case_id":"...","relation":"EXACT|RELATED|DIFFERENT",'
        '"reason":"short reason"}]}\n'
        "Return exactly one item for every Case ID and no other items."
    )


def _parse_llm_batch_response(
    content: str, rows: list[dict[str, Any]]
) -> dict[str, tuple[str, str]]:
    payload = json.loads(content)
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("LLM response must contain an items array")
    expected_ids = {str(row["case_id"]) for row in rows}
    parsed: dict[str, tuple[str, str]] = {}
    for item in payload["items"]:
        if not isinstance(item, dict):
            raise ValueError("LLM batch item must be an object")
        case_id = str(item.get("case_id", "")).strip()
        relation = str(item.get("relation", "")).strip().upper()
        if case_id not in expected_ids:
            raise ValueError(f"LLM response contains an unknown case_id: {case_id}")
        if case_id in parsed:
            raise ValueError(f"LLM response contains duplicate case_id: {case_id}")
        if relation not in {"EXACT", "RELATED", "DIFFERENT"}:
            raise ValueError("relation must be EXACT, RELATED, or DIFFERENT")
        parsed[case_id] = (relation, str(item.get("reason", "")).strip())
    if set(parsed) != expected_ids:
        missing = sorted(expected_ids - set(parsed))
        raise ValueError(f"LLM response is missing case_id values: {missing}")
    return parsed


def _apply_llm_result(row: dict[str, Any], relation: str, reason: str) -> None:
    row["llm_relation"] = relation
    row["merge_suggested"] = relation == "EXACT"
    row["predicted"] = relation == "EXACT"
    row["llm_reason"] = reason
    row["llm_status"] = "ok"


def _llm_request_options(
    profile: LLMProfileSettings | None,
    *,
    fallback_max_tokens: int,
) -> dict[str, Any]:
    """Build direct-SDK options with the same config precedence as the runtime."""
    if profile is None:
        return {
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "max_tokens": fallback_max_tokens,
        }

    settings = build_llm_model_settings(profile)
    settings["max_tokens"] = llm_request_max_output_tokens(
        profile,
        fallback_max_tokens,
    )
    options: dict[str, Any] = {}
    for key in (
        "frequency_penalty",
        "logit_bias",
        "logprobs",
        "max_completion_tokens",
        "max_tokens",
        "n",
        "parallel_tool_calls",
        "presence_penalty",
        "reasoning_effort",
        "response_format",
        "seed",
        "service_tier",
        "stop",
        "temperature",
        "top_logprobs",
        "top_p",
        "user",
    ):
        if key in settings:
            options[key] = settings.pop(key)
    extra_body = settings.pop("extra_body", {})
    if not isinstance(extra_body, dict):
        raise TypeError("LLM profile extra_body must be an object")
    thinking = settings.pop("thinking", None)
    if thinking is not None:
        extra_body["thinking"] = thinking
    if settings:
        extra_body.update(settings)
    if extra_body:
        options["extra_body"] = extra_body
    options.setdefault("response_format", {"type": "json_object"})

    capabilities = model_request_capabilities(
        detect_llm_backend(profile.base_url),
        profile.model,
        endpoint_hostname=urlsplit(profile.base_url).hostname,
    )
    if (
        capabilities.max_tokens_parameter == "max_completion_tokens"
        and "max_tokens" in options
        and "max_completion_tokens" not in options
    ):
        options["max_completion_tokens"] = options.pop("max_tokens")
    return options


async def classify_skill_pairs(
    rows: list[dict[str, Any]],
    *,
    base_url: str,
    api_key: str,
    model_name: str,
    concurrency: int,
    retries: int,
    batch_size: int | None = None,
    profile: LLMProfileSettings | None = None,
) -> dict[str, int]:
    if not api_key:
        raise RuntimeError("offline_skill_evaluation profile has no API key")
    if batch_size is None:
        batch_size = llm_batch_size_from_env()
    if not 1 <= batch_size <= 32:
        raise ValueError("batch_size must be between 1 and 32")
    case_ids = [str(row.get("case_id", "")).strip() for row in rows]
    if any(not case_id for case_id in case_ids) or len(set(case_ids)) != len(case_ids):
        raise ValueError("LLM batch classification requires unique non-empty case_id values")
    try:
        from openai import AsyncOpenAI
    except Exception as exc:
        raise RuntimeError(f"openai package is required for --llm-rerank: {exc}") from exc
    if profile is not None:
        base_url = profile.base_url
        api_key = profile.api_key.get_secret_value()
        model_name = profile.model
    effective_retries = profile.max_retries if profile is not None else retries
    request_timeout = profile.timeout_seconds if profile is not None else 90.0
    client = AsyncOpenAI(
        api_key=api_key,
        base_url=base_url.rstrip("/"),
        max_retries=0,
        timeout=request_timeout,
        default_headers=profile.headers or None if profile is not None else None,
    )
    semaphore = asyncio.Semaphore(max(1, concurrency))
    batches = [rows[start : start + batch_size] for start in range(0, len(rows), batch_size)]
    stats = {
        "eligible": len(rows),
        "success": 0,
        "failed": 0,
        "requests": 0,
        "batch_count": len(batches),
        "batch_size": batch_size,
    }
    completed = 0
    completed_lock = asyncio.Lock()

    async def classify_batch(batch: list[dict[str, Any]]) -> None:
        nonlocal completed
        prompt = _build_llm_batch_prompt(batch)
        last_error = ""
        async with semaphore:
            for attempt in range(effective_retries + 1):
                stats["requests"] += 1
                try:
                    request_options = _llm_request_options(
                        profile,
                        fallback_max_tokens=max(512, min(4096, 128 * len(batch))),
                    )
                    completion = await client.chat.completions.create(
                        model=model_name,
                        messages=[
                            {"role": "system", "content": "Return only valid JSON. Never add Markdown."},
                            {"role": "user", "content": prompt},
                        ],
                        **request_options,
                    )
                    content = completion.choices[0].message.content or "{}"
                    parsed = _parse_llm_batch_response(content, batch)
                    for row in batch:
                        relation, reason = parsed[str(row["case_id"])]
                        _apply_llm_result(row, relation, reason)
                    stats["success"] += len(batch)
                    async with completed_lock:
                        completed += len(batch)
                        stage_progress(completed, len(rows), "DeepSeek 技能对重排")
                    return
                except Exception as exc:
                    last_error = f"attempt {attempt + 1}: {type(exc).__name__}: {exc}"[:1000]

        if len(batch) > 1:
            midpoint = len(batch) // 2
            await asyncio.gather(
                classify_batch(batch[:midpoint]),
                classify_batch(batch[midpoint:]),
            )
            return

        row = batch[0]
        row["llm_relation"] = "UNKNOWN"
        row["merge_suggested"] = False
        row["predicted"] = False
        row["llm_status"] = "failed"
        row["llm_error"] = last_error
        stats["failed"] += 1
        async with completed_lock:
            completed += 1
            stage_progress(completed, len(rows), "DeepSeek 技能对重排")

    try:
        await asyncio.gather(*(classify_batch(batch) for batch in batches))
    finally:
        await client.close()
    return stats


# 为调用旧版评估工具的调用方保留向后兼容的别名。
llm_rerank_rows = classify_skill_pairs


async def translate_terms(
    terms: list[str],
    *,
    base_url: str,
    api_key: str,
    model_name: str,
    retries: int = 2,
    profile: LLMProfileSettings | None = None,
) -> dict[str, str]:
    if not api_key:
        raise RuntimeError("offline_skill_evaluation profile has no API key")
    from openai import AsyncOpenAI
    if profile is not None:
        base_url = profile.base_url
        api_key = profile.api_key.get_secret_value()
        model_name = profile.model
    effective_retries = profile.max_retries if profile is not None else retries
    request_timeout = profile.timeout_seconds if profile is not None else 90.0
    client = AsyncOpenAI(
        api_key=api_key,
        base_url=base_url.rstrip("/"),
        max_retries=0,
        timeout=request_timeout,
        default_headers=profile.headers or None if profile is not None else None,
    )
    result: dict[str, str] = {}
    try:
        unique_terms = list(dict.fromkeys(terms))
        for term_index, term in enumerate(unique_terms, 1):
            last_error: Exception | None = None
            for attempt in range(effective_retries + 1):
                try:
                    request_options = _llm_request_options(
                        profile,
                        fallback_max_tokens=128,
                    )
                    completion = await client.chat.completions.create(
                        model=model_name,
                        messages=[
                            {
                                "role": "system",
                                "content": (
                                    "Translate the Chinese skill term into one concise English retrieval phrase. "
                                    "Return JSON only, exactly in the form {\"english\": \"...\"}."
                                ),
                            },
                            {
                                "role": "user",
                                "content": (
                                    f"Translate this Chinese skill term to English. Return only JSON.\n"
                                    f"Chinese term: {term}"
                                ),
                            },
                        ],
                        **request_options,
                    )
                    content = completion.choices[0].message.content or "{}"
                    if not content.strip() or content.strip() == "{}":
                        print(
                            f"\nWarning: empty translation response for {term!r}; "
                            f"attempt {attempt + 1}/{effective_retries + 1}",
                            file=sys.stderr,
                        )
                    payload = json.loads(content)
                    translated = str(payload.get("english", "")).strip()
                    if not translated:
                        raise ValueError("response JSON has an empty 'english' field")
                    result[term] = translated
                    stage_progress(term_index, len(unique_terms), "DeepSeek 中文转英文")
                    break
                except Exception as exc:
                    last_error = exc
                    if attempt == effective_retries:
                        # 当某次翻译请求格式错误或被拒绝时，仍保证评估可用。
                        # E5 仍然可以搜索原始术语。
                        result[term] = TRANSLATION_FALLBACKS.get(term, term)
                        print(
                            f"\nWarning: translation failed for {term!r} after {effective_retries + 1} attempts; "
                            f"using fallback {result[term]!r} ({type(exc).__name__}: {exc})",
                            file=sys.stderr,
                        )
                        stage_progress(term_index, len(unique_terms), "DeepSeek 中文转英文")
                    else:
                        await asyncio.sleep(min(2**attempt, 8))
            if term not in result:
                raise RuntimeError(f"translation failed for {term!r}: {last_error}")
    finally:
        await client.close()
    return result


def run(cases: list[Case], encode: Callable[[list[str]], Any], top_k: int, progress: Progress) -> dict[str, Any]:
    names = list(dict.fromkeys([c.left for c in cases] + [c.right for c in cases]))
    # E5 使用任务前缀进行训练。技能提及是查询，分类标签和合成示例是
    # 用于检索评分的文本段落。
    query_vectors = encode([f"query: {name}" for name in names], progress=Progress(len(names)), label="query 编码")
    passage_vectors = encode([f"passage: {name}" for name in names], progress=Progress(len(names)), label="passage 编码")
    by_query = {name: query_vectors[i] for i, name in enumerate(names)}
    by_passage = {name: passage_vectors[i] for i, name in enumerate(names)}
    rows = []
    for i, case in enumerate(cases, 1):
        left_vec, right_vec = by_query[case.left], by_passage[case.right]
        label_score = cosine(left_vec, right_vec)
        candidates = sorted(
            ((name, cosine(left_vec, by_passage[name])) for name in names if name != case.left),
            key=lambda item: item[1], reverse=True,
        )[: min(top_k, len(names) - 1)]
        # 重排序器将论文的相似度信号与保守的词法信号结合，
        # 减少带范围变体的误合并。
        rerank_score = 0.8 * label_score + 0.2 * char_similarity(case.left, case.right)
        predicted = rerank_score >= 0.78
        rows.append({"case_id": case.case_id, "left": case.left, "right": case.right,
                     "expected": case.expected, "predicted": predicted,
                     "label_similarity": label_score, "rerank_score": rerank_score,
                     "candidates": [{"name": n, "score": s} for n, s in candidates]})
        progress.update(i, case.case_id)
    return {"metrics": metrics(rows), "rows": rows, "top_k": top_k}


def run_esco(
    cases: list[Case],
    skills: list[EscoSkill],
    encode: Callable[[list[str]], Any],
    top_k: int,
    progress: Progress,
    *,
    translations: dict[str, str] | None = None,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    import hashlib
    import numpy as np
    corpus_texts = [esco_passage(skill) for skill in skills]
    cache_key = hashlib.sha256("\n".join(f"{s.uri}|{t}" for s, t in zip(skills, corpus_texts, strict=True)).encode()).hexdigest()
    vectors = None
    if cache_path and cache_path.is_file():
        print(f"读取 ESCO E5 缓存：{cache_path}", flush=True)
        cached = np.load(cache_path, allow_pickle=False)
        if str(cached["key"]) == cache_key:
            vectors = cached["vectors"]
            stage_progress(len(skills), len(skills), "ESCO 缓存读取完成")
    if vectors is None:
        print("开始编码 ESCO passage 向量（首次运行较慢）", flush=True)
        vectors = encode(
            [f"passage: {text}" for text in corpus_texts],
            progress=Progress(len(skills)),
            label="ESCO passage 编码",
        )
        if cache_path:
            print("正在写入 ESCO E5 缓存...", flush=True)
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(cache_path, key=cache_key, vectors=vectors)
            print(f"ESCO E5 缓存写入完成：{cache_path}", flush=True)
    vectors = np.asarray(vectors, dtype=np.float32)
    print("开始编码 A/B 输入 query 向量", flush=True)
    all_queries = [
        (translations or {}).get(term, term)
        for case in cases
        for term in (case.left, case.right)
    ]
    all_query_vectors = encode(
        [f"query: {query}" for query in all_queries],
        progress=Progress(len(all_queries)),
        label="A/B query 编码",
    )
    # E5 vectors are L2-normalized, so matrix multiplication is cosine
    # similarity. This avoids millions of Python-level cosine calls.
    query_matrix = np.asarray(all_query_vectors, dtype=np.float32)
    score_matrix = query_matrix @ vectors.T
    skill_count = len(skills)

    def top_indices(scores: Any) -> Any:
        count = min(top_k, skill_count)
        if count == skill_count:
            return np.argsort(scores)[::-1]
        selected = np.argpartition(scores, -count)[-count:]
        return selected[np.argsort(scores[selected])[::-1]]

    rows: list[dict[str, Any]] = []
    for i, case in enumerate(cases, 1):
        query_index = (i - 1) * 2
        queries = {
            "A": all_queries[query_index],
            "B": all_queries[query_index + 1],
        }
        query_scores = score_matrix[query_index : query_index + 2]
        merged: dict[str, dict[str, Any]] = {}
        for side, scores in zip(("A", "B"), query_scores, strict=True):
            for skill_index in top_indices(scores):
                skill = skills[int(skill_index)]
                score = float(scores[int(skill_index)])
                item = merged.setdefault(skill.uri, {
                    "name": skill.label, "uri": skill.uri,
                    "description": skill.description, "score": float(score),
                    "retrieved_for": [side],
                })
                if score > item["score"]:
                    item["score"] = float(score)
                if side not in item["retrieved_for"]:
                    item["retrieved_for"].append(side)
        candidates = sorted(merged.values(), key=lambda item: item["score"], reverse=True)
        rows.append({
            "case_id": case.case_id, "left": case.left, "right": case.right,
            "query_english": queries, "expected": case.expected,
            "candidate_count_a": sum(1 for item in candidates if "A" in item["retrieved_for"]),
            "candidate_count_b": sum(1 for item in candidates if "B" in item["retrieved_for"]),
            "candidates": candidates,
        })
        progress.update(i, case.case_id)
    return {"rows": rows, "top_k": top_k, "esco_skill_count": len(skills), "embedding_cache": str(cache_path) if cache_path else None}


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate bidirectional ESCO skill-field merge decisions")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET, help="25+25 JSON evaluation dataset")
    parser.add_argument("--jsonl", type=Path, help="JSONL pairs with pair_id, term_a, term_b")
    parser.add_argument("--gold", type=Path, help="gold JSONL with pair_id and label (1=merge, 0=do not merge)")
    parser.add_argument("--esco-csv", type=Path, help="full ESCO skills_en.csv for taxonomy retrieval")
    parser.add_argument("--esco-cache", type=Path, default=ROOT / "evaluation" / "esco_e5_passages.npz")
    parser.add_argument("--model-path", type=Path, default=DEFAULT_MODEL, help="local Rose/e5-large-v2 directory containing config.json and weights")
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument(
        "--device", choices=("cpu", "mps", "gpu"), default="cpu",
        help="E5 inference device; mps uses Apple Silicon acceleration; gpu requires CUDA-enabled PyTorch",
    )
    parser.add_argument("--top-k", type=int, default=40)
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation" / "paper_skill_match_results.json")
    parser.add_argument("--report", type=Path, default=ROOT / "evaluation" / "paper_skill_match_report.md")
    parser.add_argument("--smoke-fallback", action="store_true", help="use deterministic character encoder for pipeline tests only")
    parser.add_argument("--llm-rerank", action="store_true", help="classify skill-pair relation with DeepSeek: EXACT/RELATED/DIFFERENT")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env", help="DeepSeek/OpenAI-compatible settings file")
    parser.add_argument("--llm-concurrency", type=int, default=2)
    parser.add_argument(
        "--llm-batch-size",
        type=int,
        default=None,
        help=f"LLM pair batch size; defaults to {LLM_BATCH_SIZE_ENV}=16",
    )
    parser.add_argument("--llm-retries", type=int, default=2)
    args = parser.parse_args()
    try:
        if args.llm_batch_size is None:
            args.llm_batch_size = llm_batch_size_from_env(args.env_file)
    except ValueError as exc:
        parser.error(str(exc))
    if args.top_k < 1:
        parser.error("--top-k must be positive")
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    if args.llm_concurrency < 1 or not 1 <= args.llm_batch_size <= 32 or args.llm_retries < 0:
        parser.error("--llm-concurrency/llm-batch-size must be positive and --llm-retries must be non-negative")
    if args.jsonl and args.dataset != DEFAULT_DATASET:
        parser.error("use either --dataset or --jsonl, not both")
    is_jsonl = args.jsonl is not None
    cases = load_jsonl_pairs(args.jsonl) if is_jsonl else load_cases(args.dataset)
    gold_info: dict[str, Any] | None = None
    if args.gold and not is_jsonl:
        parser.error("--gold can only be used together with --jsonl")
    if is_jsonl:
        gold_path = args.gold
        if gold_path is None and args.jsonl.stem.endswith("_input"):
            candidate = args.jsonl.with_name(args.jsonl.name.replace("_input.jsonl", "_gold.jsonl"))
            if candidate.is_file():
                gold_path = candidate
        if gold_path:
            cases, gold_info = attach_gold(cases, gold_path)
    if args.smoke_fallback:
        encode = fallback_encoder
        model_info = {"mode": "smoke_fallback", "path": None}
    else:
        encode = import_encoder(args.model_path, args.batch_size, device=args.device)
        model_info = {"mode": f"e5-large-v2_{args.device}", "path": str(args.model_path), "batch_size": args.batch_size, "prefix": "query:/passage:"}
    llm_profile = Settings(_env_file=args.env_file).llm_profile(
        "offline_skill_evaluation"
    )
    llm_base_url = llm_profile.base_url
    llm_api_key = llm_profile.api_key.get_secret_value()
    llm_model = llm_profile.model
    translations: dict[str, str] = {}
    if args.esco_csv:
        skills = load_esco(args.esco_csv)
        if args.llm_rerank:
            translations = asyncio.run(translate_terms(
                [term for case in cases for term in (case.left, case.right)],
                base_url=llm_base_url,
                api_key=llm_api_key,
                model_name=llm_model,
                retries=args.llm_retries,
                profile=llm_profile,
            ))
        result_body = run_esco(cases, skills, encode, args.top_k, Progress(len(cases)), translations=translations, cache_path=args.esco_cache)
    else:
        result_body = run(cases, encode, args.top_k, Progress(len(cases)))
    result = {"mode": "skill_field_merge", "model": model_info,
              "dataset": str(args.jsonl if is_jsonl else args.dataset), "sample_count": len(cases),
              "positive": None if is_jsonl else 25, "negative": None if is_jsonl else 25,
              "gold": gold_info,
              "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
              "esco": {"csv": str(args.esco_csv), "translated_query_count": len(translations)} if args.esco_csv else None,
              **result_body}
    if is_jsonl and not gold_info:
        result.pop("metrics", None)
    if args.llm_rerank:
        llm_stats = asyncio.run(classify_skill_pairs(
            result["rows"],
            base_url=llm_base_url,
            api_key=llm_api_key,
            model_name=llm_model,
            concurrency=args.llm_concurrency,
            retries=args.llm_retries,
            batch_size=args.llm_batch_size,
            profile=llm_profile,
        ))
        result["llm_classifier"] = {
            "provider": llm_profile.provider_id, "model": llm_model,
            "labels": ["EXACT", "RELATED", "DIFFERENT"],
            "merge_label": "EXACT", "stats": llm_stats,
        }
        # Metrics are meaningful only when the input has gold labels. Do not
        # run the binary metrics helper on unlabeled ESCO retrieval rows.
        if gold_info:
            result["metrics"] = metrics(result["rows"])
            gold_rows = load_jsonl_gold(Path(gold_info["path"]))
            for row in result["rows"]:
                annotation = gold_rows[row["case_id"]]
                for field in ("difficulty", "relation_type", "domain", "group_id", "canonical_term", "rationale"):
                    if field in annotation:
                        row[f"gold_{field}"] = annotation[field]
            result["metrics_by_difficulty"] = metrics_by_field(result["rows"], "gold_difficulty")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join([
        "# Skill-field merge evaluation", "",
        "Input: JSONL term pairs with gold labels." if gold_info else ("Input: JSONL term pairs (no ground-truth labels)." if is_jsonl else "Fixed set: 25 positive + 25 negative."), "",
        f"- Model: `{model_info['mode']}`", f"- Candidate top-k: `{args.top_k}`", "",
        *([] if "metrics" not in result else ["| Metric | Value |", "|---|---:|", *[f"| {key} | {value:.4f} |" if isinstance(value, float) else f"| {key} | {value} |" for key, value in result["metrics"].items()], ""]),
        *([] if "metrics_by_difficulty" not in result else ["## Metrics by difficulty", "", "| Difficulty | Count | Accuracy | Precision | Recall | F1 |", "|---|---:|---:|---:|---:|---:|", *[f"| {difficulty} | {values['count']} | {values['accuracy']:.4f} | {values['precision']:.4f} | {values['recall']:.4f} | {values['f1']:.4f} |" for difficulty, values in result["metrics_by_difficulty"].items()], ""]),
        f"Results: `{args.output}`", "",
    ]) + "\n", encoding="utf-8")
    print(f"wrote {args.output}")
    print(f"wrote {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
