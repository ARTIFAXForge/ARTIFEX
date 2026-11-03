# -*- coding: utf-8 -*-
"""T64 · 魔搭上的第 F 组：GoEmotions「要求引用原文」臂（Qwen3-8B、Qwen2.5-7B 各读一遍）

计划：artifacts/t64_goemotions_evidence_plan.md。
环境、模型下载与核对、vLLM 的起停与各档设置、客户端、出错处理、每条两次机会、GoEmotions 样本：导入 t62_modelscope.py
（它再导入 t59_modelscope.py、t55_qwen_pair.py），函数原样用。这里只加：
  - 提示词 prompts/goemotions_evid_v1.md（goemotions_v1 在最后一句前多一段：每个情绪都要引出原话，引不出就不选）
  - 输出 emotions = [{label, evidence}]；校验：除 neutral 外，evidence 去掉首尾标点、不分大小写、空白合一、弯引号当直引号后，
    必须是评论原文的一段。不是就请模型重来（同一次请求里最多 2 次，与 T59 的校验失败重试同一个额度），还不行这一条记为失败
  - 工作目录 /mnt/workspace/t64_F；结果 /mnt/workspace/t64_F_results.zip；收回到 data/goemotions/runs/ 和 data/goemotions/_t64_F/
用法：
  本机/云端  python scripts/t64_modelscope.py --self-test
            python scripts/t64_modelscope.py --make-bundle <目录>      生成 t64_bundle.zip 和 run_t64.sh
            python scripts/t64_modelscope.py --import-results <zip>
  魔搭实例   bash /mnt/workspace/run_t64.sh        （后台跑，日志 /mnt/workspace/t64_F.log）

1.1.0（2026-11-03 夜，只改装环境）：装环境改用 t62_modelscope.py 1.1.0 的 ensure_envs（随包带核对过的 quack-kernels 官方安装包，
默认源装不上依次改用清华、腾讯镜像和官方 PyPI，pip 超时放宽）；包的版本、抽取、设置都不变。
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
import zipfile

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
W = paths.PAPER
SCRIPTS = paths.SCRIPTS
GE_DIR = os.path.join(W, "data", "goemotions")
RUNNER_VERSION = "t64-modelscope/1.1.0"


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(SCRIPTS, file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t62 = _load("t62_modelscope", "t62_modelscope.py")
t59, t55 = t62.t59, t62.t55                          # 同一组模块对象

# ─── 计划里写定的设置 ───────────────────────────────────────────────
ARM = "F"
EVID_PROMPT = os.path.join(W, "prompts", "goemotions_evid_v1.md")
EVID_PROMPT_SHA = "b0bb60d398c549c7e458713811791aa955018447643d31a409c81b4bc48d8490"
ANCHOR = t62.GE_DEF_ANCHOR                           # 「Return the result with the final_result tool.」
JOBS = [("qwen3_8b", [("ge", "ge_qwen3_8b_evid_r1")]), ("qwen25_7b", [("ge", "ge_qwen25_7b_evid_r1")])]
CONCURRENCY = t62.CONCURRENCY["ge"]                 # 32，同 T59 A 组、T63
QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "´": "'", "`": "'"})
STRIP = " \t\n\"'.,!?;:()[]{}…-"
if "/mnt/workspace/t64_F" not in t62.MODEL_ROOTS:
    t62.MODEL_ROOTS.append("/mnt/workspace/t64_F")


def set_work() -> None:
    t55.WORK = os.environ.get("T64_WORK", "/mnt/workspace/t64_F")
    t55.VENVS = os.environ.get("T64_VENVS", "/root/t64_venvs")


def wpath(*p: str) -> str:
    return t55.wpath(*p)


def results_zip() -> str:
    return os.path.join(os.environ.get("T64_RESULTS_DIR", "/mnt/workspace"), "t64_F_results.zip")


# ─── 提示词、输出、校验 ───────────────────────────────────────────────

def evid_block() -> str:
    """要求引用的提示词比 goemotions_v1 多出的那一段（锚点之前）。"""
    v1, ep = t59.prompt_lf(t59.GE_PROMPT), t59.prompt_lf(EVID_PROMPT)
    if v1.count(ANCHOR) != 1 or ep.count(ANCHOR) != 1:
        raise SystemExit("GoEmotions 提示词里找不到锚点（要只出现一次）")
    head, tail = v1.split(ANCHOR)
    if not (ep.startswith(head) and ep.endswith(ANCHOR + tail)):
        raise SystemExit("goemotions_evid_v1.md 不是 goemotions_v1.md 在锚点前多一段")
    return ep[len(head): len(ep) - len(ANCHOR + tail)]


def norm(s: str) -> str:
    return " ".join(s.translate(QUOTES).lower().split())


def grounded(evidence: str, text: str) -> bool:
    e = norm(evidence).strip(STRIP)
    return bool(e) and e in norm(text)


def evidence_type():
    from typing import Literal
    from pydantic import BaseModel, Field
    Label = Literal[t59.GE_LABELS]                              # noqa: N806

    class Emotion(BaseModel):
        label: Label = Field(description="emotion label from the list")
        evidence: str = Field(description="the exact words of the comment that express this emotion; empty for neutral")

    class EmotionsWithEvidence(BaseModel):
        emotions: list[Emotion] = Field(min_length=1, description="the emotions the writer expresses, each with its evidence")
    return EmotionsWithEvidence


def ungrounded(output, text: str) -> list:
    return [e.label for e in output.emotions if e.label != "neutral" and not grounded(e.evidence, text)]


def make_agent(model, t8):
    from pydantic_ai import Agent, ModelRetry, RunContext
    agent = Agent(model, output_type=evidence_type(), instructions=t59.prompt_lf(EVID_PROMPT), retries=t8.VALIDATION_RETRIES,
                  model_settings={"temperature": t8.TEMPERATURE})          # 设置同 T59 A 组，只换提示词和输出

    @agent.output_validator
    def check(ctx: RunContext, output):
        bad = ungrounded(output, ctx.prompt if isinstance(ctx.prompt, str) else str(ctx.prompt))
        if bad:
            raise ModelRetry(f"These labels are not supported by words copied from the comment: {', '.join(bad)}. "
                             "For each label, copy into evidence the exact words of the comment that express it, or remove the label.")
        return output
    return agent


def row_of(res) -> dict:
    labels = list(dict.fromkeys(e.label for e in res.output.emotions))
    return {"labels": labels, "evidence": [[e.label, e.evidence] for e in res.output.emotions]}


# ─── 编排（实例里跑；只用标准库） ─────────────────────────────────────

def client_step(client_py: str, tag: str, data: str, label: str, pass_no: int) -> int:
    cmd = [client_py, "-u", os.path.abspath(__file__), "--client", "--tag", tag, "--label", label, "--pass", str(pass_no),
           "--runs-dir", wpath("runs"), "--server-info", wpath(f"server_info_{tag}.json"), "--concurrency", str(CONCURRENCY),
           "--work", t55.WORK]
    return t55.stream_cmd(cmd, log_path=wpath("logs", "client.log"))


def run_model(tag: str, labels: list, state: dict, client_py: str, server_py: str, vllm_cmd: str) -> str:
    """一个模型：起服务（各档同 T59 A 组，用 t62 的函数）→ 各 label 第一遍 → 第二遍。返回 done / infeasible / stopped。"""
    decided = state.get("pilot", {}).get(tag)
    todo = [(d, l) for d, l in labels if not t55.label_complete(t59.load_docs(d), t55.attempts(wpath("runs", f"{l}.jsonl")))]
    if decided and not decided["feasible"]:
        return "infeasible"
    if not todo:
        return "done"
    proc, reason = t62.start_server(ARM, tag, vllm_cmd, server_py, state)
    t55.save_json(wpath("state.json"), state)
    if proc is None:
        if reason == "error":
            return "stopped"
        why = "显存不够（试过的各档都起不来）" if reason == "memory" else "这版 vLLM 不支持这个模型"
        state.setdefault("pilot", {})[tag] = {"decided": t55.stamp(), "feasible": False, "why": [f"vLLM 起不来：{why}"]}
        t55.save_json(wpath("state.json"), state)
        return "infeasible"
    try:
        for pass_no in (1, 2):
            for data, label in labels:
                n = len(t55.select_docs(t59.load_docs(data), t55.attempts(wpath("runs", f"{label}.jsonl")), pass_no))
                if n:
                    t55.log(f"{label}：第 {pass_no} 遍，{n} 份")
                    if client_step(client_py, tag, data, label, pass_no) != 0:
                        return "stopped"
        return "done"
    finally:
        t55.stop_server(proc)


def check_inputs() -> None:
    if t55.sha256_file(t62.GE_SAMPLE) != t62.GE_SAMPLE_SHA:
        raise SystemExit("goemotions_sample.jsonl 的 sha256 和 T59 记的不一致")
    if hashlib.sha256(t59.prompt_lf(t59.GE_PROMPT).encode("utf-8")).hexdigest() != t62.GE_PROMPT_SHA:
        raise SystemExit("goemotions_v1.md 的 sha256 和 T59 记的不一致")
    if hashlib.sha256(t59.prompt_lf(EVID_PROMPT).encode("utf-8")).hexdigest() != EVID_PROMPT_SHA:
        raise SystemExit("goemotions_evid_v1.md 的 sha256 和计划里记的不一致")
    evid_block()


def other_arm_running() -> list:
    """同一个实例上别的组（T55、T59、T62）是不是在跑：一张卡一次只跑一组。"""
    p = t55.run_cmd(["pgrep", "-af", "t59_modelscope.py --run --arm |t55_qwen_pair.py --notebook|t62_modelscope.py --run --arm |"
                     "t64_modelscope.py --run"], check=False, quiet=True)
    mine = {str(os.getpid()), str(os.getppid())}
    return [l for l in p.stdout.splitlines() if l.split()[0] not in mine and "t64_modelscope.py --run" not in l]


def pack() -> str:
    path = results_zip()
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
    return path


def run_arm() -> int:
    set_work()
    os.makedirs(wpath("runs"), exist_ok=True)
    t55.log(f"T64 第 {ARM} 组（{RUNNER_VERSION}），工作目录 {t55.WORK}")
    busy = other_arm_running()
    if busy:
        raise SystemExit("这个实例上已经在跑别的组，一张卡一次只跑一组：\n" + "\n".join(busy))
    check_inputs()
    t62.place_sample()
    gpu = t55.gpu_info()
    t55.log(f"显卡：{gpu['name']}，{gpu['memory']}，驱动 {gpu['driver']}")
    client_py, client_pip, server_py, vllm_cmd, server_pip = t62.ensure_envs()
    t55.env_guard(gpu, server_pip, client_pip)
    with io.open(wpath("sessions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"started_at": t55.stamp(), "runner_version": RUNNER_VERSION, "arm": ARM, "gpu": gpu}, ensure_ascii=False) + "\n")
    state = t55.load_json(wpath("state.json"), {})
    state["arm"] = ARM
    state.pop("stopped", None)
    t55.save_json(wpath("state.json"), state)
    for tag, labels in JOBS:
        result = run_model(tag, labels, state, client_py, server_py, vllm_cmd)
        if result == "stopped":
            t55.log("这一步停下了（原因见上面）。处理好以后再运行同一条命令就接着跑，已成功的会跳过。")
            return 1
        if result == "infeasible":
            state["stopped"] = f"{tag} infeasible"
            t55.save_json(wpath("state.json"), state)
            t55.log(f"按计划：{t62.repo_of(tag)} 不可行，这一组停在这里（记录已保存）。")
            break
    for line in t59.summary():
        t55.log(line)
    t55.log(f"结果已打包：{pack()}。在左侧文件栏右键这个文件 → 下载。")
    return 0


# ─── 抽取（在 client 环境里跑） ────────────────────────────────────────

def fingerprint(label: str, tag: str, docs_path: str, server: dict, t8, conc: int) -> dict:
    import openai
    import pydantic_ai
    return {"label": label, "runner_version": RUNNER_VERSION, "arm": ARM, "model_name": t55.MODELS[tag]["repo"], "model_tag": tag,
            "model_files_sha256": t55.manifest_digest(tag), "endpoint": "vllm 127.0.0.1",
            "server": {"vllm": server["vllm"], "args": server["args"], "gpu": server["gpu"]},
            "prompt_variant": "goemotions_evid_v1 (T64)",
            "prompt_sha256": hashlib.sha256(t59.prompt_lf(EVID_PROMPT).encode("utf-8")).hexdigest(),
            "output": "emotions with verbatim evidence (28 GoEmotions categories)",
            "evidence_check": "verbatim after lowercasing, collapsing whitespace, straightening quotes and stripping end punctuation; "
                              "neutral exempt",
            "request": {"temperature": t8.TEMPERATURE, "extra_body": t55.EXTRA_BODY, "tool_choice": "auto",
                        "output": "tool final_result", "validation_retries": t8.VALIDATION_RETRIES,
                        "timeout_seconds": t55.TIMEOUT_SECONDS, "concurrency": conc},
            "versions": {"pydantic_ai": pydantic_ai.__version__, "openai": openai.__version__},
            "docs": docs_path, "docs_sha256": t55.sha256_file(docs_path)}


async def client_run(a) -> int:
    t8 = t55.t8_helpers()
    t55.WORK = a.work
    server = t55.load_json(a.server_info)
    docs_path = os.path.join(a.work, "data", "goemotions_sample.jsonl")
    docs = [json.loads(l) for l in io.open(docs_path, encoding="utf-8") if l.strip()]
    out = os.path.join(a.runs_dir, f"{a.label}.jsonl")
    todo = t55.select_docs(docs, t55.attempts(out), a.pass_no)
    fp = fingerprint(a.label, a.tag, docs_path, server, t8, a.concurrency)
    meta = os.path.join(a.runs_dir, f"{a.label}.meta.json")
    if os.path.exists(meta):
        diff = t8.config_diff(t55.load_json(meta), fp)
        if diff:
            raise SystemExit(f"{a.label} 已有结果，但配置变了：{diff}。不要混在一起。")
    else:
        t55.save_json(meta, {**fp, "started_at": t8.now()})
    os.makedirs(os.path.join(a.runs_dir, "_sessions"), exist_ok=True)
    with io.open(os.path.join(a.runs_dir, "_sessions", f"{a.label}.sessions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"started_at": t8.now(), "runner_version": RUNNER_VERSION, "concurrency": a.concurrency,
                            "pass": a.pass_no, "todo": len(todo)}) + "\n")
    if not todo:
        return 0
    raw_log = t8.RawLog(os.path.join(a.runs_dir, "_raw", a.label))
    agent = make_agent(t55.qwen_model(t55.MODELS[a.tag]["repo"], raw_log=raw_log), t8)
    print(f"{t55.MODELS[a.tag]['repo']} · 第 {ARM} 组 · 第 {a.pass_no} 遍 {len(todo)} 份 → {a.label}.jsonl · 并发 {a.concurrency}", flush=True)
    stats = await t59.run_docs_rows(agent, todo, out, t8, row_of, concurrency=a.concurrency)
    print("完成：", stats, flush=True)
    return 0


# ─── 打包上传文件、收回结果 ───────────────────────────────────────────

BUNDLE_FILES = ["scripts/paths.py", "scripts/t43_english.py", "scripts/t8_run_legacy.py", "scripts/t55_qwen_pair.py",
                "scripts/t59_modelscope.py", "scripts/t62_modelscope.py", "scripts/t64_modelscope.py",
                "prompts/english_skills_v1.md", "prompts/goemotions_v1.md", "prompts/goemotions_def_v1.md",
                "prompts/goemotions_evid_v1.md", "data/goemotions/goemotions_sample.jsonl"] + \
               [f"data/english/runs/_t55/{f}" for f in ("vllm_freeze.txt", "client_freeze.txt", "env_first.json")]

RUN_SH = r"""#!/bin/bash
# T64 · 魔搭上的第 F 组。用法：bash /mnt/workspace/run_t64.sh
# 解压 /mnt/workspace/t64_bundle.zip，在后台运行（关网页、电脑休眠都不影响）；已经在跑就什么都不做。
cd /mnt/workspace || exit 1
if pgrep -f "t64_modelscope.py --run" > /dev/null; then
  echo "第 F 组已经在后台跑了，不用再启动。看进度：tail -n 20 /mnt/workspace/t64_F.log"
  exit 0
