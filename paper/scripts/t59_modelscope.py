# -*- coding: utf-8 -*-
"""T59–T61 · 魔搭上的三组：A 通用标注任务（GoEmotions），B 英文补定义臂，C Qwen3.5-9B 探索组

计划：artifacts/t59_goemotions_plan.md（A）、t60_english_definition_plan.md（B）、t61_qwen35_exploratory_plan.md（C）。
环境、模型下载与 sha256 核对、vLLM 的起停与设置、客户端（pydantic-ai，同 t43、T55）、出错处理、每条两次机会都沿用
t55_qwen_pair.py：导入它，函数原样用。这里只加三组各自的提示词、数据和运行清单：
  A  GoEmotions：魔搭镜像的 raw parquet 在实例里下载、核对 sha256，抽 10,000 条（合格评论按 sha256 排序取前 N 条）；
     Qwen3-8B 先试跑（前 64 条读两遍），再读两遍（r1、r2），Qwen2.5-7B 读一遍。输出 labels（28 个类别名）
  B  英文三份数据，提示 v1 在「problem solving).」后多一句定义（T54 那句的英文版）；Qwen3-8B、Qwen2.5-7B 各读一遍
  C  英文三份数据，Qwen3.5-9B，vLLM 只多一项 --max-num-seqs 16；显存不够依次试 12288 → 8192 → 8192 加 --enforce-eager；
     试跑与可行性规则同 T55（NYC 前 32 份读两遍）
每组一个工作目录 /mnt/workspace/t59_<组>，三组可以在三个号上同时跑；同一个实例一次只跑一组。中途被关机，
再运行同一条命令就接着跑（已成功的跳过）。T55 那个号上已经下好、核对过的权重（/mnt/workspace/qwen_pair/models）直接用。

用法：
  本机      python scripts/t59_modelscope.py --self-test
            python scripts/t59_modelscope.py --make-bundle <目录>      生成 t59_bundle.zip 和 run_t59.sh
            python scripts/t59_modelscope.py --import-results <zip>    把云上打包的结果放进 data/（A → data/goemotions/，B、C → data/english/runs/）
  魔搭实例   bash /mnt/workspace/run_t59.sh A        （后台跑，日志 /mnt/workspace/t59_A.log；B、C 同理）
编排这一层只用标准库；读 parquet 和抽取在单独的 client 环境里（版本同 T55，另加 pyarrow）。
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
W = paths.PAPER
SCRIPTS = paths.SCRIPTS
EN = os.path.join(W, "data", "english")
RUNNER_VERSION = "t59-modelscope/1.0.0"


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(SCRIPTS, file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t55 = _load("t55_qwen_pair", "t55_qwen_pair.py")   # 环境、模型、vLLM、客户端、两次机会：原样用

# ─── 计划里写定的设置 ───────────────────────────────────────────────
ARMS = ("A", "B", "C")
CONCURRENCY = {"A": 32, "B": 16, "C": 16}          # 只改同时发几条
CLIENT_PINS = t55.CLIENT_PINS + ["pyarrow==21.0.0"]
GE_REPO, GE_FILE = "google-research-datasets/go_emotions", "raw/train-00000-of-00001.parquet"
GE_SIZE, GE_SHA = 24828322, "5de61486d0b557920f960cbe8b7579f51cdea2d80e74cf647b583967a3642a68"
GE_URL = f"https://modelscope.cn/api/v1/datasets/{GE_REPO}/repo?Revision=master&FilePath={GE_FILE}"
GE_N, GE_SALT = 10_000, "T59|"
GE_LABELS = ("admiration", "amusement", "anger", "annoyance", "approval", "caring", "confusion", "curiosity", "desire",
             "disappointment", "disapproval", "disgust", "embarrassment", "excitement", "fear", "gratitude", "grief", "joy",
             "love", "nervousness", "optimism", "pride", "realization", "relief", "remorse", "sadness", "surprise", "neutral")
GE_PROMPT = os.path.join(W, "prompts", "goemotions_v1.md")
DEF_ANCHOR = "problem solving)."
DEF_SENTENCE = (' Character traits and general abilities that the posting states as requirements (for example "responsible", '
                '"hard-working", "able to work under pressure") also count as skills: list them as written, and do not add any '
                'that the posting does not state.')
C_EXTRA = ["--max-num-seqs", "16"]
C_LADDER = ((12288, ()), (8192, ()), (8192, ("--enforce-eager",)))
EN_DATA = ("ss", "nyc", "uj")
# 每组：(模型, [(数据, label)], 试跑 (数据, 份数, 第一遍至少成功几份) 或 None)；先跑新模型
JOBS = {
    "A": [("qwen3_8b", [("ge", "ge_qwen3_8b_r1"), ("ge", "ge_qwen3_8b_r2")], ("ge", 64, 60)),
          ("qwen25_7b", [("ge", "ge_qwen25_7b_r1")], None)],
    "B": [("qwen3_8b", [(d, f"{d}_qwen3_8b_def_r1") for d in EN_DATA], None),
          ("qwen25_7b", [(d, f"{d}_qwen25_7b_def_r1") for d in EN_DATA], None)],
    "C": [("qwen35_9b", [(d, f"{d}_qwen35_9b_r1") for d in EN_DATA] + [("nyc", "nyc_qwen35_9b_r2")], ("nyc", 32, 29))],
}
T55_MODELS = "/mnt/workspace/qwen_pair/models"      # T55 那个号上已经下好的权重
T55_RECORDS = os.path.join(EN, "runs", "_t55")       # T55 记下的两个环境的全部包版本：新环境照它原样装，软件与 T55 相同


def set_work(arm: str) -> None:
    """每组一个工作目录；t55 的函数都通过它的 WORK 找目录，这里改它的模块变量。"""
    t55.WORK = os.environ.get("T59_WORK", f"/mnt/workspace/t59_{arm}")
    t55.VENVS = os.environ.get("T59_VENVS", "/root/t59_venvs")


def wpath(*p: str) -> str:
    return t55.wpath(*p)


def results_zip(arm: str) -> str:
    return os.path.join(os.environ.get("T59_RESULTS_DIR", "/mnt/workspace"), f"t59_{arm}_results.zip")


# ─── 提示词与输出 ─────────────────────────────────────────────────────

def prompt_lf(path: str) -> str:
    return io.open(path, encoding="utf-8", newline="").read().replace("\r\n", "\n")


def def_prompt(t43) -> str:
    """B：英文提示 v1 原样，只在锚点后多一句定义；锚点必须只出现一次。"""
    text = t43.prompt_text()
    if text.count(DEF_ANCHOR) != 1:
        raise SystemExit("英文提示 v1 里找不到插定义的地方（锚点要只出现一次）")
    return text.replace(DEF_ANCHOR, DEF_ANCHOR + DEF_SENTENCE)


def emotion_type():
    from typing import Literal
    from pydantic import BaseModel, Field
    Label = Literal[GE_LABELS]                                  # noqa: N806

    class EmotionLabels(BaseModel):
        labels: list[Label] = Field(min_length=1, description="emotion labels from the list")
    return EmotionLabels


def make_agent(arm: str, model, t8, t43):
    from pydantic_ai import Agent
    if arm == "C":
        return t43.make_agent(model, t8)                        # 同 T55
    output = emotion_type() if arm == "A" else t43.output_type()
    text = prompt_lf(GE_PROMPT) if arm == "A" else def_prompt(t43)
    return Agent(model, output_type=output, instructions=text, retries=t8.VALIDATION_RETRIES,
                 model_settings={"temperature": t8.TEMPERATURE})


def instructions_of(arm: str, t43) -> str:
    return prompt_lf(GE_PROMPT) if arm == "A" else def_prompt(t43) if arm == "B" else t43.prompt_text()


# ─── GoEmotions：下载、核对、抽样 ─────────────────────────────────────

def ge_records(rows) -> list:
    """raw 的逐行标注 → 合格评论（至少 2 条有效标注；有效 = 没标「看不懂」），按 sha256(盐 + 编号) 排序取前 GE_N 条。
    只留编号、正文、subreddit、时间和各位标注员的编号与标签。"""
    by = {}
    for r in rows:
        c = by.setdefault(r["id"], {"record_id": r["id"], "text": r["text"], "subreddit": r.get("subreddit"),
                                    "created_utc": r.get("created_utc"), "ratings": []})
        if not r.get("example_very_unclear"):
            c["ratings"].append({"rater_id": r.get("rater_id"), "labels": [x for x in GE_LABELS if int(r.get(x) or 0) == 1]})
    ok = [c for c in by.values() if len(c["ratings"]) >= 2]
    ok.sort(key=lambda c: hashlib.sha256((GE_SALT + str(c["record_id"])).encode("utf-8")).hexdigest())
    return ok[:GE_N]


def prepare_from_parquet(parquet: str, out: str) -> int:
    """（client 环境里跑）读 parquet → 抽样 → jsonl。"""
    import pyarrow.parquet as pq
    cols = ["text", "id", "subreddit", "created_utc", "rater_id", "example_very_unclear", *GE_LABELS]
    recs = ge_records(pq.read_table(parquet, columns=cols).to_pylist())
    with io.open(out + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        for c in recs:
            f.write(json.dumps(c, ensure_ascii=False, default=str) + "\n")
    os.replace(out + ".tmp", out)
    print(f"GoEmotions：{len(recs)} 条 → {out}")
    return 0


def download(url: str, dest: str, size: int, digest: str) -> None:
    if os.path.exists(dest) and os.path.getsize(dest) == size and t55.sha256_file(dest) == digest:
        return
    t55.log(f"下载 {GE_REPO} 的 {GE_FILE}（魔搭镜像，{size / 1e6:.1f} MB）")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=300) as r, open(dest + ".part", "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    os.replace(dest + ".part", dest)
    if os.path.getsize(dest) != size or t55.sha256_file(dest) != digest:
        raise SystemExit(f"{GE_FILE} 的大小或 sha256 和计划里记的不一致：魔搭上的数据可能改过，先停下")


def prepare_goemotions(client_py: str, state: dict) -> None:
    out = wpath("data", "goemotions_sample.jsonl")
    if os.path.exists(out) and state.get("ge_sample_sha256") == t55.sha256_file(out):
        return
    pq_path = wpath("data", "go_emotions_raw.parquet")
    download(GE_URL, pq_path, GE_SIZE, GE_SHA)
    t55.run_cmd([client_py, "-u", os.path.abspath(__file__), "--prepare-goemotions", pq_path, "--out", out])
    state["ge_sample_sha256"] = t55.sha256_file(out)
    state["ge_sample_n"] = sum(1 for _ in io.open(out, encoding="utf-8"))
    t55.save_json(wpath("state.json"), state)
    t55.log(f"GoEmotions 抽样：{state['ge_sample_n']} 条，sha256 {state['ge_sample_sha256'][:16]}…")


def load_docs(data: str, limit: int | None = None) -> list:
    if data == "ge":
        docs = [json.loads(l) for l in io.open(wpath("data", "goemotions_sample.jsonl"), encoding="utf-8") if l.strip()]
        return docs[:limit] if limit else docs
    return t55.load_docs(data, limit)


# ─── 编排（实例里跑；只用标准库） ─────────────────────────────────────

def ensure_model(tag: str) -> str:
    """T55 那个号上已有核对过的权重就直接用（逐个文件再核对一遍），否则下载到这一组的工作目录。"""
    alt = os.path.join(T55_MODELS, tag)
    m = t55.MODELS[tag]
    if os.path.isdir(alt) and all(os.path.exists(os.path.join(alt, p)) and os.path.getsize(os.path.join(alt, p)) == s
                                  for p, (s, _) in m["files"].items()):
        saved = t55.WORK
        t55.WORK = os.path.dirname(T55_MODELS)            # 让 t55.ensure_model 在 T55 的目录里核对
        try:
            return t55.ensure_model(tag)
        finally:
            t55.WORK = saved
    return t55.ensure_model(tag)


def start_server(arm: str, tag: str, vllm_cmd: str, server_py: str, state: dict):
    """起 vLLM：设置同 T55；C 组另加 --max-num-seqs 16，显存不够依次试三档。一档起来以后，这个模型一直用这一档。
    返回 (进程, 失败原因)：memory / unsupported / error。"""
    model_dir = ensure_model(tag)
    flags = t55.cli_flags(vllm_cmd, server_py)
    env, removed = t55.vllm_env()
    if removed:
        t55.log(f"vLLM 不继承镜像预设的 {', '.join(removed)}（服务设置只由开关决定）")
    if arm == "C":
        ladder = [tuple(state["rung"])] if "rung" in state else [(n, list(x)) for n, x in C_LADDER]
    else:
        ladder = [(state["max_model_len"], [])] if "max_model_len" in state else [(t55.MAX_MODEL_LEN, []), (t55.MAX_MODEL_LEN_FALLBACK, [])]
    reason = "error"
    for max_len, extra in ladder:
        t55.clean_gpu()
        args = t55.server_args(tag, model_dir, max_len, flags) + (C_EXTRA if arm == "C" else []) + list(extra)
        log_path = wpath("logs", f"vllm_{tag}_{time.strftime('%m%d_%H%M%S')}.log")
        t55.log(f"起 vLLM {t55.VLLM_VERSION}：{t55.MODELS[tag]['repo']}，max-model-len {max_len} {' '.join(extra)}（日志 {log_path}）")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        sink = io.open(log_path, "w", encoding="utf-8")
        proc = subprocess.Popen([vllm_cmd] + args, env=env, stdout=sink, stderr=subprocess.STDOUT)
        if t55.wait_ready(proc):
            if arm == "C":
                state.setdefault("rung", [max_len, list(extra)])
            else:
                state.setdefault("max_model_len", max_len)
            info = {"vllm": t55.VLLM_VERSION, "args": [t55.MODELS[tag]["repo"] if a == model_dir else a for a in args],
                    "gpu": t55.gpu_info()["name"], "max_model_len": max_len, "started_at": t55.stamp()}
            t55.save_json(wpath(f"server_info_{tag}.json"), info)
            t55.log("vLLM 已就绪：" + " ".join(info["args"]))
            return proc, None
        t55.stop_server(proc)
        sink.close()
        text = io.open(log_path, encoding="utf-8", errors="replace").read()[-8000:]
        reason = "unsupported" if t55.UNSUPPORTED_RE.search(text) else "memory" if t55.MEMORY_RE.search(text) else "error"
        t55.log(f"vLLM 没起来（max-model-len {max_len} {' '.join(extra)}，判为 {reason}）。日志最后一段：\n{text[-2500:]}")
        if reason != "memory":
            break
    return None, reason


def client_step(arm: str, client_py: str, tag: str, data: str, label: str, pass_no: int, limit: int | None = None) -> int:
    cmd = [client_py, "-u", os.path.abspath(__file__), "--client", "--arm", arm, "--tag", tag, "--data", data, "--label", label,
           "--pass", str(pass_no), "--runs-dir", wpath("runs"), "--server-info", wpath(f"server_info_{tag}.json"),
           "--concurrency", str(CONCURRENCY[arm])] + (["--limit", str(limit)] if limit else [])
    if data == "ge":
        cmd += ["--ge-sample", wpath("data", "goemotions_sample.jsonl")]
    return t55.stream_cmd(cmd, log_path=wpath("logs", "client.log"))


def outputs(path: str) -> dict:
    """成功的行 → record_id: 输出（A 是 labels，B、C 是 skills）。"""
    rows = {}
    if os.path.exists(path):
        for line in io.open(path, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r.get("status") == "succeeded":
                    rows[r["record_id"]] = r.get("labels", r.get("skills"))
    return rows


def pilot_stats(tag: str, data: str, n: int) -> dict:
    """试跑读两遍：第一遍成功几份、两遍都成功且输出逐字相同的有几份。不打印任何输出。"""
    docs = load_docs(data, n)
    att = {x: t55.attempts(wpath("runs", f"pilot_{tag}_{x}.jsonl")) for x in "ab"}
    rows = {x: outputs(wpath("runs", f"pilot_{tag}_{x}.jsonl")) for x in "ab"}
    both = [d["record_id"] for d in docs if d["record_id"] in rows["a"] and d["record_id"] in rows["b"]]
    return {"n": len(docs), "done_a": sum(d["record_id"] in att["a"] for d in docs),
            "done_b": sum(d["record_id"] in att["b"] for d in docs), "ok_a": len(rows["a"]), "ok_b": len(rows["b"]),
            "both_ok": len(both), "identical": sum(rows["a"][i] == rows["b"][i] for i in both)}


def run_model(arm: str, tag: str, labels: list, pilot, state: dict, client_py: str, server_py: str, vllm_cmd: str) -> str:
    """一个模型：起服务 →（有试跑的先试跑、判一次可行性）→ 各 label 第一遍 → 第二遍。返回 done / infeasible / stopped。"""
    decided = state.get("pilot", {}).get(tag)
    todo = [(d, l) for d, l in labels if not t55.label_complete(load_docs(d), t55.attempts(wpath("runs", f"{l}.jsonl")))]
    if decided and not decided["feasible"]:
        return "infeasible"
    if (decided or not pilot) and not todo:
        return "done"
    proc, reason = start_server(arm, tag, vllm_cmd, server_py, state)
    t55.save_json(wpath("state.json"), state)
    if proc is None:
        if reason == "error":
            return "stopped"
        why = "显存不够（试过的各档都起不来）" if reason == "memory" else "这版 vLLM 不支持这个模型"
        state.setdefault("pilot", {})[tag] = {"decided": t55.stamp(), "feasible": False, "why": [f"vLLM 起不来：{why}"]}
        t55.save_json(wpath("state.json"), state)
        return "infeasible"
    try:
        if pilot and not decided:
            data, n, min_ok = pilot
            t55.log(f"试跑 {t55.MODELS[tag]['repo']}：前 {n} 份读两遍")
            t0 = time.time()
            if client_step(arm, client_py, tag, data, f"pilot_{tag}_a", 1, n) != 0:
                return "stopped"
            sec_per_doc = (time.time() - t0) / max(len(t55.attempts(wpath("runs", f"pilot_{tag}_a.jsonl"))), 1)
            if client_step(arm, client_py, tag, data, f"pilot_{tag}_b", 1, n) != 0:
                return "stopped"
            stats = pilot_stats(tag, data, n)
            n_docs = sum(len(load_docs(d)) for d, _ in labels)
            projected = sec_per_doc * n_docs / 3600
            ok = stats["ok_a"] >= min_ok and projected <= t55.MAX_PROJECTED_H
            why = ([] if stats["ok_a"] >= min_ok else [f"第一遍只成功 {stats['ok_a']}/{stats['n']}（要 ≥ {min_ok}）"]) + \
                  ([] if projected <= t55.MAX_PROJECTED_H else [f"预计要 {projected:.1f} 小时（上限 {t55.MAX_PROJECTED_H:g}）"])
            state.setdefault("pilot", {})[tag] = {**stats, "sec_per_doc": round(sec_per_doc, 3), "projected_h": round(projected, 2),
                                                  "feasible": ok, "why": why, "decided": t55.stamp()}
            t55.save_json(wpath("state.json"), state)
            t55.log(f"试跑结果：第一遍成功 {stats['ok_a']}/{stats['n']}，两遍都成功 {stats['both_ok']} 份里逐字相同 {stats['identical']} 份；"
                    f"预计全部 {projected:.1f} 小时 → {'可行' if ok else '不可行：' + '；'.join(why)}")
            if not ok:
                return "infeasible"
        for pass_no in (1, 2):
            for data, label in labels:
                n = len(t55.select_docs(load_docs(data), t55.attempts(wpath("runs", f"{label}.jsonl")), pass_no))
                if n:
                    t55.log(f"{label}：第 {pass_no} 遍，{n} 份")
                    if client_step(arm, client_py, tag, data, label, pass_no) != 0:
                        return "stopped"
        return "done"
    finally:
        t55.stop_server(proc)


def seed_locks() -> None:
    """第一次在这个工作目录装环境前，放上 T55 记下的包版本（t55.ensure_venv 有这份清单就照它装）；
    client 环境另加 pyarrow（只用来读 GoEmotions 的 parquet）。"""
    for src, dst, extra in (("vllm_freeze.txt", "vllm_freeze.txt", []), ("client_freeze.txt", "client59_freeze.txt", ["pyarrow==21.0.0"])):
        if not os.path.exists(wpath(dst)):
            lines = io.open(os.path.join(T55_RECORDS, src), encoding="utf-8").read().split()
            os.makedirs(t55.WORK, exist_ok=True)
            with io.open(wpath(dst), "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(lines + extra) + "\n")


def ensure_venv(name: str, pins: list, impl=None) -> tuple:
    """t55.ensure_venv；照清单装时默认源缺某个版本，就改用官方 PyPI 再装一次（t55 只对没有清单的那条路这样做）。"""
    impl = impl or t55.ensure_venv
    try:
        return impl(name, pins)
    except SystemExit as error:
        t55.log(f"默认源照清单装不上，改用官方 PyPI 再装一次：{str(error)[-300:]}")
        saved = os.environ.get("PIP_INDEX_URL")
        os.environ["PIP_INDEX_URL"] = "https://pypi.org/simple"
        try:
            return impl(name, pins)
        finally:
            if saved is None:
                os.environ.pop("PIP_INDEX_URL", None)
            else:
                os.environ["PIP_INDEX_URL"] = saved


def server_python() -> tuple:
    """t55.server_python；它装 vLLM 环境时同样有改用官方 PyPI 的退路。"""
    original = t55.ensure_venv
    t55.ensure_venv = lambda name, pins: ensure_venv(name, pins, original)
    try:
        return t55.server_python()
    finally:
        t55.ensure_venv = original


def check_inputs(arm: str) -> None:
    """上传的数据和提示词与本机逐字相同（B、C 用 T55 记下的 sha256；A 的提示词记在每次运行的配置里）。"""
    if arm in ("B", "C"):
        for data in EN_DATA:
            if t55.sha256_file(os.path.join(EN, t55.DATA[data])) != t55.DOCS_SHA[data]:
                raise SystemExit(f"{t55.DATA[data]} 的 sha256 和 T55 记的不一致")
        if t55.sha256_file(os.path.join(W, "prompts", "english_skills_v1.md")) != t55.PROMPT_SHA:
            raise SystemExit("英文提示 v1 的 sha256 和 T55 记的不一致")
    elif not os.path.exists(GE_PROMPT):
        raise SystemExit("找不到 prompts/goemotions_v1.md")


def other_arm_running(arm: str) -> list:
    """同一个实例上别的组（或 T55）是不是在跑：一张卡一次只跑一组。"""
    p = t55.run_cmd(["pgrep", "-af", "t59_modelscope.py --run --arm |t55_qwen_pair.py --notebook"], check=False, quiet=True)
    mine = {str(os.getpid()), str(os.getppid())}
    return [l for l in p.stdout.splitlines() if l.split()[0] not in mine and f"--arm {arm}" not in l]


def summary() -> list:
    out = []
    for f in sorted(os.listdir(wpath("runs"))) if os.path.isdir(wpath("runs")) else []:
        if f.endswith(".jsonl"):
            att = t55.attempts(wpath("runs", f))
            out.append(f"{f[:-6]}: {len(att)} 份试过，{sum('succeeded' in v for v in att.values())} 份成功，"
                       f"{sum(len(v) >= 2 and 'succeeded' not in v for v in att.values())} 份两次都失败")
    return out


def pack(arm: str) -> str:
    path = results_zip(arm)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _dirs, files in os.walk(wpath("runs")):
            for f in files:
                p = os.path.join(root, f)
                z.write(p, os.path.join("runs", os.path.relpath(p, wpath("runs"))))
        for f in os.listdir(t55.WORK):
            if f.endswith(".json") or f.endswith("_freeze.txt") or f == "sessions.jsonl":
                z.write(wpath(f), os.path.join("records", f))
        for root, _dirs, files in os.walk(wpath("logs")):
            for f in files:
                z.write(os.path.join(root, f), os.path.join("records", "logs", f))
        if arm == "A" and os.path.exists(wpath("data", "goemotions_sample.jsonl")):
            z.write(wpath("data", "goemotions_sample.jsonl"), "data/goemotions_sample.jsonl")
    return path


def run_arm(arm: str) -> int:
    set_work(arm)
    os.makedirs(wpath("runs"), exist_ok=True)
    t55.log(f"T59–T61 第 {arm} 组（{RUNNER_VERSION}），工作目录 {t55.WORK}")
    busy = other_arm_running(arm)
    if busy:
        raise SystemExit("这个实例上已经在跑别的组，一张卡一次只跑一组：\n" + "\n".join(busy))
    check_inputs(arm)
    gpu = t55.gpu_info()
    t55.log(f"显卡：{gpu['name']}，{gpu['memory']}，驱动 {gpu['driver']}")
    seed_locks()
    t55_env = t55.load_json(os.path.join(T55_RECORDS, "env_first.json"), {})
    if (t55_env.get("gpu"), t55_env.get("python")) != (gpu["name"], sys.version.split()[0]):
        t55.log(f"注意：显卡或 Python 与 T55 不同（T55：{t55_env.get('gpu')}、{t55_env.get('python')}；这次：{gpu['name']}、"
                f"{sys.version.split()[0]}），只记下")
    client_py, client_pip = ensure_venv("client59", CLIENT_PINS)
    server_py, vllm_cmd, server_pip = server_python()
    t55.env_guard(gpu, server_pip, client_pip)
    with io.open(wpath("sessions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"started_at": t55.stamp(), "runner_version": RUNNER_VERSION, "arm": arm, "gpu": gpu}, ensure_ascii=False) + "\n")
    state = t55.load_json(wpath("state.json"), {})
    state["arm"] = arm
    t55.save_json(wpath("state.json"), state)
    if arm == "A":
        prepare_goemotions(client_py, state)
    for tag, labels, pilot in JOBS[arm]:
        result = run_model(arm, tag, labels, pilot, state, client_py, server_py, vllm_cmd)
        if result == "stopped":
            t55.log("这一步停下了（原因见上面）。处理好以后再运行同一条命令就接着跑，已成功的会跳过。")
            return 1
        if result == "infeasible":
            state["stopped"] = f"{tag} infeasible"
            t55.save_json(wpath("state.json"), state)
            t55.log(f"按计划：{t55.MODELS[tag]['repo']} 不可行，这一组停在这里（记录已保存）。")
            break
    for line in summary():
        t55.log(line)
    t55.log(f"结果已打包：{pack(arm)}。在左侧文件栏右键这个文件 → 下载。")
    return 0


# ─── 抽取（在 client 环境里跑） ────────────────────────────────────────

async def run_docs_rows(agent, docs, out_path, t8, row_of, sleep=asyncio.sleep, concurrency: int = 1) -> dict:
    """同 t55.run_docs_local 的出错分法（超出上下文长度、一直 5xx、格式不对 → 这一条失败；其余 4xx、连不上 → 整批停下），
    只是成功的行由 row_of 给出（A 组存 labels）。"""
    from pydantic_ai.exceptions import UnexpectedModelBehavior
    stats = {"skipped_already_done": 0, "succeeded": 0, "failed": 0, "transient_retries": 0}

    async def one(doc):
        waits = t8.wait_schedule(False)
        while True:
            try:
                res = await agent.run(doc["text"])
            except Exception as error:   # noqa: BLE001  分类处理
                status = t8.http_status(error)
                if status == 400 and t55.CONTEXT_RE.search(t55.error_text(error)):
                    print(f"  {doc['record_id']} 抽取失败：超出上下文长度", flush=True)
                    return {"record_id": doc["record_id"], "status": "failed", "error": str(error)[:500]}
                if status is not None and 400 <= status < 500 and status != 429:
                    raise t8.StopRun(f"vLLM 拒绝了请求（{t8.describe(error)}），后面的也会一样：先停下") from None
                if t8.transient(error):
                    wait = next(waits, None)
                    if wait is None and status is not None and status >= 500:
                        print(f"  {doc['record_id']} 抽取失败：等了 {len(t8.TRANSIENT_WAITS)} 次仍是 {t8.describe(error)}", flush=True)
                        return {"record_id": doc["record_id"], "status": "failed", "error": str(error)[:500]}
                    if wait is None:
                        raise t8.StopRun(f"{doc['record_id']} 等了 {len(t8.TRANSIENT_WAITS)} 次仍不行（{t8.describe(error)}），"
                                         "先停下。再运行同一条命令会接着跑。") from None
                    stats["transient_retries"] += 1
                    print(f"  {doc['record_id']}：{t8.describe(error)}，{wait} 秒后重试", flush=True)
                    await sleep(wait)
                    continue
                if not isinstance(error, UnexpectedModelBehavior) and status is None:
                    raise
                print(f"  {doc['record_id']} 抽取失败：{str(error)[:200]}", flush=True)
                return {"record_id": doc["record_id"], "status": "failed", "error": str(error)[:500]}
            usage = res.usage() if callable(res.usage) else res.usage
            return {"record_id": doc["record_id"], "status": "succeeded", **row_of(res),
                    "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}
    await t8.run_pool(docs, one, out_path, stats, concurrency)
    return stats


def fingerprint(arm: str, label: str, tag: str, data: str, docs_path: str, server: dict, t8, t43, concurrency: int) -> dict:
    import openai
    import pydantic_ai
    variant = {"A": "goemotions_v1", "B": "english_skills_v1 + definition (T60)", "C": "english_skills_v1"}[arm]
    return {"label": label, "runner_version": RUNNER_VERSION, "arm": arm, "model_name": t55.MODELS[tag]["repo"], "model_tag": tag,
            "model_files_sha256": t55.manifest_digest(tag), "endpoint": "vllm 127.0.0.1",
            "server": {"vllm": server["vllm"], "args": server["args"], "gpu": server["gpu"]},
            "prompt_variant": variant, "prompt_sha256": hashlib.sha256(instructions_of(arm, t43).encode("utf-8")).hexdigest(),
            "output": "labels (28 GoEmotions categories)" if arm == "A" else "skills (name, evidence)",
            "request": {"temperature": t8.TEMPERATURE, "extra_body": t55.EXTRA_BODY, "tool_choice": "auto",
                        "output": "tool final_result", "validation_retries": t8.VALIDATION_RETRIES,
                        "timeout_seconds": t55.TIMEOUT_SECONDS, "concurrency": concurrency},
            "versions": {"pydantic_ai": pydantic_ai.__version__, "openai": openai.__version__},
            "docs": docs_path, "docs_sha256": t55.sha256_file(docs_path)}


async def client_run(a) -> int:
    t8, t43 = t55.t8_helpers(), t55.load_t43()
    server = t55.load_json(a.server_info)
    if a.data == "ge":
        docs_path = a.ge_sample
        docs = [json.loads(l) for l in io.open(docs_path, encoding="utf-8") if l.strip()]
        docs = docs[: a.limit] if a.limit else docs
    else:
        docs_path = os.path.join(EN, t55.DATA[a.data])
        docs = t55.load_docs(a.data, a.limit)
    out = os.path.join(a.runs_dir, f"{a.label}.jsonl")
    todo = t55.select_docs(docs, t55.attempts(out), a.pass_no)
    fp = fingerprint(a.arm, a.label, a.tag, a.data, docs_path, server, t8, t43, a.concurrency)
    meta = os.path.join(a.runs_dir, f"{a.label}.meta.json")
    if os.path.exists(meta):
        diff = t8.config_diff(t55.load_json(meta), fp)          # 并发数、脚本版本不算配置变了
        if diff:
            raise SystemExit(f"{a.label} 已有结果，但配置变了：{diff}。不要混在一起。")
    else:
        t55.save_json(meta, {**fp, "started_at": t8.now()})
    os.makedirs(os.path.join(a.runs_dir, "_sessions"), exist_ok=True)
    with io.open(os.path.join(a.runs_dir, "_sessions", f"{a.label}.sessions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"started_at": t8.now(), "runner_version": RUNNER_VERSION, "concurrency": a.concurrency,
                            "pass": a.pass_no, "limit": a.limit, "todo": len(todo)}) + "\n")
    if not todo:
        return 0
    raw_log = t8.RawLog(os.path.join(a.runs_dir, "_raw", a.label))
    agent = make_agent(a.arm, t55.qwen_model(t55.MODELS[a.tag]["repo"], raw_log=raw_log), t8, t43)
    print(f"{t55.MODELS[a.tag]['repo']} · 第 {a.arm} 组 · 第 {a.pass_no} 遍 {len(todo)} 份 → {a.label}.jsonl · 并发 {a.concurrency}", flush=True)
    if a.arm == "A":
        stats = await run_docs_rows(agent, todo, out, t8, lambda res: {"labels": list(res.output.labels)}, concurrency=a.concurrency)
    else:
        stats = await t55.run_docs_local(agent, todo, out, t8, concurrency=a.concurrency)   # B、C 与 T55 同一个函数
    print("完成：", stats, flush=True)
    return 0


# ─── 本机：打包上传文件、收回结果 ───────────────────────────────────────

BUNDLE_FILES = ["scripts/paths.py", "scripts/t43_english.py", "scripts/t8_run_legacy.py", "scripts/t55_qwen_pair.py",
                "scripts/t59_modelscope.py", "prompts/english_skills_v1.md", "prompts/goemotions_v1.md"] + \
               [f"data/english/{t55.DATA[d]}" for d in EN_DATA] + \
               [f"data/english/runs/_t55/{f}" for f in ("vllm_freeze.txt", "client_freeze.txt", "env_first.json")]

RUN_SH = r"""#!/bin/bash
# T59–T61 · 魔搭上的三组。用法：bash /mnt/workspace/run_t59.sh A   （B、C 同理）
# 解压 /mnt/workspace/t59_bundle.zip，在后台运行这一组（关网页、电脑休眠都不影响）；已经在跑就什么都不做。
ARM="$1"
case "$ARM" in A|B|C) ;; *) echo "用法：bash /mnt/workspace/run_t59.sh A   （或 B、C）"; exit 2 ;; esac
cd /mnt/workspace || exit 1
if pgrep -f "t59_modelscope.py --run --arm $ARM" > /dev/null; then
  echo "第 $ARM 组已经在后台跑了，不用再启动。看进度：tail -n 20 /mnt/workspace/t59_$ARM.log"
  exit 0
