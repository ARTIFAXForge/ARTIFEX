# -*- coding: utf-8 -*-
"""T61 改动 1、T62、T63 · 魔搭上的三组：C2 Qwen3.5-9B 正式运行，D 量化（Qwen3-8B → 官方 4 位 AWQ），E GoEmotions 补定义臂

计划：artifacts/t61_qwen35_exploratory_plan.md 的改动 1（C2）、t62_quantization_plan.md（D）、t63_goemotions_definition_plan.md（E）。
环境（照 T55 记下的包版本装）、模型下载与逐个文件核对、vLLM 的起停与设置、客户端（pydantic-ai，同 t43、T55）、出错处理、
每条两次机会、GoEmotions 的输出类型都沿用 t59_modelscope.py 和 t55_qwen_pair.py：导入它们，函数原样用。这里只加：
  C2  英文三份数据，Qwen3.5-9B，设置同 T61（--max-num-seqs 16，显存三档）；不试跑（T61 已试跑）；可以分几次开机跑完，
      按记录到的运行时长累计超过 20 小时还没完就停
  D   Qwen/Qwen3-8B-AWQ（魔搭官方仓库）：文件清单在实例里从魔搭接口取，下载后逐个核对，清单随结果收回；
      精度先 bf16，vLLM 不接受时改 float16，再不行 8192 长度；GoEmotions 先试跑（同 T59 A 组），读两遍，NYC 读一遍
  E   GoEmotions，提示词 prompts/goemotions_def_v1.md（goemotions_v1 在最后一句前多一段区分规则）；Qwen3-8B、Qwen2.5-7B 各读一遍
GoEmotions 用 T59 抽好的 10,000 条（随包上传，sha256 与 T59 记的一致才跑）。每组一个工作目录 /mnt/workspace/t62_<组>，
可以在不同的号上同时跑；同一个实例一次只跑一组。中途被关机，再运行同一条命令就接着跑（已成功的跳过）。
这个号上以前（T55、T59）下好、核对过的权重直接用。

用法：
  本机/云端  python scripts/t62_modelscope.py --self-test
            python scripts/t62_modelscope.py --make-bundle <目录>      生成 t62_bundle.zip 和 run_t62.sh
            python scripts/t62_modelscope.py --import-results <zip>    把云上打包的结果放进 data/
  魔搭实例   bash /mnt/workspace/run_t62.sh D        （后台跑，日志 /mnt/workspace/t62_D.log；E、C2 同理）
编排这一层只用标准库；抽取在单独的 client 环境里（同 T59）。

1.1.0（2026-11-03 夜，只改装环境）：C2 第一次开机时，魔搭默认源给的 quack-kernels 0.6.5 安装包和官方校验值对不上，
pip 拒绝安装；改用官方 PyPI 又读超时。所以：
  - 随包带上 PyPI 官方的那个安装包（大小、sha256 核对，和 pip 期望的官方值一致），版本清单里这一行改成用它；
  - 默认源装不上时依次改用清华、腾讯镜像，最后才是官方 PyPI；pip 的超时放宽到 180 秒、重试 10 次；
  - 记录和核对环境时，这个包照旧写成「名字==版本」。
包的版本与 T55 记下的完全相同；抽取、设置、运行名都不变。
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import io
import json
import os
import re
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
GE_DIR = os.path.join(W, "data", "goemotions")
RUNNER_VERSION = "t62-modelscope/1.1.0"


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(SCRIPTS, file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t59 = _load("t59_modelscope", "t59_modelscope.py")
t55 = t59.t55                                       # 同一个模块对象：t59 的函数通过它的 WORK 找目录

# ─── 计划里写定的设置 ───────────────────────────────────────────────
ARMS = ("C2", "D", "E")
EN_DATA = t59.EN_DATA
AWQ_TAG, AWQ_REPO = "qwen3_8b_awq", "Qwen/Qwen3-8B-AWQ"
AWQ_FILES_URL = "https://modelscope.cn/api/v1/models/{repo}/repo/files?Revision=master&Recursive=true"
GE_SAMPLE = os.path.join(GE_DIR, "goemotions_sample.jsonl")
GE_SAMPLE_SHA = "d1a094320c5f702b31e1430fe877ce9a3bfb27703df717929100810158066635"      # T59 A 组记的
GE_PROMPT_SHA = "8c2d55ab00044088cc20b42fc0c640e7d8a24be3fbb8023a2a7ad832c39273fd"      # T59 各轮配置里记的
GE_DEF_PROMPT = os.path.join(W, "prompts", "goemotions_def_v1.md")
GE_DEF_PROMPT_SHA = "658555d232ff2a082741af3446076c7286df416bcb314440da5604e8535280c2"
GE_DEF_ANCHOR = "Return the result with the final_result tool."
GE_DEF_TARGETS = ("approval", "disapproval", "annoyance", "disappointment", "disgust", "desire", "caring", "excitement",
                  "realization")
C2_CAP_H = 20.0
CONCURRENCY = {"ge": 32, "en": 16}                 # GoEmotions 同 T59 A 组，英文同 T55
# 每组：(模型, [(数据, label)], 试跑 (数据, 份数, 第一遍至少成功几份) 或 None)
JOBS = {
    "C2": [("qwen35_9b", [(d, f"{d}_qwen35_9b_r1") for d in EN_DATA] + [("nyc", "nyc_qwen35_9b_r2")], None)],
    "D": [(AWQ_TAG, [("ge", "ge_qwen3_8b_awq_r1"), ("ge", "ge_qwen3_8b_awq_r2"), ("nyc", "nyc_qwen3_8b_awq_r1")], ("ge", 64, 60))],
    "E": [("qwen3_8b", [("ge", "ge_qwen3_8b_def_r1")], None), ("qwen25_7b", [("ge", "ge_qwen25_7b_def_r1")], None)],
}
MODEL_ROOTS = ["/mnt/workspace/qwen_pair", "/mnt/workspace/t59_A", "/mnt/workspace/t59_B", "/mnt/workspace/t59_C",
               "/mnt/workspace/t62_C2", "/mnt/workspace/t62_D", "/mnt/workspace/t62_E"]   # 这个号上以前下过权重的地方
DTYPE_RE = re.compile(r"bfloat16|bf16|dtype", re.IGNORECASE)
# 随包带的官方安装包：包名 → (版本, 文件名, 大小, sha256)。数字取自 PyPI 官方（https://pypi.org/pypi/quack-kernels/0.6.5/json）
WHEELS = {"quack-kernels": ("0.6.5", "quack_kernels-0.6.5-py3-none-any.whl", 729615,
                            "df1ddd31366c82eb9692fe087c671209189dcbde53c909c81a865d4ee66b158d")}
WHEEL_DIR = os.path.join(W, "data", "wheels")
MIRRORS = (None, "https://pypi.tuna.tsinghua.edu.cn/simple", "https://mirrors.cloud.tencent.com/pypi/simple", "https://pypi.org/simple")
PIP_TIMEOUT, PIP_RETRIES = "180", "10"


def set_work(arm: str) -> None:
    t55.WORK = os.environ.get("T62_WORK", f"/mnt/workspace/t62_{arm}")
    t55.VENVS = os.environ.get("T62_VENVS", "/root/t62_venvs")


def wpath(*p: str) -> str:
    return t55.wpath(*p)


def results_zip(arm: str) -> str:
    return os.path.join(os.environ.get("T62_RESULTS_DIR", "/mnt/workspace"), f"t62_{arm}_results.zip")


def concurrency(data: str) -> int:
    return CONCURRENCY["ge" if data == "ge" else "en"]


def repo_of(tag: str) -> str:
    """日志里用的模型名（4 位权重的清单还没登记时也能用）。"""
    return t55.MODELS[tag]["repo"] if tag in t55.MODELS else AWQ_REPO if tag == AWQ_TAG else tag


# ─── 提示词 ───────────────────────────────────────────────────────────

def def_block() -> str:
    """E 组的提示词比 goemotions_v1 多出的那一段（锚点之前）。"""
    v1, dp = t59.prompt_lf(t59.GE_PROMPT), t59.prompt_lf(GE_DEF_PROMPT)
    if v1.count(GE_DEF_ANCHOR) != 1 or dp.count(GE_DEF_ANCHOR) != 1:
        raise SystemExit("GoEmotions 提示词里找不到锚点（要只出现一次）")
    head, tail = v1.split(GE_DEF_ANCHOR)
    if not (dp.startswith(head) and dp.endswith(GE_DEF_ANCHOR + tail)):
        raise SystemExit("goemotions_def_v1.md 不是 goemotions_v1.md 在锚点前多一段")
    return dp[len(head): len(dp) - len(GE_DEF_ANCHOR + tail)]


def instructions_of(arm: str, data: str, t43) -> str:
    if data == "ge":
        return t59.prompt_lf(GE_DEF_PROMPT if arm == "E" else t59.GE_PROMPT)
    return t43.prompt_text()


def make_agent(arm: str, data: str, model, t8, t43):
    if data != "ge":
        return t43.make_agent(model, t8)                        # 英文：同 T55、T61
    from pydantic_ai import Agent
    return Agent(model, output_type=t59.emotion_type(), instructions=instructions_of(arm, data, t43),
                 retries=t8.VALIDATION_RETRIES, model_settings={"temperature": t8.TEMPERATURE})    # 同 T59 A 组


def variant_of(arm: str, data: str) -> str:
    if data == "ge":
        return "goemotions_def_v1 (T63)" if arm == "E" else "goemotions_v1"
    return "english_skills_v1"


# ─── D 组的 4 位权重：文件清单在实例里取 ────────────────────────────────

def manifest_path() -> str:
    return wpath(f"model_manifest_{AWQ_TAG}.json")


def fetch_manifest(repo: str, opener=urllib.request.urlopen) -> dict:
    """魔搭接口给的文件清单（路径、大小、sha256）。没有这个仓库或没有权重文件就停下（按计划不换别的版本）。"""
    url = AWQ_FILES_URL.format(repo=repo)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with opener(req, timeout=60) as r:
            body = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError) as error:
        raise SystemExit(f"取不到魔搭上 {repo} 的文件清单（{error}）：网络好了再运行同一条命令；一直这样就停下告诉我") from None
    files = ((body or {}).get("Data") or {}).get("Files") or []
    blobs = [f for f in files if f.get("Type", "blob") == "blob" and f.get("Path")]
    ok = {f["Path"]: [int(f["Size"]), f["Sha256"]] for f in blobs if f.get("Sha256") and f.get("Size") is not None}
    if not any(p.endswith(".safetensors") for p in ok) or "config.json" not in ok:
        raise SystemExit(f"魔搭上找不到 {repo} 的权重（接口返回 {(body or {}).get('Code')} {(body or {}).get('Message')}）："
                         "按计划这一组停下，不换别的量化版本")
    return {"repo": repo, "revision": "master", "url": url, "fetched_at": t55.stamp(), "files": ok,
            "without_sha256": sorted(f["Path"] for f in blobs if f["Path"] not in ok)}


def register_awq(fetch: bool = False, opener=urllib.request.urlopen) -> None:
    """把 4 位权重的清单登记进 t55.MODELS（只在这个进程里），之后下载、核对、起服务、记配置都走 t55 原来的函数。"""
    man = t55.load_json(manifest_path())
    if man is None:
        if not fetch:
            raise SystemExit("还没有 4 位权重的文件清单")
        man = fetch_manifest(AWQ_REPO, opener)
        t55.save_json(manifest_path(), man)
        t55.log(f"{AWQ_REPO} 的文件清单：{len(man['files'])} 个文件，"
                f"{sum(s for s, _ in man['files'].values()) / 1e9:.1f} GB（已记下，随结果收回）")
    t55.MODELS[AWQ_TAG] = {"repo": man["repo"], "parser": "hermes", "lm_only": False,
                           "files": {p: (int(s), h) for p, (s, h) in man["files"].items()}}


def ensure_model(tag: str) -> str:
    """这个号上以前下好的权重（T55、T59 的目录）直接用：逐个文件再核对一遍；都没有就下载到这一组的工作目录。"""
    if tag == AWQ_TAG:
        register_awq(fetch=True)
    files = t55.MODELS[tag]["files"]
    for root in [r for r in MODEL_ROOTS if r != t55.WORK]:
        d = os.path.join(root, "models", tag)
        if os.path.isdir(d) and all(os.path.exists(os.path.join(d, p)) and os.path.getsize(os.path.join(d, p)) == s
                                    for p, (s, _) in files.items()):
            saved = t55.WORK
            t55.WORK = root
            try:
                return t55.ensure_model(tag)
            finally:
                t55.WORK = saved
    return t55.ensure_model(tag)


# ─── 装环境（1.1.0） ───────────────────────────────────────────────

def canon(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def wheel_for(pkg: str) -> str | None:
    return next((p for p in WHEELS if canon(p) == canon(pkg)), None)


def fix_lock(src: str | None = None, dst: str | None = None, wheel_dir: str | None = None) -> list:
    """按 T55 记下的版本清单写这一组的 vllm_freeze.txt；WHEELS 里的包改成用随包带的官方安装包（先核对大小和 sha256）。"""
    src = src or os.path.join(t59.T55_RECORDS, "vllm_freeze.txt")
    dst, wheel_dir = dst or wpath("vllm_freeze.txt"), wheel_dir or WHEEL_DIR
    out, used = [], []
    for line in io.open(src, encoding="utf-8").read().split():
        pkg, sep, ver = line.partition("==")
        hit = wheel_for(pkg) if sep else None
        if hit:
            v, fn, size, sha = WHEELS[hit]
            if ver != v:
                raise SystemExit(f"T55 记下的 {pkg} 是 {ver}，随包带的是 {v}：先停下")
            path = os.path.abspath(os.path.join(wheel_dir, fn))
            if not (os.path.exists(path) and os.path.getsize(path) == size and t55.sha256_file(path) == sha):
                raise SystemExit(f"随包带的 {fn} 不在，或大小、sha256 和 PyPI 官方记的不一致：先停下")
            line = f"{pkg} @ file://{path}"
            used.append(fn)
        out.append(line)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with io.open(dst, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    return used


_FREEZE = t55.freeze


def freeze_normalized(pip: list) -> list:
    """pip freeze 把随包安装的包写成「名字 @ file://…」：记录、核对环境时写回「名字==版本」（版本同 T55，文件核对过 sha256）。"""
    out = []
    for line in _FREEZE(pip):
        hit = wheel_for(line.split(" @ ", 1)[0].strip()) if " @ " in line else None
        out.append(f"{hit}=={WHEELS[hit][0]}" if hit else line)
    return sorted(out)