fi
if [ ! -f /mnt/workspace/t64_bundle.zip ]; then
  echo "找不到 /mnt/workspace/t64_bundle.zip：先把它上传到左侧文件栏的根目录"
  exit 1
fi
PY=/usr/local/bin/python
[ -x "$PY" ] || PY="$(command -v python3)"
rm -rf /mnt/workspace/t64_bundle
"$PY" -c "import zipfile; zipfile.ZipFile('/mnt/workspace/t64_bundle.zip').extractall('/mnt/workspace/t64_bundle')" || exit 1
setsid nohup "$PY" -u /mnt/workspace/t64_bundle/paper/scripts/t64_modelscope.py --run >> /mnt/workspace/t64_F.log 2>&1 < /dev/null &
sleep 5
echo "第 F 组已在后台启动。看进度：tail -n 20 /mnt/workspace/t64_F.log"
tail -n 5 /mnt/workspace/t64_F.log
"""


def make_bundle(outdir: str) -> int:
    os.makedirs(outdir, exist_ok=True)
    manifest = {}
    zpath = os.path.join(outdir, "t64_bundle.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in BUNDLE_FILES:
            data = open(os.path.join(W, *rel.split("/")), "rb").read()
            if rel.endswith((".py", ".md")):
                data = data.replace(b"\r\n", b"\n")
            z.writestr(f"paper/{rel}", data)
            manifest[f"paper/{rel}"] = hashlib.sha256(data).hexdigest()
        for _v, fn, _size, _sha in t62.WHEELS.values():
            data = t62.wheel_bytes(fn)
            z.writestr(f"paper/data/wheels/{fn}", data)
            manifest[f"paper/data/wheels/{fn}"] = hashlib.sha256(data).hexdigest()
        z.writestr("MANIFEST.json", json.dumps({"runner_version": RUNNER_VERSION, "files": manifest}, indent=1))
    with io.open(os.path.join(outdir, "run_t64.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write(RUN_SH)
    print(f"已写出 {zpath}（{os.path.getsize(zpath) / 1e6:.1f} MB）和 run_t64.sh")
    return 0


def import_results(zpath: str, root: str | None = None) -> int:
    """运行 → data/goemotions/runs/，记录 → data/goemotions/_t64_F/。已有同名文件时只接受内容完全相同的，不覆盖。"""
    root = root or GE_DIR
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        if any(n.startswith("/") or ".." in n.split("/") for n in names):
            raise SystemExit("压缩包里有不安全的路径")
        if json.loads(z.read("records/state.json")).get("arm") != ARM:
            raise SystemExit("不是 T64 第 F 组的结果")
        plan = []
        for n in names:
            if n.endswith("/"):
                continue
            head, _, rest = n.partition("/")
            base = {"runs": os.path.join(root, "runs"), "records": os.path.join(root, "_t64_F")}.get(head)
            if base is None:
                continue
            target = os.path.join(base, *rest.split("/"))
            data = z.read(n)
            if os.path.exists(target) and open(target, "rb").read() != data:
                raise SystemExit(f"{target} 已存在且内容不同：先看清楚再处理，不覆盖")
            plan.append((target, data))
    for target, data in plan:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(data)
    print(f"第 {ARM} 组：已放好 {len(plan)} 个文件")
    return 0


# ─── 自检（离线） ───────────────────────────────────────────────────

def _reply(content: dict):
    import httpx
    return httpx.Response(200, json={"id": "x", "object": "chat.completion", "created": 0, "model": "m", "choices": [{
        "index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": None, "tool_calls": [{
            "id": "c1", "type": "function", "function": {"name": "final_result", "arguments": json.dumps(content)}}]}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})


async def self_test() -> int:
    import httpx
    t8h, t43 = t55.t8_helpers(), t55.load_t43()
    # 1. 提示词：只在锚点前多一段；哈希同计划
    v1, block = t59.prompt_lf(t59.GE_PROMPT), evid_block()
    assert v1.replace(ANCHOR, block + ANCHOR, 1) == t59.prompt_lf(EVID_PROMPT) and block.endswith("\n\n") and "evidence" in block
    assert hashlib.sha256(t59.prompt_lf(EVID_PROMPT).encode()).hexdigest() == EVID_PROMPT_SHA
    check_inputs()
    # 2. 引文核对
    text = "Thanks, this made my DAY!! I don’t get why [NAME] is so  mad"
    assert grounded("made my day", text) and grounded('"Made my day!!"', text) and grounded("I don't get why", text)
    assert grounded("so mad", text) and not grounded("so happy", text) and not grounded("  ...  ", text) and not grounded("", text)
    # 3. 请求体：除系统提示和工具的结构外，与 T59 A 组逐字相同；工具结构是 emotions[{label（28 类）, evidence}]
    seen = []

    def capture(content):
        def handler(request):
            seen.append(json.loads(request.content))
            return _reply(content)
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))
    agent = make_agent(t55.qwen_model("Qwen/Qwen3-8B", http_client=capture({"emotions": [{"label": "gratitude", "evidence": "Thanks"}]})), t8h)
    res = await agent.run(text)
    assert row_of(res) == {"labels": ["gratitude"], "evidence": [["gratitude", "Thanks"]]}
    a_agent = t59.make_agent("A", t55.qwen_model("Qwen/Qwen3-8B", http_client=capture({"labels": ["gratitude"]})), t8h, t43)
    await a_agent.run(text)
    mine, ref = seen[0], seen[1]
    strip = lambda r: {k: v for k, v in r.items() if k not in ("messages", "tools")}          # noqa: E731
    assert strip(mine) == strip(ref) and mine["messages"][1] == ref["messages"][1]
    assert mine["messages"][0] == {"role": "system", "content": t59.prompt_lf(EVID_PROMPT).strip()}
    params = mine["tools"][0]["function"]["parameters"]
    item = params["properties"]["emotions"]["items"]
    assert tuple(item["properties"]["label"]["enum"]) == t59.GE_LABELS and item["properties"]["evidence"]["type"] == "string"
    assert mine["tools"][0]["function"]["name"] == "final_result" and "$defs" not in json.dumps(mine["tools"])
    # 4. 校验失败就请模型重来；一直引不出就这一条失败；neutral 不用引
    script = {"retry": [{"emotions": [{"label": "joy", "evidence": "so happy"}]}, {"emotions": [{"label": "joy", "evidence": "made my day"}]}],
              "never": [{"emotions": [{"label": "anger", "evidence": "furious"}]}] * 5,
              "neutral": [{"emotions": [{"label": "neutral", "evidence": ""}]}],
              "dup": [{"emotions": [{"label": "joy", "evidence": "made my"}, {"label": "joy", "evidence": "my DAY"}]}]}
    asked = {}

    def scripted(request):
        body = json.loads(request.content)
        user = next(m["content"] for m in body["messages"] if m["role"] == "user")
        key = user.split("|")[0]
        asked[key] = asked.get(key, 0) + 1
        return _reply(script[key][min(asked[key], len(script[key])) - 1])
    tmp = tempfile.mkdtemp(prefix="t64_selftest_")
    try:
        agent = make_agent(t55.qwen_model("Qwen/Qwen3-8B", http_client=httpx.AsyncClient(transport=httpx.MockTransport(scripted))), t8h)
        docs = [{"record_id": k, "text": f"{k}|{text}"} for k in script]
        out = os.path.join(tmp, "x.jsonl")
        stats = await t59.run_docs_rows(agent, docs, out, t8h, row_of, concurrency=2)
        rows = {r["record_id"]: r for r in (json.loads(l) for l in io.open(out, encoding="utf-8"))}
        assert rows["retry"]["status"] == "succeeded" and rows["retry"]["labels"] == ["joy"] and asked["retry"] == 2, rows["retry"]
        assert rows["never"]["status"] == "failed" and asked["never"] == 1 + t8h.VALIDATION_RETRIES, (rows["never"], asked)
        assert rows["neutral"]["labels"] == ["neutral"] and rows["dup"]["labels"] == ["joy"] and len(rows["dup"]["evidence"]) == 2
        assert stats["succeeded"] == 3 and stats["failed"] == 1, stats
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # 5. 运行清单：不和已有的运行重名
    labels = [l for _, ls in JOBS for _, l in ls]
    old = set(os.listdir(os.path.join(GE_DIR, "runs")))
    assert labels == ["ge_qwen3_8b_evid_r1", "ge_qwen25_7b_evid_r1"] and not any(f"{l}.jsonl" in old for l in labels)
    assert CONCURRENCY == 32 and "/mnt/workspace/t62_E" in t62.MODEL_ROOTS and "/mnt/workspace/t64_F" in t62.MODEL_ROOTS
    assert t62.ladder_for(ARM, "qwen3_8b", {}) == [(12288, "bfloat16", []), (8192, "bfloat16", [])], "起服务同 T59 A 组"
    flow_test()
    bundle_test()
    print("自检通过：提示只在锚点前多一段；引文核对（大小写、空白、弯引号、首尾标点）；请求除系统提示和工具结构外与 T59 A 组相同；"
          "引不出原话就请模型重来、一直不行这一条失败、neutral 不用引；编排（两个模型、两次机会、接着跑、跑完不再起服务）；打包与收回")
    return 0


def flow_test() -> None:
    g = globals()
    saved = {k: g[k] for k in ("client_step", "other_arm_running")}
    t62_saved = {"start_server": t62.start_server, "ensure_envs": t62.ensure_envs}
    t55_saved = {k: getattr(t55, k) for k in ("gpu_info", "env_guard", "stop_server", "WORK", "log")}
    t59_saved = {k: getattr(t59, k) for k in ("ensure_venv", "server_python")}
    calls = {"stop_once": True, "starts": 0}
    work_root = tempfile.mkdtemp(prefix="t64_flow_")

    def fake_client(client_py, tag, data, label, pass_no):
        out = wpath("runs", f"{label}.jsonl")
        todo = t55.select_docs(t59.load_docs(data), t55.attempts(out), pass_no)
        for sub, name in (("_sessions", f"{label}.sessions.jsonl"), (os.path.join("_raw", label), "000001.json")):
            os.makedirs(wpath("runs", sub), exist_ok=True)
            with io.open(wpath("runs", sub, name), "a", encoding="utf-8") as f:
                f.write("{}\n")
        with io.open(out, "a", encoding="utf-8") as f:
            for i, d in enumerate(todo):
                if calls["stop_once"] and label == "ge_qwen3_8b_evid_r1" and i == 50:
                    calls["stop_once"] = False
                    return 1
                fail = pass_no == 1 and i % 41 == 0
                f.write(json.dumps({"record_id": d["record_id"], "status": "failed" if fail else "succeeded",
                                    "labels": [] if fail else ["joy"], "evidence": [] if fail else [["joy", "x"]]}) + "\n")
        return 0

    def fake_start(arm, tag, vllm_cmd, server_py, state):
        assert arm == ARM
        calls["starts"] += 1
        state.setdefault(f"rung_{tag}", [12288, "bfloat16", []])
        t55.save_json(wpath(f"server_info_{tag}.json"), {"vllm": t55.VLLM_VERSION, "args": [], "gpu": "NVIDIA A10"})
        return object(), None
    try:
        g.update(client_step=fake_client, other_arm_running=lambda: [])
        t62.start_server = fake_start
        t62.ensure_envs = lambda: ("py", ["pip"], "py", "vllm", ["pip"])
        t55.gpu_info = lambda: {"name": "NVIDIA A10", "driver": "1", "memory": "23028 MiB", "used_mib": 0, "count": 1}
        t55.env_guard = lambda *a: {}
        t55.stop_server = lambda proc: None
        t55.log = lambda msg: None
        t59.ensure_venv = lambda name, pins: ("py", ["pip"])
        t59.server_python = lambda: ("py", "vllm", ["pip"])
        os.environ["T64_RESULTS_DIR"] = work_root
        os.environ["T64_WORK"] = os.path.join(work_root, "F")
        assert run_arm() == 1 and not calls["stop_once"], "应在 ge_qwen3_8b_evid_r1 中途停下"
        assert run_arm() == 0
        for _tag, labels in JOBS:
            for data, label in labels:
                att = t55.attempts(wpath("runs", f"{label}.jsonl"))
                assert t55.label_complete(t59.load_docs(data), att) and len(att) == 10_000, label
                assert all(v in (["succeeded"], ["failed", "succeeded"]) for v in att.values()), label
        n = calls["starts"]
        assert run_arm() == 0 and calls["starts"] == n, "全跑完再运行，不应再起服务"
        st = t55.load_json(wpath("state.json"))
        assert st["arm"] == ARM and "stopped" not in st and set(st) >= {"rung_qwen3_8b", "rung_qwen25_7b"}, st
        root = os.path.join(work_root, "local_ge")
        import_results(results_zip(), root)
        import_results(results_zip(), root)                         # 同样的内容再放一次：不报错
        for p in ("runs/ge_qwen3_8b_evid_r1.jsonl", "runs/ge_qwen25_7b_evid_r1.jsonl", "runs/_sessions/ge_qwen25_7b_evid_r1.sessions.jsonl",
                  "runs/_raw/ge_qwen3_8b_evid_r1/000001.json", "_t64_F/state.json"):
            assert os.path.exists(os.path.join(root, *p.split("/"))), p
    finally:
        g.update(saved)
        t62.start_server, t62.ensure_envs = t62_saved["start_server"], t62_saved["ensure_envs"]
        for k, v in t55_saved.items():
            setattr(t55, k, v)
        for k, v in t59_saved.items():
            setattr(t59, k, v)
        for k in ("T64_WORK", "T64_RESULTS_DIR"):
            os.environ.pop(k, None)
        shutil.rmtree(work_root, ignore_errors=True)


def bundle_test() -> None:
    bdir = tempfile.mkdtemp(prefix="t64_bundle_")
    saved = t62.wheel_bytes
    try:
        t62.wheel_bytes = lambda fn: b"wheel:" + fn.encode()          # 不联网：只测打包
        make_bundle(bdir)
        with zipfile.ZipFile(os.path.join(bdir, "t64_bundle.zip")) as z:
            names = set(z.namelist())
            wheels = {f"paper/data/wheels/{v[1]}" for v in t62.WHEELS.values()}
            assert {f"paper/{r}" for r in BUNDLE_FILES} | wheels | {"MANIFEST.json"} == names, names
            assert hashlib.sha256(z.read("paper/prompts/goemotions_evid_v1.md")).hexdigest() == EVID_PROMPT_SHA
            assert hashlib.sha256(z.read("paper/data/goemotions/goemotions_sample.jsonl")).hexdigest() == t62.GE_SAMPLE_SHA
            assert b"\r\n" not in z.read("paper/scripts/t64_modelscope.py")
        sh = open(os.path.join(bdir, "run_t64.sh"), "rb").read()
        assert b"\r\n" not in sh and b"t64_modelscope.py --run" in sh and sh.startswith(b"#!/bin/bash")
    finally:
        t62.wheel_bytes = saved
        shutil.rmtree(bdir, ignore_errors=True)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--self-test", action="store_true")
    p.add_argument("--make-bundle", metavar="DIR")
    p.add_argument("--import-results", metavar="ZIP")
    p.add_argument("--run", action="store_true", help="在魔搭实例里跑第 F 组（可重复运行，接着跑）")
    p.add_argument("--pack", action="store_true", help="把现有的结果打包（不跑）")
    p.add_argument("--client", action="store_true", help="（编排内部用）跑一个 label 的一遍")
    p.add_argument("--tag", choices=("qwen3_8b", "qwen25_7b"))
    p.add_argument("--label")
    p.add_argument("--pass", dest="pass_no", type=int, choices=(1, 2), default=1)
    p.add_argument("--runs-dir")
    p.add_argument("--server-info")
    p.add_argument("--concurrency", type=int, default=CONCURRENCY)
    p.add_argument("--work")
    a = p.parse_args()
    if a.self_test:
        return asyncio.run(self_test())
    if a.make_bundle:
        return make_bundle(a.make_bundle)
    if a.import_results:
        return import_results(a.import_results)
    if a.pack:
        set_work()
        print(pack())
        return 0
    if a.run:
        return run_arm()
    if a.client:
        if not (a.tag and a.label and a.server_info and a.runs_dir and a.work):
            raise SystemExit("--client 需要 --tag --label --server-info --runs-dir --work")
        return asyncio.run(client_run(a))
    p.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
