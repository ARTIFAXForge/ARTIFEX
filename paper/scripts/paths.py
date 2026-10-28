# -*- coding: utf-8 -*-
"""论文脚本共用的路径。

仓库内的路径按本文件的位置推算，换机器、换目录都不用改。
仓库外的输入（语料快照、标注服务器归档等）每台机器不同：复制 ``paper/local_paths.example.json``
为 ``paper/local_paths.json``（已在 .gitignore 里，不入库）后填写；也可以用环境变量
``ARTIFEX_PAPER_<键名大写>`` 覆盖。

所有路径都是 str，与脚本里 os.path.join / io.open 的用法一致。
"""
from __future__ import annotations

import glob
import json
import os

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
PAPER = os.path.dirname(SCRIPTS)
REPO = os.path.dirname(PAPER)
BACKEND = os.path.join(REPO, "backend")
BACKEND_SRC = os.path.join(BACKEND, "src")
ARTIFACTS = os.path.join(PAPER, "artifacts")
DATA = os.path.join(PAPER, "data")
FIGURES = os.path.join(PAPER, "figures")
PROMPTS = os.path.join(PAPER, "prompts")

LOCAL_FILE = os.path.join(PAPER, "local_paths.json")

# 仓库外的输入：键名 → 说明（与 local_paths.example.json 一致）
EXTERNAL = {
    "corpus": "语料快照 classified_records.jsonl",
    "label_studio_db": "标注服务器的数据库导出目录（current_database）",
    "server_files": "标注服务器的文件归档（server_files）。含明文密钥：只读，绝不进 git",
    "split_4b_dir": "4B 模型训练数据的上级目录（其下有以「归」开头的子目录，内含 train/dev/test.jsonl）",
    "bge_m3_hub": "HuggingFace 缓存目录（其下有 models--BAAI--bge-m3）",
    "backend_env": "后端 .env（只在 T8 真跑时用；留空则用 <仓库>/backend/.env）",
    "model_4b_root": "4B 模型目录（其下有 hf_cache/ 里的 Qwen3.5-4B 基座和 qwen35-4b-lora/checkpoint-*）",
}


def _local() -> dict:
    try:
        with open(LOCAL_FILE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def external(key: str, default: str | None = None) -> str:
    """仓库外输入的路径：环境变量 > local_paths.json > default。

    都没有时返回一个说明性的占位路径：只有真正读取时才报错，
    这样不需要外部数据的离线自检（--self-test）在任何机器上都能跑。
    """
    if key not in EXTERNAL:
        raise KeyError(f"未登记的外部输入：{key}")
    value = os.environ.get("ARTIFEX_PAPER_" + key.upper()) or _local().get(key) or default
    return value or f"<未配置 {key}：请在 paper/local_paths.json 填写（模板见 local_paths.example.json）>"


def bge_m3_snapshot() -> str:
    hub = external("bge_m3_hub")
    snaps = glob.glob(os.path.join(hub, "models--BAAI--bge-m3", "snapshots", "*"))
    if not snaps:
        raise SystemExit(f"找不到 bge-m3 模型：{hub}（local_paths.json 的 bge_m3_hub）")
    return snaps[0]


def describe(path: str) -> str:
    """写进产出文件时用：仓库内给相对路径，仓库外只给文件名，不暴露本机目录结构。"""
    p = os.path.abspath(path)
    try:
        rel = os.path.relpath(p, REPO)
    except ValueError:  # Windows 上不同盘符
        rel = ""
    if rel and not rel.startswith(".."):
        return rel.replace(os.sep, "/")
    return os.path.basename(p.rstrip("\\/"))