t55.freeze = freeze_normalized                       # t55.env_guard 记录、核对时用它


def ensure_venv_chain(name: str, pins: list, impl=None) -> tuple:
    """t55.ensure_venv：默认源装不上，依次改用清华、腾讯镜像，最后官方 PyPI；用完还原 PIP_INDEX_URL。"""
    impl = impl or t55.ensure_venv
    saved, errors = os.environ.get("PIP_INDEX_URL"), []

    def restore():
        if saved is None:
            os.environ.pop("PIP_INDEX_URL", None)
        else:
            os.environ["PIP_INDEX_URL"] = saved
    try:
        for url in MIRRORS:
            restore()
            if url:
                os.environ["PIP_INDEX_URL"] = url
                t55.log(f"{name} 环境：改用 {url} 再装一次")
            try:
                return impl(name, pins)
            except SystemExit as error:
                errors.append(f"{url or '默认源'}：{str(error)[-400:]}")
                t55.log(f"{name} 环境在{url or '默认源'}上没装成")
        raise SystemExit(f"{name} 环境在默认源、清华镜像、腾讯镜像和官方 PyPI 上都没装成：\n" + "\n".join(errors))
    finally:
        restore()


def server_python_chain() -> tuple:
    """t55.server_python；它装 vLLM 环境时用上面的退路。"""
    original = t55.ensure_venv
    t55.ensure_venv = lambda name, pins: ensure_venv_chain(name, pins, original)
    try:
        return t55.server_python()
    finally:
        t55.ensure_venv = original


