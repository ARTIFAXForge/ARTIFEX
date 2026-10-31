# -*- coding: utf-8 -*-
"""T55 · 开源权重升级：Qwen 新旧两代读英文三份数据（Qwen3-8B → Qwen3.5-9B，在魔搭 Notebook 的 24 GB 卡上跑）

分析计划见 artifacts/t55_qwen_pair_plan.md（先定后跑）。
  - 请求与 GLM 英文各轮相同：用 t43_english.py 的 agent（英文提示 v1、技能名 + 原文证据、工具 final_result、
    校验失败重试 2 次、温度 0），只换地址（实例里 vLLM 的 OpenAI 兼容接口）、模型名和 extra_body（关思考）。
    模型的建法照 t8_run_legacy.zhipu_model（$defs 展开、不带 title、不加 strict、tool_choice=auto），自检逐字核对请求体。
  - 结果行的格式与 t43 相同，写 <runs>/<label>.jsonl；每次请求和原始回复记在 _raw/<label>/。
  - t8_run_legacy.py 导入时会接上 7 月的后端（云上没有），所以要用的几个顶层定义（等待重试、出错分类、并发池、
    原始回复日志、配置核对）按名字从它的源码里取出来执行，一个字不改。
  - 出错的分法照 t43.run_docs，只为本机 vLLM 改一处：超出上下文长度（输出太长，重试时放不下）记为这一条失败，
    不整批停下；其余 4xx 停下，连不上、超时、5xx 等一会儿再试。超时放宽到 1800 秒，只影响等多久。
  - 每条最多两次机会：第一遍跑完，失败的再跑一遍；两次都失败的不进配对。

用法：
  本机      python scripts/t55_qwen_pair.py --self-test
            python scripts/t55_qwen_pair.py --make-bundle <目录>      生成上传用的 t55_bundle.zip 和 run_qwen_pair.ipynb
            python scripts/t55_qwen_pair.py --import-results <zip>    把云上打包的结果放进 data/english/runs/
  Notebook  打开 run_qwen_pair.ipynb 点运行，等同于 python3 <bundle>/paper/scripts/t55_qwen_pair.py --notebook：
            装环境、下载并核对模型、起 vLLM、按计划依次跑、打包结果；中途被关机，再运行一次就接着跑。
编排这一层只用标准库（Notebook 自带的 Python 就能跑）；抽取那一层在单独的环境里装与本机相同版本的 pydantic-ai、openai。
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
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
import types
import urllib.request
import zipfile

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
W = paths.PAPER
SCRIPTS = paths.SCRIPTS
EN = os.path.join(W, "data", "english")
RUNNER_VERSION = "t55-qwen/1.0.0"

# ─── 计划里写定的设置 ───────────────────────────────────────────────
VLLM_VERSION = "0.32.0"                       # 2026-10-18 的正式版；requires torch==2.13.0
CLIENT_PINS = ["pydantic-ai-slim[openai]==2.9.0", "openai==2.45.0", "pydantic==2.13.4", "httpx==0.28.1"]   # 与本机 GLM 各轮相同
EXTRA_BODY = {"chat_template_kwargs": {"enable_thinking": False}}   # 关思考（同 GLM-4.7）；Qwen2.5 没有思考模式，模板不读这一项
CONCURRENCY = 16                              # 只改同时发几条
TIMEOUT_SECONDS = 1800
MAX_MODEL_LEN, MAX_MODEL_LEN_FALLBACK = 12288, 8192
GPU_MEMORY_UTILIZATION = 0.90
PORT = 8000
BASE_URL = f"http://127.0.0.1:{PORT}/v1"
PILOT_N, PILOT_MIN_OK, MAX_PROJECTED_H = 32, 29, 12.0
DATA = {"ss": "skillspan_docs.jsonl", "nyc": "nycjobs_docs.jsonl", "uj": "usajobs_docs.jsonl"}
DOCS_SHA = {"ss": "b413deff8da37e2d4ef5cd6087c740184686ce187a93fed0489f44aaa3abd7a2",
            "nyc": "cbee83ff4f5c27b43626a82d80f3abcc208f76fc11a0da7833f7882525a679bc",
            "uj": "39915db44f9fcaa7dde9be4a677a2500f143bbd52457766d22202b85493cb758"}
PROMPT_SHA = "0001ac0ff76e3b4c7a7b3f4e9f48cd59725c34433be3f0917d24104764692724"
PAIRS = {"main": ("qwen3_8b", "qwen35_9b"), "fallback": ("qwen25_7b", "qwen3_8b")}   # (旧, 新)
# 魔搭上 Qwen 官方仓库的文件清单（2026-10-31 13:15 从魔搭接口 /api/v1/models/Qwen/<名>/repo/files 取的大小和 sha256）
MODELS = {
    "qwen35_9b": {"repo": "Qwen/Qwen3.5-9B", "parser": "qwen3_coder", "lm_only": True, "files": {
        ".gitattributes": (2497, "f5448ec7bb0a52de6c6fdba5ba48fe01bf216d546515a4ef9d5053e252b55359"),
        "LICENSE": (11343, "50cbab8a892c5f2993b8c7351a99182507472def3b1374558308605d99b86b32"),
        "README.md": (77643, "c5f5a8c2dddab69cfbf05279235aa5fddb137939a06539c4c7637aa900fef6d0"),
        "chat_template.jinja": (7756, "a4aee8afcf2e0711942cf848899be66016f8d14a889ff9ede07bca099c28f715"),
        "config.json": (3126, "d0883072e01861ed0b2d47be3c16c36a8e81c224c7ffaa310c6558fb3f932b05"),
        "configuration.json": (51, "2d4464e2ead06bc9bc718c781309ad1e7baded626d66e8dcdc8b469ba185faf0"),
        "merges.txt": (3353259, "a9d356d7bdf1ef4949e3e748e95b8e10ad9d4e2e838eddc38a0a7b6b94d1db8d"),
        "model.safetensors-00001-of-00004.safetensors": (5276436216, "db6f444b43d318c92f360a13a25561a6a65b10c0631b8ed305a426dbaa6c380e"),
        "model.safetensors-00002-of-00004.safetensors": (5335161512, "31c7d7e2dd5d207840b31cc59083c8f4c4718959149e0358c0364052bb9a0330"),
        "model.safetensors-00003-of-00004.safetensors": (5368717440, "7ec36ba3a4176a44c3c0876ad80c56a2f70c84bf008d82e9501df642f17dadec"),
        "model.safetensors-00004-of-00004.safetensors": (3325995712, "b62b0c4cd7e44edee103ee8f4fe225f246d5e768e07bfd5f25b63a8aa1fdd0c6"),
        "model.safetensors.index.json": (79657, "26d3539b516be613f39563617cb9d33b3f83d401298125be392c80cefb8f7fe5"),
        "preprocessor_config.json": (390, "27225450ac9c6529872ee1924fcb0962ff5634834f817040f444118116f4e516"),
        "tokenizer.json": (12807982, "5f9e4d4901a92b997e463c1f46055088b6cca5ca61a6522d1b9f64c4bb81cb42"),
        "tokenizer_config.json": (16710, "316230d6a809701f4db5ea8f8fc862bc3a6f3229c937c174e674ff3ca0a64ac8"),
        "video_preprocessor_config.json": (385, "7768af27c1fafa9cc9011c1dc20067e03f8915e03b63504550e11d5066986d13"),
        "vocab.json": (6722759, "ce99b4cb2983d118806ce0a8b777a35b093e2000a503ebde25853284c9dfa003")}},
    "qwen3_8b": {"repo": "Qwen/Qwen3-8B", "parser": "hermes", "lm_only": False, "files": {
        ".gitattributes": (2127, "088e25d6bceaa8943f4f292006210358292349cc36e7578f80c62fce75535f46"),
        "LICENSE": (11343, "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e"),
        "README.md": (16660, "0f36caaff9c2516411a7738db384606263ba653c1e63e61d72f511606164d5a6"),
        "config.json": (728, "f7c4eadfbbf522470667b797a3c89be2524832d2d599797248dc304fff447c30"),
        "configuration.json": (73, "f888421726665e8a84b738eed42a64875aed79de8be7daade851ac8bf4c0cef9"),
        "generation_config.json": (239, "2325da0f15bb848e018c5ae071b7943332e9f871d6b60e2ed22ca97d4cb993d2"),
        "merges.txt": (1671853, "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5"),
        "model-00001-of-00005.safetensors": (3996250744, "31d6a825ae35f11fb85b195b4c42c146c051e446433125a215336abdf95cbf5f"),
        "model-00002-of-00005.safetensors": (3993160032, "5991236cea6fe21f3d43cab0f0e84448734fbbe0789816202989f2ddc9d18282"),
        "model-00003-of-00005.safetensors": (3959604768, "c5185c4794be2d8a9784d5753c9922db38df478ce11f9ed0b415b7304d896836"),
        "model-00004-of-00005.safetensors": (3187841392, "b5ee7de71fbf17db3d5704e0c8f2bc7d005ca9e1d7ca2aeb19827b0cfcaa917a"),
        "model-00005-of-00005.safetensors": (1244659840, "20c2d6366ab85c90786ccdd829cd2b9e7d30ef3b2ebbb998280e7e4014b542ff"),
        "model.safetensors.index.json": (32878, "f9fdbcb91c23971c13ec5d5f2573d2349e8f61f2f049371ec699281748fdb1bc"),
        "tokenizer.json": (11422654, "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4"),
        "tokenizer_config.json": (9732, "d5d09f07b48c3086c508b30d1c9114bd1189145b74e982a265350c923acd8101"),
        "vocab.json": (2776833, "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910")}},
    "qwen25_7b": {"repo": "Qwen/Qwen2.5-7B-Instruct", "parser": "hermes", "lm_only": False, "files": {
        ".gitattributes": (1519, "11ad7efa24975ee4b0c3c3a38ed18737f0658a5f75a0a96787b576a78a023361"),
        "LICENSE": (11343, "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e"),
        "README.md": (6240, "f366f33bbf6bcadbb7d87f0a21a7b65584a56b8d58b0743c77c88bee625b93a6"),
        "config.json": (663, "7463bb0ea78315365e6c6b74de4e73bbcc8359dfb0c5a737584e077d42c0b03c"),
        "configuration.json": (2, "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"),
        "generation_config.json": (243, "3a8f9087e486054c8a4a08dae2e5a3ba62e23da212b5b8c08bc42cb983c3459f"),
        "merges.txt": (1671839, "599bab54075088774b1733fde865d5bd747cbcc7a547c5bc12610e874e26f5e3"),
        "model-00001-of-00004.safetensors": (3945441440, "a1333e6293854747c481288ea83b348226af178dd565c49b6f9495ba1966aba7"),
        "model-00002-of-00004.safetensors": (3864726352, "f5d25a2772cb825164a2a2c0fb6d51a87e282abf21e4dd75bc5cfb3cd0ea6185"),
        "model-00003-of-00004.safetensors": (3864726424, "8efdec4c1bc12317ae1a38dc42b595ce777738a64deea3fcb8a0a91381bcdfd5"),
        "model-00004-of-00004.safetensors": (3556377672, "1a72d403cdf0c1ec3cb7f289f17b394a01e64394c2e9b3c0f94dbce3faf879bd"),
        "model.safetensors.index.json": (27752, "624bf7c47cd12468fdc16e38a47cf4f19e0415b859a223ba3c027eed2f0e1028"),
        "tokenizer.json": (7031645, "c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539"),
        "tokenizer_config.json": (7305, "5b5d4f65d0acd3b2d56a35b56d374a36cbc1c8fa5cf3b3febbbfabf22f359583"),
        "vocab.json": (2776833, "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910")}},
}

# 云上的目录：结果、模型、记录放持久化的 /mnt/workspace（关机后保留）；Python 环境放本地盘，每次开机按记下的版本重装
WORK = os.environ.get("T55_WORK", "/mnt/workspace/qwen_pair")
VENVS = os.environ.get("T55_VENVS", "/root/t55_venvs")
RESULTS_ZIP = os.environ.get("T55_RESULTS", "/mnt/workspace/t55_results.zip")


def wpath(*p: str) -> str:
    return os.path.join(WORK, *p)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def stamp() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def log(msg: str) -> None:
    line = f"[{datetime.datetime.now().strftime('%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    os.makedirs(wpath("logs"), exist_ok=True)
    with io.open(wpath("logs", "progress.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_json(path: str, default=None):
    try:
        with io.open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def manifest_digest(tag: str) -> str:
    """模型文件清单（路径、大小、sha256）的摘要：写进每次运行的配置，换了权重就对不上。"""
    rows = [f"{p}\t{s}\t{h}" for p, (s, h) in sorted(MODELS[tag]["files"].items())]
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()


def labels_for(tag: str, new: bool) -> list:
    """一个模型要跑的 (数据, label)：三份各一遍；这一对里的新模型再把 NYC 读一遍（重跑参照）。"""
    out = [(d, f"{d}_{tag}_r1") for d in ("ss", "nyc", "uj")]
    return out + [("nyc", f"nyc_{tag}_r2")] if new else out


def order_for(pair: str) -> list:
    """先跑新模型，再跑旧模型：新模型（Qwen3.5-9B）最可能跑不起来，先试，跑不起来就换备选的一对。"""
    old, new = PAIRS[pair]
    return [(new, True), (old, False)]


# ─── 两次机会：按岗位数这个 label 已经试过几次 ─────────────────────────

def attempts(path: str) -> dict:
    """record_id → 各次结果（按写入顺序）。中途被关机、没写下结果的那次不算。"""
    out = {}
    if os.path.exists(path):
        for line in io.open(path, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                out.setdefault(r["record_id"], []).append(r.get("status"))
    return out


def select_docs(docs: list, att: dict, pass_no: int) -> list:
    """第一遍：还没试过的；第二遍：只试过一次而且失败了的。成功过的、失败过两次的都不再跑。"""
    if pass_no == 1:
        return [d for d in docs if d["record_id"] not in att]
    return [d for d in docs if att.get(d["record_id"]) == ["failed"]]


def label_complete(docs: list, att: dict) -> bool:
    return all("succeeded" in att.get(d["record_id"], []) or len(att.get(d["record_id"], [])) >= 2 for d in docs)


def load_docs(data: str, limit: int | None = None) -> list:
    docs = [json.loads(l) for l in io.open(os.path.join(EN, DATA[data]), encoding="utf-8") if l.strip()]
    return docs[:limit] if limit else docs


# ─── 编排（Notebook 里跑；只用标准库） ─────────────────────────────────

def run_cmd(cmd: list, env: dict | None = None, check: bool = True, quiet: bool = False) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if not quiet and p.stdout.strip():
        print(p.stdout.strip()[-3000:], flush=True)
    if check and p.returncode != 0:
        raise SystemExit(f"命令失败（{p.returncode}）：{' '.join(cmd)}\n{p.stderr.strip()[-3000:]}")
    return p


def stream_cmd(cmd: list, env: dict | None = None, log_path: str | None = None) -> int:
    """边跑边把输出打到 notebook 里（内核一直在忙，不会被当成闲置）。"""
    sink = io.open(log_path, "a", encoding="utf-8") if log_path else None
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", bufsize=1)
    for line in p.stdout:
        print(line, end="", flush=True)
        if sink:
            sink.write(line)
    rc = p.wait()
    if sink:
        sink.close()
    return rc


def run_logged(cmd: list, what: str, env: dict | None = None, progress=None) -> None:
    """装环境、下载模型这类要几分钟的：输出写进日志，每分钟在 notebook 里报一次还在做（不刷屏），失败时打出日志末尾。"""
    log_path = wpath("logs", f"{what}_{datetime.datetime.now().strftime('%m%d_%H%M%S')}.log")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with io.open(log_path, "w", encoding="utf-8") as sink:
        p = subprocess.Popen(cmd, env=env, stdout=sink, stderr=subprocess.STDOUT)
        t0 = time.time()
        while p.poll() is None:
            time.sleep(5)
            if int(time.time() - t0) % 60 < 5:
                log(f"  {what}：已 {int(time.time() - t0) // 60} 分钟" + (f"，{progress()}" if progress else ""))
    if p.returncode != 0:
        tail = io.open(log_path, encoding="utf-8", errors="replace").read()[-3000:]
        raise SystemExit(f"{what} 失败（{p.returncode}），日志 {log_path} 最后一段：\n{tail}")


def gpu_info() -> dict:
    if not shutil.which("nvidia-smi"):
        raise SystemExit("这台实例没有显卡：请回到「我的 Notebook」，启动的是 GPU 环境（8 核 32GB 显存24G）那一个")
    out = run_cmd(["nvidia-smi", "--query-gpu=name,driver_version,memory.total,memory.used", "--format=csv,noheader,nounits"],
                  quiet=True).stdout.strip().splitlines()
    name, driver, mem, used = (x.strip() for x in out[0].split(","))
    return {"name": name, "driver": driver, "memory": f"{mem} MiB", "used_mib": int(float(used)), "count": len(out)}


def clean_gpu() -> None:
    """起服务前：上次没关掉的 vLLM 先关掉，等显存放出来（最多 3 分钟）；还被占着就停下
    （否则新服务会因显存不够起不来，被误判为不可行）。"""
    for pattern in ("vllm serve", "EngineCore"):
        if run_cmd(["pgrep", "-f", pattern], check=False, quiet=True).returncode == 0:
            log(f"还有上次没关掉的 vLLM 进程（{pattern}），先关掉")
            run_cmd(["pkill", "-f", pattern], check=False, quiet=True)
            time.sleep(20)
            run_cmd(["pkill", "-9", "-f", pattern], check=False, quiet=True)
    for _ in range(18):
        used = gpu_info()["used_mib"]
        if used <= 1024:
            return
        time.sleep(10)
    raise SystemExit(f"显存一直被占着 {used} MiB：请在「我的 Notebook」里把实例停掉再启动，然后重新运行")


def pip_env() -> dict:
    return dict(os.environ, PIP_CACHE_DIR=wpath("pip_cache"), PIP_DISABLE_PIP_VERSION_CHECK="1")


def freeze(pip: list) -> list:
    """装了哪些包、什么版本（不含 pip、setuptools 本身：它们不影响抽取，版本随 Python 自带的走）。"""
    return sorted(run_cmd(pip + ["freeze"], quiet=True).stdout.split())


def make_venv(home: str) -> list:
    """建环境，返回装包用的 pip 命令。镜像的 Python 可能没带 ensurepip：依次试 venv、virtualenv、
    不带 pip 的 venv 加系统 pip 的 --python。"""
    py = os.path.join(home, "bin", "python")
    for cmd in ([sys.executable, "-m", "venv", home], [sys.executable, "-m", "virtualenv", "-q", home]):
        if run_cmd(cmd, check=False, quiet=True).returncode == 0 and \
                run_cmd([py, "-m", "pip", "--version"], check=False, quiet=True).returncode == 0:
            return [py, "-m", "pip"]
        shutil.rmtree(home, ignore_errors=True)
    run_cmd([sys.executable, "-m", "venv", "--without-pip", home])
    pip = [sys.executable, "-m", "pip", "--python", py]
    run_cmd(pip + ["--version"], quiet=True)
    return pip


def venv_home(name: str) -> str:
    """环境放本地盘（快，关机清空，每次按记下的版本重装）；本地盘剩不到 15 GB 就放持久化盘。"""
    base = VENVS
    probe = base
    while not os.path.exists(probe):
        probe = os.path.dirname(probe)
    if shutil.disk_usage(probe).free < 15e9 and not os.path.exists(os.path.join(base, name, ".t55_ok")):
        base = wpath("venvs")
    return os.path.join(base, name)


def ensure_venv(name: str, pins: list) -> tuple:
    """建环境，装写定的版本；第一次装完把实际版本记在 /mnt/workspace，以后按记下的版本原样重装。
    返回 (python, pip 命令)。"""
    home = venv_home(name)
    py, ok = os.path.join(home, "bin", "python"), os.path.join(home, ".t55_ok")
    lock = wpath(f"{name}_freeze.txt")
    if os.path.exists(ok):
        return py, json.loads(io.open(ok, encoding="utf-8").read())["pip"]
    shutil.rmtree(home, ignore_errors=True)                 # 上次装到一半的不要
    log(f"建 {name} 环境（{home}），装包要几分钟")
    pip = make_venv(home)
    if os.path.exists(lock):
        run_logged(pip + ["install", "-r", lock], f"pip_{name}", pip_env())
    else:
        try:
            run_logged(pip + ["install"] + pins, f"pip_{name}", pip_env())
        except SystemExit as error:                # 默认源没有这个版本时，再试一次官方 PyPI
            log(f"默认源装不上，改用官方 PyPI：{str(error)[-300:]}")
            run_logged(pip + ["install", "--index-url", "https://pypi.org/simple"] + pins, f"pip_{name}_pypi", pip_env())
        with io.open(lock, "w", encoding="utf-8") as f:
            f.write("\n".join(freeze(pip)) + "\n")
    io.open(ok, "w", encoding="utf-8").write(json.dumps({"pip": pip, "at": stamp()}))
    return py, pip


def server_python() -> tuple:
    """镜像自带的 vLLM 正好是写定的版本就直接用，否则在本地盘建环境装它。返回 (python, vllm 命令, pip 命令)。"""
    p = run_cmd([sys.executable, "-c", "import vllm; print(vllm.__version__)"], check=False, quiet=True)
    if p.returncode == 0 and p.stdout.strip() == VLLM_VERSION and shutil.which("vllm"):
        log(f"用镜像自带的 vLLM {VLLM_VERSION}")
        return sys.executable, shutil.which("vllm"), [sys.executable, "-m", "pip"]
    py, pip = ensure_venv("vllm", [f"vllm=={VLLM_VERSION}"])
    got = run_cmd([py, "-c", "import vllm; print(vllm.__version__)"], quiet=True).stdout.strip().splitlines()[-1]
    if got != VLLM_VERSION:
        raise SystemExit(f"vLLM 版本是 {got}，计划写定 {VLLM_VERSION}")
    return py, os.path.join(os.path.dirname(py), "vllm"), pip


def env_guard(gpu: dict, server_pip: list, client_pip: list) -> dict:
    """第一次开机记下显卡型号和两个环境的全部包版本；以后每次核对，型号或包版本不同就停（驱动版本不同只记下）。"""
    rec = {"gpu": gpu["name"], "gpu_count": gpu["count"], "server_freeze": freeze(server_pip), "client_freeze": freeze(client_pip),
           "python": sys.version.split()[0]}
    first = load_json(wpath("env_first.json"))
    if first is None:
        save_json(wpath("env_first.json"), {**rec, "driver": gpu["driver"], "recorded_at": stamp()})
        return rec
    diff = [k for k in rec if first.get(k) != rec[k]]
    if diff:
        raise SystemExit(f"这次开机的环境和第一次不同：{diff}。按计划同一对模型要在同一种卡、同一套软件上跑，先停下。")
    if first.get("driver") != gpu["driver"]:
        log(f"注意：显卡驱动 {gpu['driver']}，第一次是 {first.get('driver')}（只记下，不停）")
    return rec


def ensure_model(tag: str) -> str:
    """从魔搭的 Qwen 官方仓库下载到 /mnt/workspace，逐个文件核对大小和 sha256（核对过的记下，没变就不再算）。"""
    m = MODELS[tag]
    d = wpath("models", tag)
    ok_path = os.path.join(d, ".t55_verified.json")
    verified = load_json(ok_path, {})

    def good(p, size, digest):
        f = os.path.join(d, p)
        if not os.path.exists(f) or os.path.getsize(f) != size:
            return False
        key = f"{size}:{os.path.getmtime(f)}"
        if verified.get(p) != f"{key}:{digest}":
            if sha256_file(f) != digest:
                return False
            verified[p] = f"{key}:{digest}"
            save_json(ok_path, verified)
        return True
    missing = [p for p, (s, _) in m["files"].items()
               if not os.path.exists(os.path.join(d, p)) or os.path.getsize(os.path.join(d, p)) != s]
    if missing:
        need = sum(m["files"][p][0] for p in missing)
        free = shutil.disk_usage(WORK).free
        log(f"下载 {m['repo']}（魔搭官方仓库）到 {d}：缺 {len(missing)} 个文件共 {need / 1e9:.1f} GB，持久化盘还剩 {free / 1e9:.1f} GB")
        if free < need + 2e9:
            raise SystemExit("持久化盘（/mnt/workspace）空间不够，先停下")
        os.makedirs(d, exist_ok=True)

        def got():
            return f"已下 {sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(d) for f in fs) / 1e9:.1f} GB"
        cli = [shutil.which("modelscope")] if shutil.which("modelscope") else [sys.executable, "-m", "modelscope.cli.cli"]
        run_logged(cli + ["download", "--model", m["repo"], "--local_dir", d], f"download_{tag}", progress=got)
    log(f"核对 {m['repo']} 的 {len(m['files'])} 个文件（大小和 sha256）")
    bad = [p for p, (s, h) in m["files"].items() if not good(p, s, h)]
    if bad:
        raise SystemExit(f"{m['repo']} 有文件和计划里记的不一致：{bad}。魔搭上的权重可能改过，先停下，不要混用。")
    return d


def vllm_env() -> tuple:
    """vLLM 子进程的环境：不继承镜像预设的 VLLM_* 变量（魔搭镜像设了 VLLM_USE_MODELSCOPE=True，vLLM 就去导入
    它的环境里没有的 modelscope；模型从本地目录读，用不到），服务的设置只由开关决定。返回 (环境, 去掉的变量名)。"""
    removed = sorted(k for k in os.environ if k.startswith("VLLM_"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("VLLM_")}
    env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", VLLM_NO_USAGE_STATS="1", DO_NOT_TRACK="1")
    return env, removed


def cli_flags(vllm_cmd: str, server_py: str) -> set:
    """这一版 vLLM 认哪些开关：先看 `vllm serve --help=all`，没有就看 EngineArgs 的字段名。"""
    env = vllm_env()[0]
    p = run_cmd([vllm_cmd, "serve", "--help=all"], env=env, check=False, quiet=True)
    flags = set(re.findall(r"--[a-z0-9][a-z0-9-]+", p.stdout))
    if flags:
        return flags
    p = run_cmd([server_py, "-c", "import dataclasses, json; from vllm.engine.arg_utils import EngineArgs; "
                 "print(json.dumps([f.name for f in dataclasses.fields(EngineArgs)]))"], env=env, check=False, quiet=True)
    try:
        names = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return set()
    return {"--" + n.replace("_", "-") for n in names} | {"--no-" + n.replace("_", "-") for n in names}


def server_args(tag: str, model_dir: str, max_len: int, flags: set) -> list:
    m = MODELS[tag]
    args = ["serve", model_dir, "--served-model-name", m["repo"], "--host", "127.0.0.1", "--port", str(PORT),
            "--dtype", "bfloat16", "--max-model-len", str(max_len), "--gpu-memory-utilization", str(GPU_MEMORY_UTILIZATION),
            "--generation-config", "vllm", "--seed", "0", "--enable-auto-tool-choice", "--tool-call-parser", m["parser"]]
    if "--no-enable-prefix-caching" in flags:      # 前缀缓存会让同一段提示的数值依赖先后顺序：关掉
        args.append("--no-enable-prefix-caching")
    if m["lm_only"] and "--language-model-only" in flags:    # Qwen3.5 只加载语言模型，不加载视觉编码器
        args.append("--language-model-only")
    return args


MEMORY_RE = re.compile(r"CUDA out of memory|OutOfMemoryError|No available memory for the cache blocks|"
                       r"larger than the maximum number of tokens that can be stored in KV cache|"
                       r"insufficient (GPU )?memory|not enough (GPU )?memory", re.IGNORECASE)
UNSUPPORTED_RE = re.compile(r"architectures? .{0,80}(are|is) not supported|not supported by vLLM|unsupported model", re.IGNORECASE)


def wait_ready(proc, timeout_s: int = 2700) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        if proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(f"{BASE_URL}/models", timeout=5) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(10)
    return False


def start_server(tag: str, vllm_cmd: str, server_py: str, state: dict):
    """起 vLLM（只听 127.0.0.1）。返回 (进程, 失败原因)：原因是 memory（显存不够）、unsupported（这版 vLLM 跑不了这个模型）
    或 error（别的问题，要修，不算不可行）。第一次起不来、原因是显存，就按计划改用 8192 再试一次；
    这个长度一经定下，所有模型都用它。"""
    model_dir = ensure_model(tag)
    flags = cli_flags(vllm_cmd, server_py)
    env, removed = vllm_env()
    if removed:
        log(f"vLLM 不继承镜像预设的 {', '.join(removed)}（服务设置只由开关决定）")
    tries =[state["max_model_len"]] if "max_model_len" in state else [MAX_MODEL_LEN, MAX_MODEL_LEN_FALLBACK]
    reason = "error"
    for max_len in tries:
        clean_gpu()
        args = server_args(tag, model_dir, max_len, flags)
        log_path = wpath("logs", f"vllm_{tag}_{datetime.datetime.now().strftime('%m%d_%H%M%S')}.log")
        log(f"起 vLLM {VLLM_VERSION}：{MODELS[tag]['repo']}，max-model-len {max_len}（日志 {log_path}；第一次要编译，约 5–15 分钟）")
        sink = io.open(log_path, "w", encoding="utf-8")
        proc = subprocess.Popen([vllm_cmd] + args, env=env, stdout=sink, stderr=subprocess.STDOUT)
        if wait_ready(proc):
            state.setdefault("max_model_len", max_len)
            info = {"vllm": VLLM_VERSION, "args": [MODELS[tag]["repo"] if a == model_dir else a for a in args],
                    "gpu": gpu_info()["name"], "max_model_len": max_len, "started_at": stamp()}
            save_json(wpath(f"server_info_{tag}.json"), info)
            log("vLLM 已就绪：" + " ".join(info["args"]))
            return proc, None
        stop_server(proc)
        sink.close()
        text = io.open(log_path, encoding="utf-8", errors="replace").read()[-8000:]     # 只看出错的那一段
        reason = "unsupported" if UNSUPPORTED_RE.search(text) else "memory" if MEMORY_RE.search(text) else "error"
        log(f"vLLM 没起来（max-model-len {max_len}，判为 {reason}）。日志最后一段：\n{text[-2500:]}")
        if reason != "memory":
            break
    return None, reason


def stop_server(proc) -> None:
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=120)
        except subprocess.TimeoutExpired:
            proc.kill()
    time.sleep(5)


def client_step(client_py: str, tag: str, data: str, label: str, pass_no: int, limit: int | None = None) -> int:
    cmd = [client_py, "-u", os.path.abspath(__file__), "--client", "--tag", tag, "--data", data, "--label", label,
           "--pass", str(pass_no), "--runs-dir", wpath("runs"), "--server-info", wpath(f"server_info_{tag}.json"),
           "--concurrency", str(CONCURRENCY)] + (["--limit", str(limit)] if limit else [])
    return stream_cmd(cmd, log_path=wpath("logs", "client.log"))


def pilot_stats(tag: str) -> dict:
    """试跑（NYC 前 32 份读两遍）：第一遍成功几份、两遍都成功且技能逐字相同的有几份。不算、不打印任何技能。"""
    docs = load_docs("nyc", PILOT_N)
    a, b = (attempts(wpath("runs", f"pilot_{tag}_{x}.jsonl")) for x in "ab")
    rows = {}
    for x in "ab":
        p = wpath("runs", f"pilot_{tag}_{x}.jsonl")
        rows[x] = {}
        if os.path.exists(p):
            for line in io.open(p, encoding="utf-8"):
                if line.strip():
                    r = json.loads(line)
                    if r.get("status") == "succeeded":
                        rows[x][r["record_id"]] = r["skills"]
    both = [d["record_id"] for d in docs if d["record_id"] in rows["a"] and d["record_id"] in rows["b"]]
    return {"n": len(docs), "done_a": sum(d["record_id"] in a for d in docs), "done_b": sum(d["record_id"] in b for d in docs),
            "ok_a": len(rows["a"]), "ok_b": len(rows["b"]), "both_ok": len(both),
            "identical": sum(rows["a"][i] == rows["b"][i] for i in both)}


def feasibility(stats: dict, sec_per_doc: float, n_docs: int) -> tuple:
    projected = sec_per_doc * n_docs / 3600
    ok = stats["ok_a"] >= PILOT_MIN_OK and projected <= MAX_PROJECTED_H
    why = [] if ok else ([f"第一遍只成功 {stats['ok_a']}/{stats['n']}（要 ≥ {PILOT_MIN_OK}）"] if stats["ok_a"] < PILOT_MIN_OK else []) + \
        ([f"预计要 {projected:.1f} 小时（上限 {MAX_PROJECTED_H:g}）"] if projected > MAX_PROJECTED_H else [])
    return ok, round(projected, 2), why


def run_model(tag: str, new: bool, state: dict, client_py: str, server_py: str, vllm_cmd: str) -> str:
    """一个模型：起服务 → 试跑与可行性判定（只判一次）→ 各 label 第一遍 → 第二遍。返回 done / infeasible / stopped。"""
    jobs = labels_for(tag, new)
    pilot_done = state.get("pilot", {}).get(tag, {}).get("decided")
    todo = [(d, l) for d, l in jobs if not label_complete(load_docs(d), attempts(wpath("runs", f"{l}.jsonl")))]
    if pilot_done and not state["pilot"][tag]["feasible"]:
        return "infeasible"
    if pilot_done and not todo:
        return "done"
    proc, reason = start_server(tag, vllm_cmd, server_py, state)
    save_json(wpath("state.json"), state)
    if proc is None:
        if reason == "error":                           # 环境或设置的问题：要修，不判不可行
            return "stopped"
        why = "显存不够（12288、8192 都试过）" if reason == "memory" else "这版 vLLM 不支持这个模型"
        state.setdefault("pilot", {})[tag] = {"decided": stamp(), "feasible": False, "why": [f"vLLM 起不来：{why}"]}
        save_json(wpath("state.json"), state)
        return "infeasible"
    try:
        if not pilot_done:
            log(f"试跑 {MODELS[tag]['repo']}：NYC 前 {PILOT_N} 份读两遍")
            n0 = sum(1 for _ in attempts(wpath("runs", f"pilot_{tag}_a.jsonl")))
            t0 = time.time()
            if client_step(client_py, tag, "nyc", f"pilot_{tag}_a", 1, PILOT_N) != 0:
                return "stopped"
            sec, n1 = time.time() - t0, sum(1 for _ in attempts(wpath("runs", f"pilot_{tag}_a.jsonl")))
            if n1 > n0:
                state.setdefault("pilot_timing", {})[tag] = sec / (n1 - n0)
                save_json(wpath("state.json"), state)
            if client_step(client_py, tag, "nyc", f"pilot_{tag}_b", 1, PILOT_N) != 0:
                return "stopped"
            stats = pilot_stats(tag)
            n_docs = sum(len(load_docs(d)) for d, _ in jobs)
            ok, projected, why = feasibility(stats, state["pilot_timing"][tag], n_docs)
            state.setdefault("pilot", {})[tag] = {**stats, "sec_per_doc": round(state["pilot_timing"][tag], 2),
                                                  "projected_h": projected, "feasible": ok, "why": why, "decided": stamp()}
            save_json(wpath("state.json"), state)
            log(f"试跑结果：第一遍成功 {stats['ok_a']}/{stats['n']}，两遍都成功 {stats['both_ok']} 份里逐字相同 {stats['identical']} 份；"
                f"每份约 {state['pilot_timing'][tag]:.1f} 秒，这个模型全部约 {projected:.1f} 小时 → {'可行' if ok else '不可行：' + '；'.join(why)}")
            if not ok:
                return "infeasible"
        for pass_no in (1, 2):
            for data, label in jobs:
                docs, att = load_docs(data), attempts(wpath("runs", f"{label}.jsonl"))
                n = len(select_docs(docs, att, pass_no))
                if n:
                    log(f"{label}：第 {pass_no} 遍，{n} 份")
                    if client_step(client_py, tag, data, label, pass_no) != 0:
                        return "stopped"
        return "done"
    finally:
        stop_server(proc)


def summary() -> list:
    out = []
    for f in sorted(os.listdir(wpath("runs"))) if os.path.isdir(wpath("runs")) else []:
        if f.endswith(".jsonl"):
            att = attempts(wpath("runs", f))
            ok = sum("succeeded" in v for v in att.values())
            out.append(f"{f[:-6]}: {len(att)} 份试过，{ok} 份成功，{sum(len(v) >= 2 and 'succeeded' not in v for v in att.values())} 份两次都失败")
    return out


def pack() -> str:
    """把结果和记录打成一个 zip 放在 /mnt/workspace 根目录，在左侧文件栏右键下载。"""
    with zipfile.ZipFile(RESULTS_ZIP, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _dirs, files in os.walk(wpath("runs")):
            for f in files:
                p = os.path.join(root, f)
                z.write(p, os.path.join("runs", os.path.relpath(p, wpath("runs"))))
        for f in ("state.json", "env_first.json", "vllm_freeze.txt", "client_freeze.txt", "server_info_qwen35_9b.json",
                  "server_info_qwen3_8b.json", "server_info_qwen25_7b.json"):
            if os.path.exists(wpath(f)):
                z.write(wpath(f), os.path.join("records", f))
        for root, _dirs, files in os.walk(wpath("logs")):
            for f in files:
                z.write(os.path.join(root, f), os.path.join("records", "logs", f))
    return RESULTS_ZIP


def notebook() -> int:
    os.makedirs(wpath("runs"), exist_ok=True)
    log(f"T55 · Qwen 新旧两代（{RUNNER_VERSION}），工作目录 {WORK}")
    for data in DATA:                                   # 上传的数据与本机逐字相同
        if sha256_file(os.path.join(EN, DATA[data])) != DOCS_SHA[data]:
            raise SystemExit(f"{DATA[data]} 的 sha256 和计划里记的不一致")
    if sha256_file(os.path.join(W, "prompts", "english_skills_v1.md")) != PROMPT_SHA:
        raise SystemExit("英文提示 v1 的 sha256 和计划里记的不一致")
    gpu = gpu_info()
    log(f"显卡：{gpu['name']}，{gpu['memory']}，驱动 {gpu['driver']}")
    client_py, client_pip = ensure_venv("client", CLIENT_PINS)
    server_py, vllm_cmd, server_pip = server_python()
    env_guard(gpu, server_pip, client_pip)
    with io.open(wpath("sessions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"started_at": stamp(), "runner_version": RUNNER_VERSION, "gpu": gpu}, ensure_ascii=False) + "\n")
    state = load_json(wpath("state.json"), {})
    state.setdefault("pair", "main")
    save_json(wpath("state.json"), state)
    while True:
        result = None
        for tag, new in order_for(state["pair"]):
            result = run_model(tag, new, state, client_py, server_py, vllm_cmd)
            if result == "stopped":
                log("这一步停下了（原因见上面）。处理好以后再运行一次 notebook 就接着跑，已成功的会跳过。")
                return 1
            if result == "infeasible":
                break
        if result != "infeasible":
            break
        if state["pair"] == "main" and tag == "qwen35_9b":
            log("按计划：Qwen3.5-9B 在这张卡上不可行，改用备选的一对 Qwen2.5-7B-Instruct → Qwen3-8B")
            state["pair"] = "fallback"
            save_json(wpath("state.json"), state)
            continue
        log(f"按计划：{MODELS[tag]['repo']} 不可行，Qwen 这一对做不了，停下（记录已保存）")
        state["stopped"] = f"{tag} infeasible"
        save_json(wpath("state.json"), state)
        break
    for line in summary():
        log(line)
    log(f"结果已打包：{pack()}。在左侧文件栏右键这个文件 → 下载，放进本机的 paper\\data\\english\\t55_inbox\\")
    return 0


# ─── 抽取（在 client 环境里跑） ────────────────────────────────────────

T8_NAMES = ("TEMPERATURE", "VALIDATION_RETRIES", "TRANSIENT_WAITS", "RECORD", "RawLog", "_causes", "http_status",
            "transient", "describe", "wait_schedule", "now", "StopRun", "run_pool", "config_diff")
CONTEXT_RE = re.compile(r"maximum context length|longer than the maximum|context length|max_model_len|"
                        r"max_tokens.*(too large|must be)|exceeds the model", re.IGNORECASE)


def t8_helpers():
    """把 t8_run_legacy.py 里这几个顶层定义按名字取出来执行（整个导入会接上 7 月的后端，云上没有）。"""
    import ast
    path = os.path.join(SCRIPTS, "t8_run_legacy.py")
    tree = ast.parse(io.open(path, encoding="utf-8").read(), path)
    keep = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = {node.name}
        elif isinstance(node, ast.Assign):
            names = {n.id for t in node.targets for n in ast.walk(t) if isinstance(n, ast.Name)}
        else:
            continue
        if names & set(T8_NAMES):
            keep.append(node)
    ns = {"__name__": "t8_helpers"}
    exec("import asyncio, collections, contextvars, datetime, io, json, os", ns)   # noqa: S102  它们用到的模块
    exec(compile(ast.Module(body=keep, type_ignores=[]), path, "exec"), ns)       # noqa: S102
    missing = [n for n in T8_NAMES if n not in ns]
    if missing:
        raise SystemExit(f"t8_run_legacy.py 里找不到 {missing}")
    return types.SimpleNamespace(**{n: ns[n] for n in T8_NAMES})


def load_t43():
    spec = importlib.util.spec_from_file_location("t43_english", os.path.join(SCRIPTS, "t43_english.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def qwen_model(repo: str, base_url: str = BASE_URL, http_client=None, raw_log=None):
    """照 t8.zhipu_model：OpenAI 兼容客户端（超时放宽、不自动重试、直连、记原始回复），$defs 展开、不带 title、
    不加 strict、tool_choice=auto；extra_body 只有关思考这一项。"""
    from openai import AsyncOpenAI, DefaultAsyncHttpxClient
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.profiles import InlineDefsJsonSchemaTransformer, merge_profile
    from pydantic_ai.profiles.openai import OpenAIModelProfile
    from pydantic_ai.providers.openai import OpenAIProvider

    hooks = {"response": [raw_log]} if raw_log else {}
    client = AsyncOpenAI(base_url=base_url, api_key="EMPTY", timeout=TIMEOUT_SECONDS, max_retries=0,
                         http_client=http_client or DefaultAsyncHttpxClient(trust_env=False, event_hooks=hooks))

    class InlineDefsNoTitles(InlineDefsJsonSchemaTransformer):
        def transform(self, schema):                    # 与 t8 相同：展开时不带类型名
            schema.pop("title", None)
            return schema

    provider = OpenAIProvider(openai_client=client)
    profile = merge_profile(provider.model_profile(repo),
                            OpenAIModelProfile(openai_supports_tool_choice_required=False, json_schema_transformer=InlineDefsNoTitles,
                                               openai_supports_strict_tool_definition=False))
    return OpenAIChatModel(repo, provider=provider, profile=profile, settings={"extra_body": EXTRA_BODY})


def error_text(error) -> str:
    from pydantic_ai.exceptions import ModelHTTPError
    cur, parts = error, []
    while cur is not None:
        parts.append(str(cur.body) if isinstance(cur, ModelHTTPError) else str(cur))
        cur = cur.__cause__ or cur.__context__
    return " ".join(parts)


async def run_docs_local(agent, docs, out_path, t8, sleep=asyncio.sleep, concurrency: int = 1) -> dict:
    """照 t43.run_docs：校验失败记为这一条失败；连不上、超时、5xx 等一会儿再试，等够了就停下（不记失败）。
    本机 vLLM 另有两条：超出上下文长度记为这一条失败；其余 4xx 是设置问题，整批停下。"""
    from pydantic_ai.exceptions import UnexpectedModelBehavior
    stats = {"skipped_already_done": 0, "succeeded": 0, "failed": 0, "transient_retries": 0}

    async def one(doc):
        waits = t8.wait_schedule(False)
        while True:
            try:
                res = await agent.run(doc["text"])
            except Exception as error:   # noqa: BLE001  分类处理
                status = t8.http_status(error)
                if status == 400 and CONTEXT_RE.search(error_text(error)):
                    print(f"  {doc['record_id']} 抽取失败：超出上下文长度", flush=True)
                    return {"record_id": doc["record_id"], "status": "failed", "error": str(error)[:500]}
                if status is not None and 400 <= status < 500 and status != 429:
                    raise t8.StopRun(f"vLLM 拒绝了请求（{t8.describe(error)}），后面的也会一样：先停下") from None
                if t8.transient(error):
                    wait = next(waits, None)
                    if wait is None and status is not None and status >= 500:   # 服务还在、只有这一条一直 5xx：这一条的问题
                        print(f"  {doc['record_id']} 抽取失败：等了 {len(t8.TRANSIENT_WAITS)} 次仍是 {t8.describe(error)}", flush=True)
                        return {"record_id": doc["record_id"], "status": "failed", "error": str(error)[:500]}
                    if wait is None:
                        raise t8.StopRun(f"{doc['record_id']} 等了 {len(t8.TRANSIENT_WAITS)} 次仍不行（{t8.describe(error)}），"
                                         "先停下。再运行一次 notebook 会接着跑。") from None
                    stats["transient_retries"] += 1
                    print(f"  {doc['record_id']}：{t8.describe(error)}，{wait} 秒后重试", flush=True)
                    await sleep(wait)
                    continue
                if not isinstance(error, UnexpectedModelBehavior) and status is None:
                    raise
                print(f"  {doc['record_id']} 抽取失败：{str(error)[:200]}", flush=True)
                return {"record_id": doc["record_id"], "status": "failed", "error": str(error)[:500]}
            usage = res.usage() if callable(res.usage) else res.usage
            return {"record_id": doc["record_id"], "status": "succeeded",
                    "skills": [s.model_dump() for s in res.output.skills],
                    "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}
    await t8.run_pool(docs, one, out_path, stats, concurrency)
    return stats


def fingerprint(label: str, tag: str, data: str, server: dict, t8, t43, concurrency: int) -> dict:
    import openai
    import pydantic_ai
    return {"label": label, "runner_version": RUNNER_VERSION, "model_name": MODELS[tag]["repo"], "model_tag": tag,
            "model_files_sha256": manifest_digest(tag), "endpoint": "vllm 127.0.0.1",
            "server": {"vllm": server["vllm"], "args": server["args"], "gpu": server["gpu"]},
            "prompt_file": "prompts/english_skills_v1.md",
            "prompt_sha256": hashlib.sha256(t43.prompt_text().encode("utf-8")).hexdigest(),
            "request": {"temperature": t8.TEMPERATURE, "extra_body": EXTRA_BODY, "tool_choice": "auto",
                        "output": "tool final_result", "validation_retries": t8.VALIDATION_RETRIES,
                        "timeout_seconds": TIMEOUT_SECONDS, "concurrency": concurrency},
            "versions": {"pydantic_ai": pydantic_ai.__version__, "openai": openai.__version__},
            "docs": f"data/english/{DATA[data]}", "docs_sha256": DOCS_SHA[data]}


async def client_run(a) -> int:
    t8, t43 = t8_helpers(), load_t43()
    server = load_json(a.server_info)
    docs = load_docs(a.data, a.limit)
    out = os.path.join(a.runs_dir, f"{a.label}.jsonl")
    todo = select_docs(docs, attempts(out), a.pass_no)
    fp = fingerprint(a.label, a.tag, a.data, server, t8, t43, a.concurrency)
    meta = os.path.join(a.runs_dir, f"{a.label}.meta.json")
    if os.path.exists(meta):
        diff = t8.config_diff(load_json(meta), fp)          # 并发数、脚本版本不算配置变了
        if diff:
            raise SystemExit(f"{a.label} 已有结果，但配置变了：{diff}。不要混在一起。")
    else:
        save_json(meta, {**fp, "started_at": t8.now()})
    os.makedirs(os.path.join(a.runs_dir, "_sessions"), exist_ok=True)
    with io.open(os.path.join(a.runs_dir, "_sessions", f"{a.label}.sessions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"started_at": t8.now(), "runner_version": RUNNER_VERSION, "concurrency": a.concurrency,
                            "pass": a.pass_no, "limit": a.limit, "todo": len(todo)}) + "\n")
    if not todo:
        return 0
    raw_log = t8.RawLog(os.path.join(a.runs_dir, "_raw", a.label))
    agent = t43.make_agent(qwen_model(MODELS[a.tag]["repo"], raw_log=raw_log), t8)
    print(f"{MODELS[a.tag]['repo']} · 英文提示 v1 · 第 {a.pass_no} 遍 {len(todo)} 份 → {a.label}.jsonl · 并发 {a.concurrency}", flush=True)
    stats = await run_docs_local(agent, todo, out, t8, concurrency=a.concurrency)
    print("完成：", stats, flush=True)
    return 0


# ─── 本机：打包上传文件、收回结果 ───────────────────────────────────────

BUNDLE_FILES = ["scripts/paths.py", "scripts/t43_english.py", "scripts/t8_run_legacy.py", "scripts/t55_qwen_pair.py",
                "prompts/english_skills_v1.md"] + [f"data/english/{f}" for f in DATA.values()]

NOTEBOOK_CELLS = [
    ("markdown", "# T55 · Qwen 新旧两代（Qwen3-8B → Qwen3.5-9B）\n\n"
                 "1. 把 `t55_bundle.zip` 和这个 notebook 上传到左侧文件栏的同一个文件夹（默认的根目录就行）。\n"
                 "2. 点上方菜单 Run → Run All Cells。第一次要装环境、下载两个模型（约 36 GB），然后按计划依次跑，"
                 "全部约 5–8 小时。\n"
                 "3. 跑的时候这个页面别关。中途被关机（每次开机最长 10 小时，闲置 1 小时也会关），重新开机后再点一次 Run All 就接着跑。\n"
                 "4. 全部跑完会生成 `t55_results.zip`：在左侧文件栏右键它 → Download。"),
    ("code", "import glob, os, shutil, subprocess, sys, zipfile\n"
             "WORK = '/mnt/workspace/qwen_pair'\n"
             "found = sorted(set(glob.glob(os.path.join(os.getcwd(), 't55_bundle*.zip')) + glob.glob('/mnt/workspace/t55_bundle*.zip')),"
             " key=os.path.getmtime)\n"
             "assert found, '找不到 t55_bundle.zip：请把它上传到和这个 notebook 同一个文件夹'\n"
             "bundle = os.path.join(WORK, 'bundle')\n"
             "shutil.rmtree(bundle, ignore_errors=True)\n"
             "os.makedirs(bundle)\n"
             "with zipfile.ZipFile(found[-1]) as z:\n"
             "    z.extractall(bundle)\n"
             "print('已解压', found[-1])\n"
             "script = os.path.join(bundle, 'paper', 'scripts', 't55_qwen_pair.py')\n"
             "p = subprocess.Popen([sys.executable, '-u', script, '--notebook'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,"
             " text=True, bufsize=1)\n"
             "for line in p.stdout:\n"
             "    print(line, end='')\n"
             "print('退出码', p.wait())\n"),
]


def notebook_json() -> dict:
    cells = []
    for kind, src in NOTEBOOK_CELLS:
        cell = {"cell_type": kind, "metadata": {}, "source": src.splitlines(keepends=True)}
        if kind == "code":
            cell.update(execution_count=None, outputs=[])
        cells.append(cell)
    return {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                         "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 4}   # 4.4 不要求单元 id


def make_bundle(outdir: str) -> int:
    os.makedirs(outdir, exist_ok=True)
    manifest = {}
    zpath = os.path.join(outdir, "t55_bundle.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in BUNDLE_FILES:
            src = os.path.join(W, *rel.split("/"))
            data = open(src, "rb").read()
            if rel.endswith((".py", ".md")):
                data = data.replace(b"\r\n", b"\n")          # 云上是 Linux；内容和哈希不因换行改变（提示词按 LF 读）
            z.writestr(f"paper/{rel}", data)
            manifest[f"paper/{rel}"] = hashlib.sha256(data).hexdigest()
        z.writestr("MANIFEST.json", json.dumps({"runner_version": RUNNER_VERSION, "files": manifest}, indent=1))
    with io.open(os.path.join(outdir, "run_qwen_pair.ipynb"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(notebook_json(), f, ensure_ascii=False, indent=1)
    print(f"已写出 {zpath}（{os.path.getsize(zpath) / 1e6:.1f} MB）和 run_qwen_pair.ipynb")
    for k, v in manifest.items():
        print(f"  {v[:16]}  {k}")
    return 0


def import_results(zpath: str) -> int:
    """云上的结果放进 data/english/runs/（各 label 的 jsonl、meta、_sessions、_raw），记录放 data/english/runs/_t55/。
    已有同名文件时只接受内容完全相同的，不覆盖。"""
    dest = os.path.join(EN, "runs")
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        bad = [n for n in names if n.startswith("/") or ".." in n.split("/")]
        if bad:
            raise SystemExit(f"压缩包里有不安全的路径：{bad[:3]}")
        plan = []
        for n in names:
            if n.endswith("/"):
                continue
            if n.startswith("runs/"):
                target = os.path.join(dest, *n[len("runs/"):].split("/"))
            elif n.startswith("records/"):
                target = os.path.join(dest, "_t55", *n[len("records/"):].split("/"))
            else:
                continue
            data = z.read(n)
            if os.path.exists(target) and open(target, "rb").read() != data:
                raise SystemExit(f"{target} 已存在且内容不同：先看清楚再处理，不覆盖")
            plan.append((target, data))
    for target, data in plan:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(data)
    print(f"已放好 {len(plan)} 个文件到 {os.path.relpath(dest, W)}")
    return 0


# ─── 自检（本机，离线） ───────────────────────────────────────────────

async def self_test() -> int:
    import httpx
    t8h = t8_helpers()
    t43 = load_t43()
    t8 = None
    try:                                                  # 本机能导入真的 t8：逐个核对取出来的定义与它相同
        spec = importlib.util.spec_from_file_location("t8_run_legacy", os.path.join(SCRIPTS, "t8_run_legacy.py"))
        t8 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(t8)
    except SystemExit:
        t8 = None
    if t8 is not None:
        for n in T8_NAMES:
            a, b = getattr(t8h, n), getattr(t8, n)
            if callable(a) and hasattr(a, "__code__"):
                assert a.__code__.co_code == b.__code__.co_code, n
            elif isinstance(a, type):
                assert a.__name__ == b.__name__ and set(vars(a)) == set(vars(b)), n
            elif n != "RECORD":
                assert a == b, n
        assert (t8h.TEMPERATURE, t8h.VALIDATION_RETRIES) == (0.0, 2)

    # 请求体：除模型名和 extra_body 外，与 GLM-4.7 的请求逐字相同
    reply = {"id": "x", "object": "chat.completion", "created": 0, "model": "m", "choices": [{"index": 0, "finish_reason": "tool_calls",
             "message": {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {
                 "name": "final_result", "arguments": json.dumps({"skills": [{"name": "Python", "evidence": "We need Python"}]})}}]}}],
             "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}
    seen = {}

    def capture(key):
        def handler(request):
            seen.setdefault(key, []).append(json.loads(request.content))
            return httpx.Response(200, json=reply)
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))
    text = "We need Python and teamwork."
    if t8 is not None:
        glm = t43.make_agent(t8.zhipu_model("glm-4.7-flash", "x", http_client=capture("glm")), t8h)
        await glm.run(text)
    qwen = t43.make_agent(qwen_model("Qwen/Qwen3.5-9B", http_client=capture("qwen")), t8h)
    res = await qwen.run(text)
    assert res.output.skills[0].name == "Python"
    q = seen["qwen"][0]
    assert q["chat_template_kwargs"] == {"enable_thinking": False} and q["tool_choice"] == "auto" and q["temperature"] == 0.0, q
    tool = q["tools"][0]["function"]
    assert tool["name"] == "final_result" and "strict" not in tool and "$defs" not in json.dumps(tool) and "title" not in tool["parameters"]
    assert q["messages"][0] == {"role": "system", "content": t43.prompt_text().strip()} and q["messages"][1]["content"] == text
    if t8 is not None:
        g = seen["glm"][0]
        drop = {"model", "do_sample", "thinking", "chat_template_kwargs"}
        assert {k: v for k, v in g.items() if k not in drop} == {k: v for k, v in q.items() if k not in drop}, (g, q)
        assert g["model"] == "glm-4.7-flash" and q["model"] == "Qwen/Qwen3.5-9B"

    # 出错的分法：超出上下文长度 → 这一条失败；503 → 等一会儿再试；格式一直不对 → 这一条失败；其余 400 → 整批停下
    calls = {"n": 0}

    def scripted(request):
        rid = json.loads(request.content)["messages"][1]["content"]
        calls["n"] += 1
        if rid == "long":
            return httpx.Response(400, json={"object": "error", "message": "This model's maximum context length is 12288 tokens. "
                                             "However, you requested 13000 tokens.", "type": "BadRequestError", "code": 400})
        if rid == "busy" and calls.setdefault("busy", 0) == 0:
            calls["busy"] = 1
            return httpx.Response(503, json={"object": "error", "message": "overloaded"})
        if rid == "junk":
            return httpx.Response(200, json={**reply, "choices": [{"index": 0, "finish_reason": "stop",
                                                                   "message": {"role": "assistant", "content": "no tool"}}]})
        if rid == "config":
            return httpx.Response(400, json={"object": "error", "message": "tool_choice auto requires --enable-auto-tool-choice"})
        return httpx.Response(200, json=reply)
    waited = []

    async def no_sleep(s):
        waited.append(s)
    tmp = tempfile.mkdtemp(prefix="t55_selftest_")
    agent = t43.make_agent(qwen_model("Qwen/Qwen3-8B", http_client=httpx.AsyncClient(transport=httpx.MockTransport(scripted))), t8h)
    docs = [{"record_id": r, "text": r} for r in ("ok", "long", "busy", "junk")]
    out = os.path.join(tmp, "x.jsonl")
    stats = await run_docs_local(agent, docs, out, t8h, sleep=no_sleep, concurrency=2)
    rows = {r["record_id"]: r for r in (json.loads(l) for l in io.open(out, encoding="utf-8"))}
    assert stats["succeeded"] == 2 and stats["failed"] == 2 and stats["transient_retries"] == 1 and waited == [15], stats
    assert rows["long"]["status"] == "failed" and rows["junk"]["status"] == "failed" and rows["busy"]["status"] == "succeeded"
    assert set(rows["ok"]) == {"record_id", "status", "skills", "input_tokens", "output_tokens", "finished_at"}, rows["ok"]
    try:
        await run_docs_local(agent, [{"record_id": "config", "text": "config"}], os.path.join(tmp, "y.jsonl"), t8h, sleep=no_sleep)
        raise AssertionError("设置问题（其余 400）应当整批停下")
    except SystemExit:
        pass
    assert not os.path.exists(os.path.join(tmp, "y.jsonl")), "整批停下时不应记失败"

    def always_500(request):
        return httpx.Response(500, json={"object": "error", "message": "tool parser crashed"})
    waited.clear()
    agent500 = t43.make_agent(qwen_model("Qwen/Qwen3-8B", http_client=httpx.AsyncClient(transport=httpx.MockTransport(always_500))), t8h)
    st = await run_docs_local(agent500, [{"record_id": "dead", "text": "dead"}], os.path.join(tmp, "z.jsonl"), t8h, sleep=no_sleep)
    assert st["failed"] == 1 and waited == list(t8h.TRANSIENT_WAITS), (st, waited)

    def refused(request):
        raise httpx.ConnectError("connection refused")
    agent_down = t43.make_agent(qwen_model("Qwen/Qwen3-8B", http_client=httpx.AsyncClient(transport=httpx.MockTransport(refused))), t8h)
    try:
        await run_docs_local(agent_down, [{"record_id": "down", "text": "down"}], os.path.join(tmp, "w.jsonl"), t8h, sleep=no_sleep)
        raise AssertionError("服务连不上应当整批停下，不记失败")
    except SystemExit:
        pass
    assert not os.path.exists(os.path.join(tmp, "w.jsonl"))

    # 两次机会、试跑判定、文件核对、打包
    six = [{"record_id": f"d{i}"} for i in range(6)]
    att = {"d0": ["succeeded"], "d1": ["failed"], "d2": ["failed", "failed"], "d3": ["failed", "succeeded"]}
    assert [d["record_id"] for d in select_docs(six, att, 1)] == ["d4", "d5"]
    assert [d["record_id"] for d in select_docs(six, att, 2)] == ["d1"]
    assert not label_complete(six, att) and label_complete(six[:1] + six[2:4], att)
    assert labels_for("qwen35_9b", True)[-1] == ("nyc", "nyc_qwen35_9b_r2") and len(labels_for("qwen3_8b", False)) == 3
    assert order_for("main") == [("qwen35_9b", True), ("qwen3_8b", False)]
    assert order_for("fallback") == [("qwen3_8b", True), ("qwen25_7b", False)]
    good = {"n": 32, "ok_a": 30}
    assert feasibility(good, 3.0, 3893)[0] and not feasibility({"n": 32, "ok_a": 28}, 3.0, 3893)[0]
    assert not feasibility(good, 12.0, 3893)[0] and feasibility(good, 11.0, 3893)[1] == round(11.0 * 3893 / 3600, 2)
    for tag, m in MODELS.items():
        assert all(len(h) == 64 and s > 0 for s, h in m["files"].values()), tag
        assert sum(s for p, (s, _) in m["files"].items() if p.endswith(".safetensors")) > 14e9, tag
    assert manifest_digest("qwen35_9b") != manifest_digest("qwen3_8b")
    for data in DATA:
        assert sha256_file(os.path.join(EN, DATA[data])) == DOCS_SHA[data], data
    assert sha256_file(os.path.join(W, "prompts", "english_skills_v1.md")) in (PROMPT_SHA,) or \
        hashlib.sha256(t43.prompt_text().encode("utf-8")).hexdigest() == PROMPT_SHA
    args = server_args("qwen35_9b", "/m", 12288, {"--no-enable-prefix-caching", "--language-model-only"})
    assert args[args.index("--tool-call-parser") + 1] == "qwen3_coder" and "--language-model-only" in args
    assert "--no-enable-prefix-caching" in args and args[args.index("--generation-config") + 1] == "vllm"
    assert "--language-model-only" not in server_args("qwen3_8b", "/m", 12288, {"--language-model-only"})
    assert "--no-enable-prefix-caching" not in server_args("qwen3_8b", "/m", 12288, set())
    assert MEMORY_RE.search("torch.OutOfMemoryError: CUDA out of memory") and not MEMORY_RE.search("ImportError: libcuda")
    assert UNSUPPORTED_RE.search("Model architectures ['Qwen3_5ForConditionalGeneration'] are not supported for now")
    assert not UNSUPPORTED_RE.search("ImportError: Please install modelscope>=1.18.1 via `pip install modelscope>=1.18.1`")
    saved = dict(os.environ)
    os.environ.update(VLLM_USE_MODELSCOPE="True", VLLM_API_KEY="x")
    try:
        env, removed = vllm_env()
        assert {"VLLM_USE_MODELSCOPE", "VLLM_API_KEY"} <= set(removed) and "VLLM_USE_MODELSCOPE" not in env
        assert "VLLM_API_KEY" not in env and env["VLLM_NO_USAGE_STATS"] == "1" and env["HF_HUB_OFFLINE"] == "1"
        assert env.get("PATH") == os.environ.get("PATH")
    finally:
        os.environ.clear()
        os.environ.update(saved)
    bdir = tempfile.mkdtemp(prefix="t55_bundle_")
    make_bundle(bdir)
    with zipfile.ZipFile(os.path.join(bdir, "t55_bundle.zip")) as z:
        names = set(z.namelist())
        assert {f"paper/{r}" for r in BUNDLE_FILES} | {"MANIFEST.json"} == names, names
        assert hashlib.sha256(z.read("paper/data/english/nycjobs_docs.jsonl")).hexdigest() == DOCS_SHA["nyc"]
        assert b"\r\n" not in z.read("paper/prompts/english_skills_v1.md")
        assert hashlib.sha256(z.read("paper/prompts/english_skills_v1.md")).hexdigest() == PROMPT_SHA
    nb = json.load(io.open(os.path.join(bdir, "run_qwen_pair.ipynb"), encoding="utf-8"))
    compile("".join(nb["cells"][1]["source"]), "nb", "exec")
    flow_test()
    print("自检通过" + ("" if t8 is not None else "（没有导入真的 t8：请求体与 GLM 的逐字比较、取出的定义与原文的比较这次没做）"))
    return 0


def flow_test() -> None:
    """编排的流程，用假的服务和假的抽取走一遍：试跑 → 判定 → 第一遍 → 第二遍；中途停下再运行能接着跑；
    Qwen3.5-9B 起不来（显存）时换备选的一对；全跑完再运行一次什么都不重跑。"""
    g = globals()
    names = ("WORK", "RESULTS_ZIP", "gpu_info", "ensure_venv", "server_python", "env_guard", "start_server", "stop_server",
             "client_step")
    saved = {k: g[k] for k in names}
    calls = {"stop_once": True, "starts": 0}

    def fake_client(client_py, tag, data, label, pass_no, limit=None):
        out = wpath("runs", f"{label}.jsonl")
        todo = select_docs(load_docs(data, limit), attempts(out), pass_no)
        with io.open(out, "a", encoding="utf-8") as f:
            for i, d in enumerate(todo):
                if calls["stop_once"] and label == "nyc_qwen35_9b_r1" and i == 100:
                    calls["stop_once"] = False
                    return 1                                  # 像 StopRun：写了 100 条后整批停下
                fail = pass_no == 1 and not label.startswith("pilot") and i % 97 == 0
                f.write(json.dumps({"record_id": d["record_id"], "status": "failed" if fail else "succeeded",
                                    "skills": [] if fail else [{"name": "x", "evidence": "x"}]}) + "\n")
        return 0

    def fake_start(tag, vllm_cmd, server_py, state):
        calls["starts"] += 1
        if calls["scenario"] == "fallback" and tag == "qwen35_9b":
            return None, "memory"
        state.setdefault("max_model_len", MAX_MODEL_LEN)
        save_json(wpath(f"server_info_{tag}.json"), {"vllm": VLLM_VERSION, "args": [], "gpu": "NVIDIA A10"})
        return object(), None
    try:
        for scenario in ("main", "fallback"):
            calls["scenario"] = scenario
            g.update(WORK=tempfile.mkdtemp(prefix=f"t55_flow_{scenario}_"), client_step=fake_client, start_server=fake_start,
                     gpu_info=lambda: {"name": "NVIDIA A10", "driver": "1", "memory": "23028 MiB", "used_mib": 0, "count": 1},
                     ensure_venv=lambda name, pins: ("py", ["pip"]), server_python=lambda: ("py", "vllm", ["pip"]),
                     env_guard=lambda *a: {}, stop_server=lambda proc: None)
            g["RESULTS_ZIP"] = wpath("t55_results.zip")
            rc = notebook()
            if scenario == "main":
                assert rc == 1 and not calls["stop_once"], "第一次应在 nyc_qwen35_9b_r1 中途停下"
                rc = notebook()
            assert rc == 0
            st = load_json(wpath("state.json"))
            old, new = PAIRS[scenario]
            assert st["pair"] == scenario and st["pilot"][new]["feasible"] and st["pilot"][old]["feasible"], st
            for tag, is_new in order_for(scenario):
                for data, label in labels_for(tag, is_new):
                    att = attempts(wpath("runs", f"{label}.jsonl"))
                    assert label_complete(load_docs(data), att), label
                    assert all(v in (["succeeded"], ["failed", "succeeded"]) for v in att.values()), label
                    assert sum(v == ["failed", "succeeded"] for v in att.values()) > 0, f"{label} 应有用了第二次机会的"
            if scenario == "fallback":
                assert st["pilot"]["qwen35_9b"]["feasible"] is False and os.path.exists(wpath("runs", "nyc_qwen3_8b_r2.jsonl"))
                assert not os.path.exists(wpath("runs", "nyc_qwen35_9b_r1.jsonl"))
            n_starts = calls["starts"]
            assert notebook() == 0 and calls["starts"] == n_starts, "全跑完再运行一次，不应再起服务、重跑"
            with zipfile.ZipFile(g["RESULTS_ZIP"]) as z:
                assert "records/state.json" in z.namelist() and any(n.startswith("runs/pilot_") for n in z.namelist())
    finally:
        g.update(saved)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--self-test", action="store_true")
    p.add_argument("--make-bundle", metavar="DIR")
    p.add_argument("--import-results", metavar="ZIP")
    p.add_argument("--notebook", action="store_true", help="在魔搭 Notebook 里按计划跑完全部（可重复运行，接着跑）")
    p.add_argument("--pack", action="store_true", help="把现有结果打包（不跑）")
    p.add_argument("--client", action="store_true", help="（编排内部用）跑一个 label 的一遍")
    p.add_argument("--tag", choices=sorted(MODELS))
    p.add_argument("--data", choices=sorted(DATA))
    p.add_argument("--label")
    p.add_argument("--pass", dest="pass_no", type=int, choices=(1, 2), default=1)
    p.add_argument("--limit", type=int)
    p.add_argument("--runs-dir", default=os.path.join(EN, "runs"))
    p.add_argument("--server-info")
    p.add_argument("--concurrency", type=int, default=CONCURRENCY)
    a = p.parse_args()
    if a.self_test:
        return asyncio.run(self_test())
    if a.make_bundle:
        return make_bundle(a.make_bundle)
    if a.import_results:
        return import_results(a.import_results)
    if a.pack:
        print(pack())
        return 0
    if a.notebook:
        return notebook()
    if a.client:
        if not (a.tag and a.data and a.label and a.server_info):
            raise SystemExit("--client 需要 --tag --data --label --server-info")
        return asyncio.run(client_run(a))
    p.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