fi
if [ ! -f /mnt/workspace/t59_bundle.zip ]; then
  echo "找不到 /mnt/workspace/t59_bundle.zip：先把它上传到左侧文件栏的根目录"
  exit 1
fi
PY=/usr/local/bin/python
[ -x "$PY" ] || PY="$(command -v python3)"
rm -rf /mnt/workspace/t59_bundle
"$PY" -c "import zipfile; zipfile.ZipFile('/mnt/workspace/t59_bundle.zip').extractall('/mnt/workspace/t59_bundle')" || exit 1
setsid nohup "$PY" -u /mnt/workspace/t59_bundle/paper/scripts/t59_modelscope.py --run --arm "$ARM" >> "/mnt/workspace/t59_$ARM.log" 2>&1 < /dev/null &
sleep 5
echo "第 $ARM 组已在后台启动。看进度：tail -n 20 /mnt/workspace/t59_$ARM.log"
tail -n 5 "/mnt/workspace/t59_$ARM.log"
"""


def make_bundle(outdir: str) -> int:
    os.makedirs(outdir, exist_ok=True)
    manifest = {}
    zpath = os.path.join(outdir, "t59_bundle.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in BUNDLE_FILES:
            data = open(os.path.join(W, *rel.split("/")), "rb").read()
            if rel.endswith((".py", ".md")):
                data = data.replace(b"\r\n", b"\n")          # 云上是 Linux；内容和哈希不因换行改变
            z.writestr(f"paper/{rel}", data)
            manifest[f"paper/{rel}"] = hashlib.sha256(data).hexdigest()
        z.writestr("MANIFEST.json", json.dumps({"runner_version": RUNNER_VERSION, "files": manifest}, indent=1))
    with io.open(os.path.join(outdir, "run_t59.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write(RUN_SH)
    print(f"已写出 {zpath}（{os.path.getsize(zpath) / 1e6:.1f} MB）和 run_t59.sh")
    return 0


def import_results(zpath: str, roots: dict | None = None) -> int:
    """A 组 → data/goemotions/（runs/、goemotions_sample.jsonl、_t59/ 记录）；B、C 组 → data/english/runs/（记录放 _t59_<组>/）。
    已有同名文件时只接受内容完全相同的，不覆盖。"""
    roots = roots or {"A": os.path.join(W, "data", "goemotions"), "EN": os.path.join(EN, "runs")}
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        if any(n.startswith("/") or ".." in n.split("/") for n in names):
            raise SystemExit("压缩包里有不安全的路径")
        arm = json.loads(z.read("records/state.json"))["arm"]
        plan = []
        for n in names:
            if n.endswith("/"):
                continue
            head, _, rest = n.partition("/")
            if arm == "A":
                base = roots["A"]
                target = {"runs": os.path.join(base, "runs"), "records": os.path.join(base, "_t59"), "data": base}.get(head)
            else:
                target = {"runs": roots["EN"], "records": os.path.join(roots["EN"], f"_t59_{arm}")}.get(head)
            if target is None:
                continue
            target = os.path.join(target, *rest.split("/"))
            data = z.read(n)
            if os.path.exists(target) and open(target, "rb").read() != data:
                raise SystemExit(f"{target} 已存在且内容不同：先看清楚再处理，不覆盖")
            plan.append((target, data))
    for target, data in plan:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(data)
    print(f"第 {arm} 组：已放好 {len(plan)} 个文件")
    return 0


# ─── 自检（本机，离线） ───────────────────────────────────────────────

async def self_test() -> int:
    import httpx
    t8h, t43 = t55.t8_helpers(), t55.load_t43()
    # 1. 提示词：B 只多一句、锚点只一处；A 的提示列出全部 28 个类别；C 与 T55 相同
    v1, dp = t43.prompt_text(), def_prompt(t43)
    assert dp.count(DEF_SENTENCE) == 1 and dp.replace(DEF_SENTENCE, "", 1) == v1 and v1.count(DEF_ANCHOR) == 1
    assert dp.index(DEF_SENTENCE) == dp.index(DEF_ANCHOR) + len(DEF_ANCHOR)
    ge = prompt_lf(GE_PROMPT)
    assert all(f"- {x}:" in ge for x in GE_LABELS) and len(GE_LABELS) == 28 == len(set(GE_LABELS))
    assert instructions_of("C", t43) == v1 and hashlib.sha256(v1.encode("utf-8")).hexdigest() == t55.PROMPT_SHA
    # 2. 请求体：三组都同 T55 的客户端（关思考、温度 0、tool_choice auto、工具 final_result），只是系统提示和输出不同
    seen = {}

    def capture(key, content):
        def handler(request):
            seen.setdefault(key, []).append(json.loads(request.content))
            return httpx.Response(200, json={"id": "x", "object": "chat.completion", "created": 0, "model": "m", "choices": [{
                "index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "c1", "type": "function", "function": {"name": "final_result", "arguments": json.dumps(content)}}]}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))
    skills = {"skills": [{"name": "teamwork", "evidence": "work in a team"}]}
    for arm, content in (("A", {"labels": ["gratitude", "joy"]}), ("B", skills), ("C", skills)):
        agent = make_agent(arm, t55.qwen_model("Qwen/Qwen3-8B", http_client=capture(arm, content)), t8h, t43)
        res = await agent.run("Thanks, this made my day!")
        q = seen[arm][0]
        assert q["chat_template_kwargs"] == {"enable_thinking": False} and q["temperature"] == 0.0 and q["tool_choice"] == "auto"
        assert q["messages"][0] == {"role": "system", "content": instructions_of(arm, t43).strip()}, arm
        tool = q["tools"][0]["function"]
        assert tool["name"] == "final_result" and "$defs" not in json.dumps(tool) and "strict" not in tool, arm
        if arm == "A":
            assert list(res.output.labels) == ["gratitude", "joy"]
            enum = tool["parameters"]["properties"]["labels"]["items"]["enum"]
            assert tuple(enum) == GE_LABELS, enum
        else:
            assert res.output.skills[0].name == "teamwork"
    assert {k: v for k, v in seen["B"][0].items() if k != "messages"} == {k: v for k, v in seen["C"][0].items() if k != "messages"}
    # 3. A 组的出错分法与 T55 相同；成功行存 labels
    reply = {"labels": ["neutral"]}

    def scripted(request):
        rid = json.loads(request.content)["messages"][1]["content"]
        if rid == "long":
            return httpx.Response(400, json={"object": "error", "message": "This model's maximum context length is 12288 tokens."})
        if rid == "busy" and not seen.setdefault("busy", []):
            seen["busy"].append(1)
            return httpx.Response(503, json={"object": "error", "message": "overloaded"})
        if rid == "junk":
            return httpx.Response(200, json={"id": "x", "object": "chat.completion", "created": 0, "model": "m", "choices": [{
                "index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "no tool"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
        if rid == "bad_label":
            return capture_reply({"labels": ["happiness"]})
        if rid == "config":
            return httpx.Response(400, json={"object": "error", "message": "bad request"})
        return capture_reply(reply)

    def capture_reply(content):
        return httpx.Response(200, json={"id": "x", "object": "chat.completion", "created": 0, "model": "m", "choices": [{
            "index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": None, "tool_calls": [{
                "id": "c1", "type": "function", "function": {"name": "final_result", "arguments": json.dumps(content)}}]}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})
    waited = []

    async def no_sleep(s):
        waited.append(s)
    tmp = tempfile.mkdtemp(prefix="t59_selftest_")
    try:
        agent = make_agent("A", t55.qwen_model("Qwen/Qwen3-8B", http_client=httpx.AsyncClient(transport=httpx.MockTransport(scripted))),
                           t8h, t43)
        docs = [{"record_id": r, "text": r} for r in ("ok", "long", "busy", "junk", "bad_label")]
        out = os.path.join(tmp, "x.jsonl")
        stats = await run_docs_rows(agent, docs, out, t8h, lambda res: {"labels": list(res.output.labels)}, sleep=no_sleep, concurrency=2)
        rows = {r["record_id"]: r for r in (json.loads(l) for l in io.open(out, encoding="utf-8"))}
        assert stats["succeeded"] == 2 and stats["failed"] == 3 and waited == [15], stats
        assert rows["ok"]["labels"] == ["neutral"] and rows["busy"]["status"] == "succeeded", rows
        assert rows["bad_label"]["status"] == "failed", "不在 28 个类别里的标签应当校验不过"
        try:
            await run_docs_rows(agent, [{"record_id": "config", "text": "config"}], os.path.join(tmp, "y.jsonl"), t8h,
                                lambda res: {}, sleep=no_sleep)
            raise AssertionError("其余 400 应当整批停下")
        except SystemExit:
            pass
        # 4. GoEmotions 抽样：有效标注、合格评论、按 sha256 排序、标签名
        rows_raw = []
        for i in range(30):
            for j in range(3):
                r = {"id": f"c{i}", "text": f"comment {i}", "subreddit": "s", "created_utc": 1.0, "rater_id": j,
                     "example_very_unclear": (i % 10 == 0 and j > 0), **{x: 0 for x in GE_LABELS}}
                r["joy" if j < 2 else "neutral"] = 1
                rows_raw.append(r)
        saved_n = globals()["GE_N"]
        globals()["GE_N"] = 20
        try:
            recs = ge_records(rows_raw)
        finally:
            globals()["GE_N"] = saved_n
        assert len(recs) == 20 and all(len(c["ratings"]) >= 2 for c in recs) and not any(c["record_id"] in ("c0", "c10", "c20") for c in recs)
        order = sorted((c for c in recs), key=lambda c: hashlib.sha256((GE_SALT + c["record_id"]).encode()).hexdigest())
        assert recs == order and recs[0]["ratings"][0]["labels"] == ["joy"] and recs[0]["ratings"][2]["labels"] == ["neutral"]
        assert set(recs[0]) == {"record_id", "text", "subreddit", "created_utc", "ratings"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # 5. 运行清单
    assert [t for t, _, _ in JOBS["A"]] == ["qwen3_8b", "qwen25_7b"] and JOBS["A"][0][2] == ("ge", 64, 60)
    assert [l for _, l in JOBS["B"][0][1]] == ["ss_qwen3_8b_def_r1", "nyc_qwen3_8b_def_r1", "uj_qwen3_8b_def_r1"]
    assert JOBS["C"][0][1][-1] == ("nyc", "nyc_qwen35_9b_r2") and JOBS["C"][0][2] == ("nyc", 32, 29)
    assert all(t in t55.MODELS for jobs in JOBS.values() for t, _, _ in jobs)
    labels = [l for jobs in JOBS.values() for _, ls, _ in jobs for _, l in ls]
    assert len(labels) == len(set(labels)) and not any(l.endswith(("_qwen3_8b_r1", "_qwen25_7b_r1")) and not l.startswith("ge_")
                                                       for l in labels), "不能和 T55 已有的运行重名"
    tries = []

    def flaky(name, pins):
        tries.append(os.environ.get("PIP_INDEX_URL"))
        if len(tries) == 1:
            raise SystemExit("No matching distribution")
        return ("py", ["pip"])
    saved_log, t55.log = t55.log, (lambda msg: None)
    try:
        assert ensure_venv("x", [], flaky) == ("py", ["pip"]) and tries[1] == "https://pypi.org/simple"
    finally:
        t55.log = saved_log
    assert "PIP_INDEX_URL" not in os.environ or os.environ["PIP_INDEX_URL"] == tries[0], "退路用完要还原"
    flow_test()
    bundle_test()
    print("自检通过：B 的提示只多一句定义、A 的提示列全 28 类、C 同 T55；三组请求体除系统提示和输出外与 T55 相同；"
          "A 组出错分法同 T55、不在列表里的标签校验不过；GoEmotions 抽样规则；编排（试跑、可行性、两次机会、接着跑、"
          "C 组三档显存设置都起不来时停下）；打包与收回")
    return 0


def flow_test() -> None:
    """编排走一遍（假的服务和客户端）：A 试跑 → 判定 → 两遍；中途停下再运行接着跑；C 起不来判为不可行；全跑完再运行什么都不重跑。"""
    g = globals()
    names = ("start_server", "client_step", "prepare_goemotions", "check_inputs", "other_arm_running")
    saved = {k: g[k] for k in names}
    t55_saved = {k: getattr(t55, k) for k in ("gpu_info", "ensure_venv", "server_python", "env_guard", "stop_server", "WORK")}
    calls = {"stop_once": True, "starts": 0}
    work_root = tempfile.mkdtemp(prefix="t59_flow_")

    def fake_prepare(client_py, state):
        out = wpath("data", "goemotions_sample.jsonl")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with io.open(out, "w", encoding="utf-8") as f:
            for i in range(300):
                f.write(json.dumps({"record_id": f"g{i}", "text": f"t{i}", "ratings": []}) + "\n")
        state["ge_sample_sha256"] = t55.sha256_file(out)

    def fake_client(arm, client_py, tag, data, label, pass_no, limit=None):
        out = wpath("runs", f"{label}.jsonl")
        todo = t55.select_docs(load_docs(data, limit), t55.attempts(out), pass_no)
        with io.open(out, "a", encoding="utf-8") as f:
            for i, d in enumerate(todo):
                if calls["stop_once"] and label == "ge_qwen3_8b_r1" and i == 50:
                    calls["stop_once"] = False
                    return 1
                fail = pass_no == 1 and not label.startswith("pilot") and i % 37 == 0
                key = "labels" if data == "ge" else "skills"
                f.write(json.dumps({"record_id": d["record_id"], "status": "failed" if fail else "succeeded",
                                    key: [] if fail else ["joy"]}) + "\n")
        return 0

    def fake_start(arm, tag, vllm_cmd, server_py, state):
        calls["starts"] += 1
        if arm == "C":
            return None, "memory"
        state.setdefault("max_model_len", 12288)
        t55.save_json(wpath(f"server_info_{tag}.json"), {"vllm": t55.VLLM_VERSION, "args": [], "gpu": "NVIDIA A10"})
        return object(), None
    try:
        g.update(start_server=fake_start, client_step=fake_client, prepare_goemotions=fake_prepare,
                 check_inputs=lambda arm: None, other_arm_running=lambda arm: [])
        t55.gpu_info = lambda: {"name": "NVIDIA A10", "driver": "1", "memory": "23028 MiB", "used_mib": 0, "count": 1}
        t55.ensure_venv = lambda name, pins: ("py", ["pip"])
        t55.server_python = lambda: ("py", "vllm", ["pip"])
        t55.env_guard = lambda *a: {}
        t55.stop_server = lambda proc: None
        os.environ["T59_RESULTS_DIR"] = work_root
        for arm in ("A", "C"):
            os.environ["T59_WORK"] = os.path.join(work_root, arm)
            rc = run_arm(arm)
            if arm == "A":
                assert rc == 1 and not calls["stop_once"], "A 应在 ge_qwen3_8b_r1 中途停下"
                rc = run_arm(arm)
                assert rc == 0
                st = t55.load_json(wpath("state.json"))
                assert st["pilot"]["qwen3_8b"]["feasible"] and st["arm"] == "A", st
                for _tag, labels, _p in JOBS["A"]:
                    for data, label in labels:
                        att = t55.attempts(wpath("runs", f"{label}.jsonl"))
                        assert t55.label_complete(load_docs(data), att) and len(att) == 300, label
                        assert all(v in (["succeeded"], ["failed", "succeeded"]) for v in att.values()), label
                n = calls["starts"]
                assert run_arm(arm) == 0 and calls["starts"] == n, "全跑完再运行，不应再起服务"
                lock_c = io.open(wpath("client59_freeze.txt"), encoding="utf-8").read().split()
                lock_s = io.open(wpath("vllm_freeze.txt"), encoding="utf-8").read().split()
                assert "pyarrow==21.0.0" in lock_c and "openai==2.45.0" in lock_c and "vllm==0.32.0" in lock_s, "环境要照 T55 记下的版本装"
                with zipfile.ZipFile(results_zip("A")) as z:
                    names_in = z.namelist()
                    assert "records/state.json" in names_in and "data/goemotions_sample.jsonl" in names_in
                    assert any(x.startswith("runs/pilot_qwen3_8b_a") for x in names_in)
            else:
                assert rc == 0
                st = t55.load_json(wpath("state.json"))
                assert st["pilot"]["qwen35_9b"]["feasible"] is False and st["stopped"] == "qwen35_9b infeasible", st
                assert not os.path.exists(wpath("runs", "nyc_qwen35_9b_r1.jsonl"))
        roots = {"A": os.path.join(work_root, "local_ge"), "EN": os.path.join(work_root, "local_en")}
        import_results(results_zip("A"), roots)
        assert os.path.exists(os.path.join(roots["A"], "runs", "ge_qwen25_7b_r1.jsonl"))
        assert os.path.exists(os.path.join(roots["A"], "goemotions_sample.jsonl"))
        import_results(results_zip("A"), roots)                     # 同样的内容再放一次：不报错
        import_results(results_zip("C"), roots)
        assert os.path.exists(os.path.join(roots["EN"], "_t59_C", "state.json"))
    finally:
        g.update(saved)
        for k, v in t55_saved.items():
            setattr(t55, k, v)
        for k in ("T59_WORK", "T59_RESULTS_DIR"):
            os.environ.pop(k, None)
        shutil.rmtree(work_root, ignore_errors=True)


def bundle_test() -> None:
    bdir = tempfile.mkdtemp(prefix="t59_bundle_")
    try:
        make_bundle(bdir)
        with zipfile.ZipFile(os.path.join(bdir, "t59_bundle.zip")) as z:
            names = set(z.namelist())
            assert {f"paper/{r}" for r in BUNDLE_FILES} | {"MANIFEST.json"} == names, names
            for d in EN_DATA:
                assert hashlib.sha256(z.read(f"paper/data/english/{t55.DATA[d]}")).hexdigest() == t55.DOCS_SHA[d]
            assert hashlib.sha256(z.read("paper/prompts/english_skills_v1.md")).hexdigest() == t55.PROMPT_SHA
            assert b"\r\n" not in z.read("paper/scripts/t59_modelscope.py")
        sh = open(os.path.join(bdir, "run_t59.sh"), "rb").read()
        assert b"\r\n" not in sh and b"--run --arm" in sh and sh.startswith(b"#!/bin/bash")
    finally:
        shutil.rmtree(bdir, ignore_errors=True)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--self-test", action="store_true")
    p.add_argument("--make-bundle", metavar="DIR")
    p.add_argument("--import-results", metavar="ZIP")
    p.add_argument("--run", action="store_true", help="在魔搭实例里跑一组（可重复运行，接着跑）")
    p.add_argument("--arm", choices=ARMS)
    p.add_argument("--pack", action="store_true", help="把这一组现有的结果打包（不跑）")
    p.add_argument("--prepare-goemotions", metavar="PARQUET", help="（编排内部用）读 parquet、抽样")
    p.add_argument("--out")
    p.add_argument("--client", action="store_true", help="（编排内部用）跑一个 label 的一遍")
    p.add_argument("--tag", choices=sorted(t55.MODELS))
    p.add_argument("--data", choices=("ge",) + EN_DATA)
    p.add_argument("--label")
    p.add_argument("--pass", dest="pass_no", type=int, choices=(1, 2), default=1)
    p.add_argument("--limit", type=int)
    p.add_argument("--runs-dir")
    p.add_argument("--server-info")
    p.add_argument("--concurrency", type=int, default=16)
    p.add_argument("--ge-sample")
    a = p.parse_args()
    if a.self_test:
        return asyncio.run(self_test())
    if a.make_bundle:
        return make_bundle(a.make_bundle)
    if a.import_results:
        return import_results(a.import_results)
    if a.prepare_goemotions:
        return prepare_from_parquet(a.prepare_goemotions, a.out)
    if a.run or a.pack:
        if not a.arm:
            raise SystemExit("需要 --arm A、B 或 C")
        if a.pack:
            set_work(a.arm)
            print(pack(a.arm))
            return 0
        return run_arm(a.arm)
    if a.client:
        if not (a.arm and a.tag and a.data and a.label and a.server_info and a.runs_dir):
            raise SystemExit("--client 需要 --arm --tag --data --label --server-info --runs-dir")
        if a.data == "ge" and not a.ge_sample:
            raise SystemExit("A 组的 --client 需要 --ge-sample")
        return asyncio.run(client_run(a))
    p.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