def ensure_envs() -> tuple:
    """两个环境，版本同 T55 记下的。返回 (client python, client pip, server python, vllm 命令, server pip)。"""
    os.environ.setdefault("PIP_DEFAULT_TIMEOUT", PIP_TIMEOUT)
    os.environ.setdefault("PIP_RETRIES", PIP_RETRIES)
    t59.seed_locks()
    used = fix_lock()
    if used:
        t55.log(f"版本清单里 {', '.join(used)} 改用随包带的官方安装包（大小、sha256 已核对）")
    client_py, client_pip = ensure_venv_chain("client59", t59.CLIENT_PINS)
    server_py, vllm_cmd, server_pip = server_python_chain()
    return client_py, client_pip, server_py, vllm_cmd, server_pip


def wheel_bytes(fn: str) -> bytes:
    """打包用：随包带的安装包。先找 T62_WHEEL_CACHE（默认系统临时目录下的 t62_wheels），没有就从 PyPI 官方下载；大小、sha256 都要对。"""
    pkg = next(p for p, v in WHEELS.items() if v[1] == fn)
    ver, _, size, sha = WHEELS[pkg]
    cache = os.environ.get("T62_WHEEL_CACHE", os.path.join(tempfile.gettempdir(), "t62_wheels"))
    path = os.path.join(cache, fn)
    if not (os.path.exists(path) and os.path.getsize(path) == size and t55.sha256_file(path) == sha):
        with urllib.request.urlopen(f"https://pypi.org/pypi/{pkg}/{ver}/json", timeout=60) as r:
            url = next(u["url"] for u in json.loads(r.read())["urls"] if u["filename"] == fn)
        os.makedirs(cache, exist_ok=True)
        with urllib.request.urlopen(url, timeout=300) as r, open(path + ".part", "wb") as f:
            shutil.copyfileobj(r, f)
        os.replace(path + ".part", path)
    data = open(path, "rb").read()
    if len(data) != size or hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit(f"{fn} 的大小或 sha256 和 PyPI 官方记的不一致，先停下")
    return data


# ─── 编排（实例里跑；只用标准库） ─────────────────────────────────────

def ladder_for(arm: str, tag: str, state: dict) -> list:
    """起服务依次试的 (max-model-len, 精度, 额外开关)。一档起来以后，这个模型一直用这一档。"""
    key = f"rung_{tag}"
    if key in state:
        n, dtype, extra = state[key]
        return [(n, dtype, list(extra))]
    if arm == "C2":
        return [(n, "bfloat16", list(x)) for n, x in t59.C_LADDER]                     # 同 T61
    if tag == AWQ_TAG:
        return [(t55.MAX_MODEL_LEN, "bfloat16", []), (t55.MAX_MODEL_LEN, "float16", []), (t55.MAX_MODEL_LEN_FALLBACK, "float16", [])]
    return [(t55.MAX_MODEL_LEN, "bfloat16", []), (t55.MAX_MODEL_LEN_FALLBACK, "bfloat16", [])]   # 同 T59 A 组


def build_args(arm: str, tag: str, model_dir: str, max_len: int, dtype: str, extra: list, flags: set) -> list:
    args = t55.server_args(tag, model_dir, max_len, flags)
    args[args.index("--dtype") + 1] = dtype
    return args + (list(t59.C_EXTRA) if arm == "C2" else []) + list(extra)


def next_rung(tag: str, reason: str, log_text: str) -> bool:
    """这一档起不来时要不要试下一档：显存不够都试；4 位权重报的是精度问题也试；其余（要修的错、不支持）停下。"""
    if reason == "memory":
        return True
    return tag == AWQ_TAG and reason == "error" and bool(DTYPE_RE.search(log_text))


def start_server(arm: str, tag: str, vllm_cmd: str, server_py: str, state: dict):
    """返回 (进程, 失败原因)：memory / unsupported / error。"""
    model_dir = ensure_model(tag)
    flags = t55.cli_flags(vllm_cmd, server_py)
    env, removed = t55.vllm_env()
    if removed:
        t55.log(f"vLLM 不继承镜像预设的 {', '.join(removed)}（服务设置只由开关决定）")
    reason = "error"
    for max_len, dtype, extra in ladder_for(arm, tag, state):
        t55.clean_gpu()
        args = build_args(arm, tag, model_dir, max_len, dtype, extra, flags)
        log_path = wpath("logs", f"vllm_{tag}_{time.strftime('%m%d_%H%M%S')}.log")
        t55.log(f"起 vLLM {t55.VLLM_VERSION}：{t55.MODELS[tag]['repo']}，max-model-len {max_len}，{dtype} {' '.join(extra)}"
                f"（日志 {log_path}；第一次要编译，约 5–15 分钟）")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        sink = io.open(log_path, "w", encoding="utf-8")
        proc = subprocess.Popen([vllm_cmd] + args, env=env, stdout=sink, stderr=subprocess.STDOUT)
        if t55.wait_ready(proc):
            state.setdefault(f"rung_{tag}", [max_len, dtype, list(extra)])
            info = {"vllm": t55.VLLM_VERSION, "args": [t55.MODELS[tag]["repo"] if a == model_dir else a for a in args],
                    "gpu": t55.gpu_info()["name"], "max_model_len": max_len, "dtype": dtype, "started_at": t55.stamp()}
            t55.save_json(wpath(f"server_info_{tag}.json"), info)
            t55.log("vLLM 已就绪：" + " ".join(info["args"]))
            return proc, None
        t55.stop_server(proc)
        sink.close()
        text = io.open(log_path, encoding="utf-8", errors="replace").read()[-8000:]
        reason = "unsupported" if t55.UNSUPPORTED_RE.search(text) else "memory" if t55.MEMORY_RE.search(text) else "error"
        t55.log(f"vLLM 没起来（max-model-len {max_len}，{dtype} {' '.join(extra)}，判为 {reason}）。日志最后一段：\n{text[-2500:]}")
        if not next_rung(tag, reason, text):
            break
    return None, reason


def client_step(arm: str, client_py: str, tag: str, data: str, label: str, pass_no: int, limit: int | None = None) -> int:
    cmd = [client_py, "-u", os.path.abspath(__file__), "--client", "--arm", arm, "--tag", tag, "--data", data, "--label", label,
           "--pass", str(pass_no), "--runs-dir", wpath("runs"), "--server-info", wpath(f"server_info_{tag}.json"),
           "--concurrency", str(concurrency(data)), "--work", t55.WORK] + (["--limit", str(limit)] if limit else [])
    return t55.stream_cmd(cmd, log_path=wpath("logs", "client.log"))


def run_model(arm: str, tag: str, labels: list, pilot, state: dict, client_py: str, server_py: str, vllm_cmd: str) -> str:
    """一个模型：起服务 →（有试跑的先试跑、判一次可行性，规则同 T59）→ 各 label 第一遍 → 第二遍。
    返回 done / infeasible / stopped / capped。"""
    decided = state.get("pilot", {}).get(tag)
    todo = [(d, l) for d, l in labels if not t55.label_complete(t59.load_docs(d), t55.attempts(wpath("runs", f"{l}.jsonl")))]
    if decided and not decided["feasible"]:
        return "infeasible"
    if (decided or not pilot) and not todo:
        return "done"
    if arm == "C2" and state.get("run_hours", 0.0) >= C2_CAP_H:
        return "capped"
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
            t55.log(f"试跑 {repo_of(tag)}：前 {n} 份读两遍")
            t0 = time.time()
            if client_step(arm, client_py, tag, data, f"pilot_{tag}_a", 1, n) != 0:
                return "stopped"
            sec_per_doc = (time.time() - t0) / max(len(t55.attempts(wpath("runs", f"pilot_{tag}_a.jsonl"))), 1)
            if client_step(arm, client_py, tag, data, f"pilot_{tag}_b", 1, n) != 0:
                return "stopped"
            stats = t59.pilot_stats(tag, data, n)
            n_docs = sum(len(t59.load_docs(d)) for d, _ in labels)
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
                n = len(t55.select_docs(t59.load_docs(data), t55.attempts(wpath("runs", f"{label}.jsonl")), pass_no))
                if not n:
                    continue
                if arm == "C2" and state.get("run_hours", 0.0) >= C2_CAP_H:
                    return "capped"
                t55.log(f"{label}：第 {pass_no} 遍，{n} 份")
                t0 = time.time()
                rc = client_step(arm, client_py, tag, data, label, pass_no)
                state["run_hours"] = round(state.get("run_hours", 0.0) + (time.time() - t0) / 3600, 4)
                t55.save_json(wpath("state.json"), state)
                if rc != 0:
                    return "stopped"
        return "done"
    finally:
        t55.stop_server(proc)


def check_inputs(arm: str) -> None:
    """上传的数据和提示词与库里逐字相同。"""
    datas = {d for _, labels, _ in JOBS[arm] for d, _ in labels}
    for data in datas - {"ge"}:
        if t55.sha256_file(os.path.join(EN, t55.DATA[data])) != t55.DOCS_SHA[data]:
            raise SystemExit(f"{t55.DATA[data]} 的 sha256 和 T55 记的不一致")
    if datas - {"ge"} and t55.sha256_file(os.path.join(W, "prompts", "english_skills_v1.md")) != t55.PROMPT_SHA:
        raise SystemExit("英文提示 v1 的 sha256 和 T55 记的不一致")
    if "ge" in datas:
        if t55.sha256_file(GE_SAMPLE) != GE_SAMPLE_SHA:
            raise SystemExit("goemotions_sample.jsonl 的 sha256 和 T59 记的不一致")
        if hashlib.sha256(t59.prompt_lf(t59.GE_PROMPT).encode("utf-8")).hexdigest() != GE_PROMPT_SHA:
            raise SystemExit("goemotions_v1.md 的 sha256 和 T59 记的不一致")
    if arm == "E":
        if hashlib.sha256(t59.prompt_lf(GE_DEF_PROMPT).encode("utf-8")).hexdigest() != GE_DEF_PROMPT_SHA:
            raise SystemExit("goemotions_def_v1.md 的 sha256 和计划里记的不一致")
        def_block()


def place_sample() -> None:
    """t59 的函数从工作目录读 GoEmotions 样本：把随包上传、核对过的那份放进去。"""
    dst = wpath("data", "goemotions_sample.jsonl")
    if not os.path.exists(dst) or t55.sha256_file(dst) != GE_SAMPLE_SHA:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(GE_SAMPLE, dst)


def other_arm_running(arm: str) -> list:
    """同一个实例上别的组（T55、T59、T62）是不是在跑：一张卡一次只跑一组。"""
    p = t55.run_cmd(["pgrep", "-af", "t59_modelscope.py --run --arm |t55_qwen_pair.py --notebook|t62_modelscope.py --run --arm "],
                    check=False, quiet=True)
    mine = {str(os.getpid()), str(os.getppid())}
    return [l for l in p.stdout.splitlines() if l.split()[0] not in mine and not l.endswith(f"t62_modelscope.py --run --arm {arm}")]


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
    return path


def run_arm(arm: str) -> int:
    set_work(arm)
    os.makedirs(wpath("runs"), exist_ok=True)
    t55.log(f"T62 第 {arm} 组（{RUNNER_VERSION}），工作目录 {t55.WORK}")
    busy = other_arm_running(arm)
    if busy:
        raise SystemExit("这个实例上已经在跑别的组，一张卡一次只跑一组：\n" + "\n".join(busy))
    check_inputs(arm)
    if any(d == "ge" for _, labels, _ in JOBS[arm] for d, _ in labels):
        place_sample()
    gpu = t55.gpu_info()
    t55.log(f"显卡：{gpu['name']}，{gpu['memory']}，驱动 {gpu['driver']}")
    t55_env = t55.load_json(os.path.join(t59.T55_RECORDS, "env_first.json"), {})
    if (t55_env.get("gpu"), t55_env.get("python")) != (gpu["name"], sys.version.split()[0]):
        t55.log(f"注意：显卡或 Python 与 T55 不同（T55：{t55_env.get('gpu')}、{t55_env.get('python')}；这次：{gpu['name']}、"
                f"{sys.version.split()[0]}），只记下")
    client_py, client_pip, server_py, vllm_cmd, server_pip = ensure_envs()
    t55.env_guard(gpu, server_pip, client_pip)
    with io.open(wpath("sessions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"started_at": t55.stamp(), "runner_version": RUNNER_VERSION, "arm": arm, "gpu": gpu}, ensure_ascii=False) + "\n")
    state = t55.load_json(wpath("state.json"), {})
    state["arm"] = arm
    state.pop("stopped", None)
    t55.save_json(wpath("state.json"), state)
    for tag, labels, pilot in JOBS[arm]:
        result = run_model(arm, tag, labels, pilot, state, client_py, server_py, vllm_cmd)
        if result == "stopped":
            t55.log("这一步停下了（原因见上面）。处理好以后再运行同一条命令就接着跑，已成功的会跳过。")
            return 1
        if result == "capped":
            state["stopped"] = f"{tag} capped at {C2_CAP_H:g} h"
            t55.save_json(wpath("state.json"), state)
            t55.log(f"按计划：累计运行已超过 {C2_CAP_H:g} 小时还没跑完，这一组停在这里（记录已保存）。")
            break
        if result == "infeasible":
            state["stopped"] = f"{tag} infeasible"
            t55.save_json(wpath("state.json"), state)
            t55.log(f"按计划：{repo_of(tag)} 不可行，这一组停在这里（记录已保存）。")
            break
    for line in t59.summary():
        t55.log(line)
    t55.log(f"结果已打包：{pack(arm)}。在左侧文件栏右键这个文件 → 下载。")
    return 0


# ─── 抽取（在 client 环境里跑） ────────────────────────────────────────

def fingerprint(arm: str, label: str, tag: str, data: str, docs_path: str, server: dict, t8, t43, conc: int) -> dict:
    import openai
    import pydantic_ai
    return {"label": label, "runner_version": RUNNER_VERSION, "arm": arm, "model_name": t55.MODELS[tag]["repo"], "model_tag": tag,
            "model_files_sha256": t55.manifest_digest(tag), "endpoint": "vllm 127.0.0.1",
            "server": {"vllm": server["vllm"], "args": server["args"], "gpu": server["gpu"]},
            "prompt_variant": variant_of(arm, data),
            "prompt_sha256": hashlib.sha256(instructions_of(arm, data, t43).encode("utf-8")).hexdigest(),
            "output": "labels (28 GoEmotions categories)" if data == "ge" else "skills (name, evidence)",
            "request": {"temperature": t8.TEMPERATURE, "extra_body": t55.EXTRA_BODY, "tool_choice": "auto",
                        "output": "tool final_result", "validation_retries": t8.VALIDATION_RETRIES,
                        "timeout_seconds": t55.TIMEOUT_SECONDS, "concurrency": conc},
            "versions": {"pydantic_ai": pydantic_ai.__version__, "openai": openai.__version__},
            "docs": docs_path, "docs_sha256": t55.sha256_file(docs_path)}


async def client_run(a) -> int:
    t8, t43 = t55.t8_helpers(), t55.load_t43()
    t55.WORK = a.work
    if a.tag == AWQ_TAG:
        register_awq()
    server = t55.load_json(a.server_info)
    if a.data == "ge":
        docs_path = os.path.join(a.work, "data", "goemotions_sample.jsonl")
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
    agent = make_agent(a.arm, a.data, t55.qwen_model(t55.MODELS[a.tag]["repo"], raw_log=raw_log), t8, t43)
    print(f"{t55.MODELS[a.tag]['repo']} · 第 {a.arm} 组 · 第 {a.pass_no} 遍 {len(todo)} 份 → {a.label}.jsonl · 并发 {a.concurrency}", flush=True)
    if a.data == "ge":
        stats = await t59.run_docs_rows(agent, todo, out, t8, lambda res: {"labels": list(res.output.labels)}, concurrency=a.concurrency)
    else:
        stats = await t55.run_docs_local(agent, todo, out, t8, concurrency=a.concurrency)
    print("完成：", stats, flush=True)
    return 0


# ─── 打包上传文件、收回结果 ───────────────────────────────────────────

BUNDLE_FILES = ["scripts/paths.py", "scripts/t43_english.py", "scripts/t8_run_legacy.py", "scripts/t55_qwen_pair.py",
                "scripts/t59_modelscope.py", "scripts/t62_modelscope.py", "prompts/english_skills_v1.md",
                "prompts/goemotions_v1.md", "prompts/goemotions_def_v1.md", "data/goemotions/goemotions_sample.jsonl"] + \
               [f"data/english/{t55.DATA[d]}" for d in EN_DATA] + \
               [f"data/english/runs/_t55/{f}" for f in ("vllm_freeze.txt", "client_freeze.txt", "env_first.json")]

RUN_SH = r"""#!/bin/bash
# T62 · 魔搭上的三组。用法：bash /mnt/workspace/run_t62.sh D   （E、C2 同理）
# 解压 /mnt/workspace/t62_bundle.zip，在后台运行这一组（关网页、电脑休眠都不影响）；已经在跑就什么都不做。
ARM="$1"
case "$ARM" in C2|D|E) ;; *) echo "用法：bash /mnt/workspace/run_t62.sh D   （或 E、C2）"; exit 2 ;; esac
cd /mnt/workspace || exit 1
if pgrep -f "t62_modelscope.py --run --arm $ARM\$" > /dev/null; then
  echo "第 $ARM 组已经在后台跑了，不用再启动。看进度：tail -n 20 /mnt/workspace/t62_$ARM.log"
  exit 0
fi
if [ ! -f /mnt/workspace/t62_bundle.zip ]; then
  echo "找不到 /mnt/workspace/t62_bundle.zip：先把它上传到左侧文件栏的根目录"
  exit 1
fi
PY=/usr/local/bin/python
[ -x "$PY" ] || PY="$(command -v python3)"
rm -rf /mnt/workspace/t62_bundle
"$PY" -c "import zipfile; zipfile.ZipFile('/mnt/workspace/t62_bundle.zip').extractall('/mnt/workspace/t62_bundle')" || exit 1
setsid nohup "$PY" -u /mnt/workspace/t62_bundle/paper/scripts/t62_modelscope.py --run --arm "$ARM" >> "/mnt/workspace/t62_$ARM.log" 2>&1 < /dev/null &
sleep 5
echo "第 $ARM 组已在后台启动。看进度：tail -n 20 /mnt/workspace/t62_$ARM.log"
tail -n 5 "/mnt/workspace/t62_$ARM.log"
"""


def make_bundle(outdir: str) -> int:
    os.makedirs(outdir, exist_ok=True)
    manifest = {}
    zpath = os.path.join(outdir, "t62_bundle.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in BUNDLE_FILES:
            data = open(os.path.join(W, *rel.split("/")), "rb").read()
            if rel.endswith((".py", ".md")):
                data = data.replace(b"\r\n", b"\n")          # 云上是 Linux；内容和哈希不因换行改变
            z.writestr(f"paper/{rel}", data)
            manifest[f"paper/{rel}"] = hashlib.sha256(data).hexdigest()
        for _v, fn, _size, _sha in WHEELS.values():
            data = wheel_bytes(fn)
            z.writestr(f"paper/data/wheels/{fn}", data)
            manifest[f"paper/data/wheels/{fn}"] = hashlib.sha256(data).hexdigest()
        z.writestr("MANIFEST.json", json.dumps({"runner_version": RUNNER_VERSION, "files": manifest}, indent=1))
    with io.open(os.path.join(outdir, "run_t62.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write(RUN_SH)
    print(f"已写出 {zpath}（{os.path.getsize(zpath) / 1e6:.1f} MB）和 run_t62.sh")
    return 0


def route(arm: str, head: str, rest: str, roots: dict) -> str | None:
    """压缩包里的一个文件放到哪：GoEmotions 的运行 → data/goemotions/runs/，英文的 → data/english/runs/；
    记录：D、E → data/goemotions/_t62_<组>/，C2 → data/english/runs/_t61_C2/。"""
    if head == "records":
        base = os.path.join(roots["GE"], f"_t62_{arm}") if arm in ("D", "E") else os.path.join(roots["EN"], "_t61_C2")
        return os.path.join(base, *rest.split("/"))
    if head != "runs":
        return None
    parts = rest.split("/")
    label = parts[1] if parts[0] in ("_raw", "_sessions") and len(parts) > 1 else parts[0]
    is_ge = label.startswith(("ge_", f"pilot_{AWQ_TAG}"))
    return os.path.join(roots["GE"] if is_ge else roots["EN"], *(["runs"] if is_ge else []), *parts)


def import_results(zpath: str, roots: dict | None = None) -> int:
    """已有同名文件时只接受内容完全相同的，不覆盖。"""
    roots = roots or {"GE": GE_DIR, "EN": os.path.join(EN, "runs")}
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        if any(n.startswith("/") or ".." in n.split("/") for n in names):
            raise SystemExit("压缩包里有不安全的路径")
        arm = json.loads(z.read("records/state.json"))["arm"]
        if arm not in ARMS:
            raise SystemExit(f"不是 T62 的结果（第 {arm} 组）")
        plan = []
        for n in names:
            if n.endswith("/"):
                continue
            head, _, rest = n.partition("/")
            target = route(arm, head, rest, roots)
            if target is None:
                continue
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
    # 1. 提示词：E 只在锚点前多一段，段里写了 9 个目标类别、没写别的类别；D 的 GoEmotions、C2 和 D 的英文同 T59、T55
    v1 = t59.prompt_lf(t59.GE_PROMPT)
    block = def_block()
    assert v1.replace(GE_DEF_ANCHOR, block + GE_DEF_ANCHOR, 1) == t59.prompt_lf(GE_DEF_PROMPT) and block.endswith("\n\n")
    named = {m for m in re.findall(r"^- ([a-z]+):", block, re.M)}
    assert named == set(GE_DEF_TARGETS) and len(GE_DEF_TARGETS) == 9 and set(GE_DEF_TARGETS) <= set(t59.GE_LABELS), named
    assert hashlib.sha256(t59.prompt_lf(GE_DEF_PROMPT).encode()).hexdigest() == GE_DEF_PROMPT_SHA
    assert hashlib.sha256(v1.encode()).hexdigest() == GE_PROMPT_SHA
    assert t55.sha256_file(GE_SAMPLE) == GE_SAMPLE_SHA
    for arm, data in (("D", "ge"), ("D", "nyc"), ("C2", "nyc"), ("E", "ge")):
        expect = {"ge": v1 if arm == "D" else t59.prompt_lf(GE_DEF_PROMPT), "nyc": t43.prompt_text()}[data]
        assert instructions_of(arm, data, t43) == expect
    for arm in ARMS:
        check_inputs(arm)
    # 2. 请求体：和 T59 A 组（GoEmotions）、T59 C 组（英文）逐字相同，只有 E 的系统提示不同
    seen = {}

    def capture(key, content):
        def handler(request):
            seen.setdefault(key, []).append(json.loads(request.content))
            return _reply(content)
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))
    skills = {"skills": [{"name": "teamwork", "evidence": "work in a team"}]}
    labels = {"labels": ["gratitude", "joy"]}
    cases = (("D", "ge", labels), ("E", "ge", labels), ("D", "nyc", skills), ("C2", "nyc", skills))
    for arm, data, content in cases:
        agent = make_agent(arm, data, t55.qwen_model("Qwen/Qwen3-8B", http_client=capture((arm, data), content)), t8h, t43)
        await agent.run("Thanks, this made my day!")
    for arm, content in (("A", labels), ("C", skills)):
        agent = t59.make_agent(arm, t55.qwen_model("Qwen/Qwen3-8B", http_client=capture(("t59", arm), content)), t8h, t43)
        await agent.run("Thanks, this made my day!")
    q = {k: v[0] for k, v in seen.items()}
    assert q[("D", "ge")] == q[("t59", "A")], "D 组 GoEmotions 的请求应与 T59 A 组逐字相同"
    assert q[("D", "nyc")] == q[("t59", "C")] == q[("C2", "nyc")], "英文的请求应与 T59 C 组（T55）逐字相同"
    strip = lambda r: {k: v for k, v in r.items() if k != "messages"}                     # noqa: E731
    assert strip(q[("E", "ge")]) == strip(q[("t59", "A")]) and q[("E", "ge")]["messages"][1] == q[("t59", "A")]["messages"][1]
    assert q[("E", "ge")]["messages"][0] == {"role": "system", "content": t59.prompt_lf(GE_DEF_PROMPT).strip()}
    # 3. 4 位权重的清单：魔搭接口的格式 → t55.MODELS；没有仓库、没有权重时停下
    tmp = tempfile.mkdtemp(prefix="t62_selftest_")
    saved_work, saved_log = t55.WORK, t55.log
    try:
        t55.WORK, t55.log = tmp, (lambda msg: None)

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False
        files = [{"Path": "config.json", "Size": 900, "Sha256": "a" * 64, "Type": "blob"},
                 {"Path": "model.safetensors", "Size": 5_900_000_000, "Sha256": "b" * 64, "Type": "blob"},
                 {"Path": "README.md", "Size": 10, "Type": "blob"}, {"Path": "sub", "Type": "tree"}]
        good = lambda req, timeout: Resp(json.dumps({"Code": 200, "Data": {"Files": files}}).encode())   # noqa: E731
        none = lambda req, timeout: Resp(json.dumps({"Code": 10010205001, "Message": "model not found", "Data": None}).encode())  # noqa: E731

        def down(req, timeout):
            raise OSError("network down")
        for opener, words in ((none, "找不到"), (down, "取不到")):
            try:
                fetch_manifest(AWQ_REPO, opener)
                raise AssertionError("应当停下")
            except SystemExit as error:
                assert words in str(error), error
        register_awq(fetch=True, opener=good)
        m = t55.MODELS[AWQ_TAG]
        assert m["repo"] == AWQ_REPO and m["parser"] == "hermes" and set(m["files"]) == {"config.json", "model.safetensors"}
        assert t55.load_json(manifest_path())["without_sha256"] == ["README.md"]
        d1 = t55.manifest_digest(AWQ_TAG)
        del t55.MODELS[AWQ_TAG]
        register_awq()                                              # client 进程：从记下的清单登记，不再取
        assert t55.manifest_digest(AWQ_TAG) == d1
        # 4. 起服务的各档与开关
        st = {}
        assert ladder_for("D", AWQ_TAG, st) == [(12288, "bfloat16", []), (12288, "float16", []), (8192, "float16", [])]
        assert ladder_for("E", "qwen3_8b", st) == [(12288, "bfloat16", []), (8192, "bfloat16", [])]
        assert ladder_for("C2", "qwen35_9b", st)[0] == (12288, "bfloat16", []) and ladder_for("C2", "qwen35_9b", st)[2][2] == ["--enforce-eager"]
        assert ladder_for("D", AWQ_TAG, {f"rung_{AWQ_TAG}": [12288, "float16", []]}) == [(12288, "float16", [])]
        flags = {"--no-enable-prefix-caching", "--language-model-only"}
        a_awq = build_args("D", AWQ_TAG, "/m", 12288, "float16", [], flags)
        a_q3 = t55.server_args("qwen3_8b", "/m", 12288, flags)
        assert len(a_awq) == len(a_q3) and [(x, y) for x, y in zip(a_awq, a_q3) if x != y] == \
            [(AWQ_REPO, "Qwen/Qwen3-8B"), ("float16", "bfloat16")], "4 位版除模型名和精度外与原版同一套开关"
        a_c2 = build_args("C2", "qwen35_9b", "/m", 12288, "bfloat16", [], flags)
        assert a_c2 == t55.server_args("qwen35_9b", "/m", 12288, flags) + ["--max-num-seqs", "16"], "C2 同 T61"
        assert next_rung(AWQ_TAG, "error", "ValueError: torch.bfloat16 is not supported for quantization method awq")
        assert not next_rung(AWQ_TAG, "error", "Connection refused") and not next_rung("qwen3_8b", "error", "bfloat16")
        assert next_rung("qwen3_8b", "memory", "") and not next_rung(AWQ_TAG, "unsupported", "dtype")
    finally:
        t55.WORK, t55.log = saved_work, saved_log
        t55.MODELS.pop(AWQ_TAG, None)
        shutil.rmtree(tmp, ignore_errors=True)
    # 5. 运行清单：不和以前的运行重名；GoEmotions 并发 32、英文 16
    labels_all = [l for jobs in JOBS.values() for _, ls, _ in jobs for _, l in ls]
    old = set(os.listdir(os.path.join(GE_DIR, "runs"))) | set(os.listdir(os.path.join(EN, "runs")))
    assert len(labels_all) == len(set(labels_all)) and not any(f"{l}.jsonl" in old for l in labels_all), "不能和已有的运行重名"
    assert JOBS["C2"][0][1] == [("ss", "ss_qwen35_9b_r1"), ("nyc", "nyc_qwen35_9b_r1"), ("uj", "uj_qwen35_9b_r1"),
                                ("nyc", "nyc_qwen35_9b_r2")] and JOBS["C2"][0][2] is None
    assert JOBS["D"][0][2] == ("ge", 64, 60) and [t for t, _, _ in JOBS["E"]] == ["qwen3_8b", "qwen25_7b"]
    assert concurrency("ge") == 32 == t59.CONCURRENCY["A"] and concurrency("nyc") == 16 == t55.CONCURRENCY
    flow_test()
    bundle_test()
    env_test()
    print("自检通过（1.1.0 装环境：清单替换与校验、freeze 写回、镜像依次退）；E 的提示只在锚点前多一段、只写 9 个目标类别；D、C2 的请求与 T59 A 组、T55 逐字相同，E 只差系统提示；"
          "4 位权重清单的取法和停下的条件；起服务的各档；编排（D 试跑与判定、两次机会、接着跑、C2 不试跑和 20 小时上限、"
          "E 两个模型）；打包与收回")
    return 0


def flow_test() -> None:
    """编排走一遍（假的服务和客户端）。"""
    g = globals()
    names = ("start_server", "client_step", "other_arm_running", "ensure_envs")
    saved = {k: g[k] for k in names}
    t55_saved = {k: getattr(t55, k) for k in ("gpu_info", "env_guard", "stop_server", "WORK", "log")}
    t59_saved = {k: getattr(t59, k) for k in ("ensure_venv", "server_python")}
    calls = {"stop_once": True, "starts": 0, "clock": 0.0}
    work_root = tempfile.mkdtemp(prefix="t62_flow_")
    saved_time = time.time

    def fake_client(arm, client_py, tag, data, label, pass_no, limit=None):
        out = wpath("runs", f"{label}.jsonl")
        todo = t55.select_docs(t59.load_docs(data, limit), t55.attempts(out), pass_no)
        calls["clock"] += 3600 * (7.0 if arm == "C2" else 0.0001)  # C2 每一步算 7 小时：第四步之前到 20 小时上限
        for sub, name in (("_sessions", f"{label}.sessions.jsonl"), (os.path.join("_raw", label), "000001.json")):
            os.makedirs(wpath("runs", sub), exist_ok=True)                 # 真的 client 也写这两处：用来测收回时放对地方
            with io.open(wpath("runs", sub, name), "a", encoding="utf-8") as f:
                f.write("{}\n")
        with io.open(out, "a", encoding="utf-8") as f:
            for i, d in enumerate(todo):
                if calls["stop_once"] and label == "ge_qwen3_8b_awq_r1" and i == 50:
                    calls["stop_once"] = False
                    return 1
                fail = pass_no == 1 and not label.startswith("pilot") and i % 37 == 0
                key = "labels" if data == "ge" else "skills"
                f.write(json.dumps({"record_id": d["record_id"], "status": "failed" if fail else "succeeded",
                                    key: [] if fail else ["joy"]}) + "\n")
        return 0

    def fake_start(arm, tag, vllm_cmd, server_py, state):
        calls["starts"] += 1
        state.setdefault(f"rung_{tag}", [12288, "bfloat16", []])
        t55.save_json(wpath(f"server_info_{tag}.json"), {"vllm": t55.VLLM_VERSION, "args": [], "gpu": "NVIDIA A10"})
        return object(), None
    try:
        g.update(start_server=fake_start, client_step=fake_client, other_arm_running=lambda arm: [],
                 ensure_envs=lambda: ("py", ["pip"], "py", "vllm", ["pip"]))
        t55.gpu_info = lambda: {"name": "NVIDIA A10", "driver": "1", "memory": "23028 MiB", "used_mib": 0, "count": 1}
        t55.env_guard = lambda *a: {}
        t55.stop_server = lambda proc: None
        t55.log = lambda msg: None
        t59.ensure_venv = lambda name, pins: ("py", ["pip"])
        t59.server_python = lambda: ("py", "vllm", ["pip"])
        time.time = lambda: saved_time() + calls["clock"]
        os.environ["T62_RESULTS_DIR"] = work_root
        for arm in ("D", "E", "C2"):
            os.environ["T62_WORK"] = os.path.join(work_root, arm)
            rc = run_arm(arm)
            st = t55.load_json(wpath("state.json"))
            if arm == "D":
                assert rc == 1 and not calls["stop_once"], "D 应在 ge_qwen3_8b_awq_r1 中途停下"
                assert run_arm(arm) == 0
                st = t55.load_json(wpath("state.json"))
                assert st["pilot"][AWQ_TAG]["feasible"] and st["arm"] == "D" and "stopped" not in st, st
                assert t55.sha256_file(wpath("data", "goemotions_sample.jsonl")) == GE_SAMPLE_SHA
            if arm in ("D", "E"):
                assert rc == 0 or arm == "D"
                for _tag, labels, _p in JOBS[arm]:
                    for data, label in labels:
                        att = t55.attempts(wpath("runs", f"{label}.jsonl"))
                        assert t55.label_complete(t59.load_docs(data), att) and len(att) == len(t59.load_docs(data)), label
                        assert all(v in (["succeeded"], ["failed", "succeeded"]) for v in att.values()), label
                n = calls["starts"]
                assert run_arm(arm) == 0 and calls["starts"] == n, "全跑完再运行，不应再起服务"
            if arm == "E":
                assert "pilot" not in st and set(st) >= {"rung_qwen3_8b", "rung_qwen25_7b"}, st
            if arm == "C2":
                assert rc == 0 and st["stopped"] == "qwen35_9b capped at 20 h" and st["run_hours"] >= C2_CAP_H, st
                assert "pilot" not in st
                assert os.path.exists(wpath("runs", "uj_qwen35_9b_r1.jsonl")) and not os.path.exists(wpath("runs", "nyc_qwen35_9b_r2.jsonl"))
                n = calls["starts"]
                assert run_arm(arm) == 0 and calls["starts"] == n, "到上限以后再运行，不应再起服务"
            with zipfile.ZipFile(results_zip(arm)) as z:
                assert "records/state.json" in z.namelist() and any(x.startswith("runs/") for x in z.namelist())
        roots = {"GE": os.path.join(work_root, "local_ge"), "EN": os.path.join(work_root, "local_en")}
        for arm in ("D", "E", "C2"):
            import_results(results_zip(arm), roots)
            import_results(results_zip(arm), roots)                 # 同样的内容再放一次：不报错
        assert os.path.exists(os.path.join(roots["GE"], "runs", "ge_qwen3_8b_awq_r2.jsonl"))
        assert os.path.exists(os.path.join(roots["GE"], "runs", f"pilot_{AWQ_TAG}_a.jsonl"))
        assert os.path.exists(os.path.join(roots["EN"], "nyc_qwen3_8b_awq_r1.jsonl"))
        assert os.path.exists(os.path.join(roots["GE"], "runs", "ge_qwen25_7b_def_r1.jsonl"))
        assert os.path.exists(os.path.join(roots["GE"], "runs", "_sessions", "ge_qwen25_7b_def_r1.sessions.jsonl"))
        assert os.path.exists(os.path.join(roots["EN"], "_sessions", "nyc_qwen3_8b_awq_r1.sessions.jsonl"))
        assert os.path.exists(os.path.join(roots["GE"], "runs", "_raw", "ge_qwen3_8b_awq_r1", "000001.json"))
        assert os.path.exists(os.path.join(roots["EN"], "_raw", "nyc_qwen3_8b_awq_r1", "000001.json"))
        assert not os.path.exists(os.path.join(roots["EN"], "_raw", "ge_qwen3_8b_awq_r1"))
        assert os.path.exists(os.path.join(roots["GE"], "_t62_D", "state.json"))
        assert os.path.exists(os.path.join(roots["EN"], "_t61_C2", "state.json"))
        assert os.path.exists(os.path.join(roots["EN"], "ss_qwen35_9b_r1.jsonl"))
    finally:
        time.time = saved_time
        g.update(saved)
        for k, v in t55_saved.items():
            setattr(t55, k, v)
        for k, v in t59_saved.items():
            setattr(t59, k, v)
        for k in ("T62_WORK", "T62_RESULTS_DIR"):
            os.environ.pop(k, None)
        shutil.rmtree(work_root, ignore_errors=True)


def bundle_test() -> None:
    bdir = tempfile.mkdtemp(prefix="t62_bundle_")
    g, saved = globals(), globals()["wheel_bytes"]
    try:
        g["wheel_bytes"] = lambda fn: b"wheel:" + fn.encode()        # 不联网：只测打包
        make_bundle(bdir)
        with zipfile.ZipFile(os.path.join(bdir, "t62_bundle.zip")) as z:
            names = set(z.namelist())
            wheels = {f"paper/data/wheels/{v[1]}" for v in WHEELS.values()}
            assert {f"paper/{r}" for r in BUNDLE_FILES} | wheels | {"MANIFEST.json"} == names, names
            assert all(z.read(w) == b"wheel:" + w.rsplit("/", 1)[1].encode() for w in wheels)
            for d in EN_DATA:
                assert hashlib.sha256(z.read(f"paper/data/english/{t55.DATA[d]}")).hexdigest() == t55.DOCS_SHA[d]
            assert hashlib.sha256(z.read("paper/prompts/english_skills_v1.md")).hexdigest() == t55.PROMPT_SHA
            assert hashlib.sha256(z.read("paper/prompts/goemotions_def_v1.md")).hexdigest() == GE_DEF_PROMPT_SHA
            assert hashlib.sha256(z.read("paper/data/goemotions/goemotions_sample.jsonl")).hexdigest() == GE_SAMPLE_SHA
            assert b"\r\n" not in z.read("paper/scripts/t62_modelscope.py")
        sh = open(os.path.join(bdir, "run_t62.sh"), "rb").read()
        assert b"\r\n" not in sh and b"--run --arm" in sh and sh.startswith(b"#!/bin/bash")
    finally:
        g["wheel_bytes"] = saved
        shutil.rmtree(bdir, ignore_errors=True)


def env_test() -> None:
    """1.1.0 装环境的几处：清单替换、freeze 写回、镜像依次退、PIP_INDEX_URL 还原、安装包校验。"""
    tmp = tempfile.mkdtemp(prefix="t62_env_")
    saved_wheels, saved_log, saved_freeze = dict(WHEELS), t55.log, globals()["_FREEZE"]
    saved_env = {k: os.environ.get(k) for k in ("PIP_INDEX_URL",)}
    try:
        t55.log = lambda msg: None
        whl = os.path.join(tmp, "demo_pkg-1.0-py3-none-any.whl")
        open(whl, "wb").write(b"demo wheel")
        WHEELS.clear()
        WHEELS["demo-pkg"] = ("1.0", os.path.basename(whl), len(b"demo wheel"), hashlib.sha256(b"demo wheel").hexdigest())
        src, dst = os.path.join(tmp, "src.txt"), os.path.join(tmp, "lock.txt")
        io.open(src, "w", encoding="utf-8").write("aaa==1\ndemo-pkg==1.0\nzzz==2\n")
        assert fix_lock(src, dst, tmp) == [os.path.basename(whl)]
        assert io.open(dst, encoding="utf-8").read().split("\n")[:3] == ["aaa==1", f"demo-pkg @ file://{whl}", "zzz==2"]
        io.open(src, "w", encoding="utf-8").write("demo-pkg==2.0\n")
        try:
            fix_lock(src, dst, tmp)
            raise AssertionError("版本不同应当停下")
        except SystemExit:
            pass
        io.open(src, "w", encoding="utf-8").write("demo-pkg==1.0\n")
        open(whl, "wb").write(b"tampered!!")
        try:
            fix_lock(src, dst, tmp)
            raise AssertionError("校验值不对应当停下")
        except SystemExit:
            pass
        g = globals()
        g["_FREEZE"] = lambda pip: ["zzz==2", f"Demo_Pkg @ file://{whl}", "aaa==1"]
        assert freeze_normalized(["pip"]) == ["aaa==1", "demo-pkg==1.0", "zzz==2"]
        tried = []

        def flaky(name, pins):
            tried.append(os.environ.get("PIP_INDEX_URL"))
            if len(tried) < 3:
                raise SystemExit("hash mismatch / read timed out")
            return ("py", ["pip"])
        os.environ["PIP_INDEX_URL"] = "https://mirror.example/simple"
        assert ensure_venv_chain("x", [], flaky) == ("py", ["pip"])
        assert tried == ["https://mirror.example/simple", MIRRORS[1], MIRRORS[2]], tried
        assert os.environ["PIP_INDEX_URL"] == "https://mirror.example/simple", "用完要还原"
        tried.clear()
        try:
            ensure_venv_chain("x", [], lambda name, pins: (tried.append(1), (_ for _ in ()).throw(SystemExit("no")))[1])
            raise AssertionError("全都装不上应当停下")
        except SystemExit as error:
            assert "都没装成" in str(error) and len(tried) == len(MIRRORS)
        assert MIRRORS[0] is None and MIRRORS[-1] == "https://pypi.org/simple"
    finally:
        WHEELS.clear()
        WHEELS.update(saved_wheels)
        t55.log = saved_log
        globals()["_FREEZE"] = saved_freeze
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)
    v, fn, size, sha = WHEELS["quack-kernels"]
    assert (v, fn, size) == ("0.6.5", "quack_kernels-0.6.5-py3-none-any.whl", 729615) and sha.startswith("df1ddd31")
    assert t55.freeze is freeze_normalized, "t55.env_guard 要用写回后的 freeze"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--self-test", action="store_true")
    p.add_argument("--make-bundle", metavar="DIR")
    p.add_argument("--import-results", metavar="ZIP")
    p.add_argument("--run", action="store_true", help="在魔搭实例里跑一组（可重复运行，接着跑）")
    p.add_argument("--arm", choices=ARMS)
    p.add_argument("--pack", action="store_true", help="把这一组现有的结果打包（不跑）")
    p.add_argument("--client", action="store_true", help="（编排内部用）跑一个 label 的一遍")
    p.add_argument("--tag", choices=sorted(set(t55.MODELS) | {AWQ_TAG}))
    p.add_argument("--data", choices=("ge",) + EN_DATA)
    p.add_argument("--label")
    p.add_argument("--pass", dest="pass_no", type=int, choices=(1, 2), default=1)
    p.add_argument("--limit", type=int)
    p.add_argument("--runs-dir")
    p.add_argument("--server-info")
    p.add_argument("--concurrency", type=int, default=16)
    p.add_argument("--work")
    a = p.parse_args()
    if a.self_test:
        return asyncio.run(self_test())
    if a.make_bundle:
        return make_bundle(a.make_bundle)
    if a.import_results:
        return import_results(a.import_results)
    if a.run or a.pack:
        if not a.arm:
            raise SystemExit("需要 --arm C2、D 或 E")
        if a.pack:
            set_work(a.arm)
            print(pack(a.arm))
            return 0
        return run_arm(a.arm)
    if a.client:
        if not (a.arm and a.tag and a.data and a.label and a.server_info and a.runs_dir and a.work):
            raise SystemExit("--client 需要 --arm --tag --data --label --server-info --runs-dir --work")
        return asyncio.run(client_run(a))
    p.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
