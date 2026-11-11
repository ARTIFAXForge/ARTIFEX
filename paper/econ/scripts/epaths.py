# -*- coding: utf-8 -*-
"""经济学论文脚本共用的路径。

仓库内的路径按本文件的位置推算。
CS 论文的数据（验证池、各把尺子的运行结果、T5 盲标导出）不进 git，只在负责人本机 CS 论文的工作目录里：
在 ``paper/econ/local_paths.json``（不入库）里用 ``cs_paper_root`` 指过去；不填就用本工作目录的 ``paper/``。
仓库外的输入（语料快照、标注服务器归档等）沿用 CS 论文的 ``paper/local_paths.json``。
"""
from __future__ import annotations

import json
import os

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
ECON = os.path.dirname(SCRIPTS)
PAPER = os.path.dirname(ECON)
DATA = os.path.join(ECON, "data")                    # 不入库
OUT = os.path.join(ECON, "outputs")
REGISTRY = os.path.join(ECON, "registry", "plan_sha256.txt")


def _json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


_LOCAL = _json(os.path.join(ECON, "local_paths.json"))
CS_PAPER = os.environ.get("ARTIFEX_ECON_CS_PAPER_ROOT") or _LOCAL.get("cs_paper_root") or PAPER
CS_DATA = os.path.join(CS_PAPER, "data")
_CS_LOCAL = _json(os.path.join(CS_PAPER, "local_paths.json")) or _json(os.path.join(PAPER, "local_paths.json"))


def external(key: str) -> str:
    """仓库外输入的路径：环境变量 > paper/econ/local_paths.json > CS 论文的 local_paths.json。"""
    value = os.environ.get("ARTIFEX_PAPER_" + key.upper()) or _LOCAL.get(key) or _CS_LOCAL.get(key)
    return value or f"<未配置 {key}：请在 paper/local_paths.json 或 paper/econ/local_paths.json 填写>"


CORPUS = external("corpus")
DB = external("label_studio_db")
SPLIT_4B_DIR = external("split_4b_dir")
RAW = _LOCAL.get("raw_input") or os.path.join(external("server_files"), "var", "lib", "artifex-dataset-runner", "input",
                                              "job_training_raw_balanced.json")
T5_INDEX = os.path.join(PAPER, "data", "annotation_samples", "T5_test_set_300_index.jsonl")

ANALYSIS_DATASET = os.path.join(DATA, "analysis_dataset.jsonl")
PANEL = os.path.join(DATA, "panel.jsonl")

# —— CS 论文留下的读数（只读）——
POOL_DOCS = os.path.join(CS_DATA, "t33", "pool_docs.jsonl")
CATEGORIES = os.path.join(CS_DATA, "t33", "skills_top200_categories.json")
T5_EXPORT = os.path.join(CS_DATA, "annotation_results", "T5_export_20261028-2256.json")

# 尺子：键名 → (文件, 行里放读数的键, 覆盖范围)。DeepSeek 7 月存档（ds_jul）在语料快照里，不在这张表里。
RUNS = {
    "glm53_pool": (os.path.join(CS_DATA, "t33", "glm_pool", "glm53flash_pool.jsonl"), "annotation", "pool"),
    "b4_pool": (os.path.join(CS_DATA, "model_runs", "4b_ckpt2100", "pool_r1.jsonl"), "parsed", "pool"),
    "glm53_r1": (os.path.join(CS_DATA, "t8", "runs", "glm53flash_r1.jsonl"), "annotation", "t5"),
    "glm53_r2": (os.path.join(CS_DATA, "t8", "runs", "glm53flash_r2.jsonl"), "annotation", "t5"),
    "glm47_r1": (os.path.join(CS_DATA, "t8", "runs", "glm47flash_r1.jsonl"), "annotation", "t5"),
    "ds_nov": (os.path.join(CS_DATA, "t8", "runs", "dsv4flash_samename_r1.jsonl"), "annotation", "t5"),
    "ds_nov_nothink": (os.path.join(CS_DATA, "t8", "runs", "dsv4flash_samename_nothink_r1.jsonl"), "annotation", "t5"),
    "glm53_newpipe": (os.path.join(CS_DATA, "t8", "head_runs", "glm53flash_head_r1.jsonl"), "annotation", "t5"),
    "glm53_deflevel": (os.path.join(CS_DATA, "t8", "def_runs", "glm53flash_deflevel_r1.jsonl"), "annotation", "t5"),
    "glm47_deflevel": (os.path.join(CS_DATA, "t8", "def_runs", "glm47flash_deflevel_r1.jsonl"), "annotation", "t5"),
    "b4_r1": (os.path.join(CS_DATA, "model_runs", "4b_ckpt2100", "T5_r1.jsonl"), "parsed", "t5"),
}
RULER_NAMES = {
    "human": "人工盲标", "ds_jul": "DeepSeek（7 月存档）", "glm53_pool": "GLM-5.3", "b4_pool": "蒸馏 4B",
    "glm53_r1": "GLM-5.3（第 1 次）", "glm53_r2": "GLM-5.3（第 2 次）", "glm47_r1": "GLM-4.7",
    "ds_nov": "DeepSeek 同名（11 月）", "ds_nov_nothink": "DeepSeek 同名（11 月，不思考）",
    "glm53_newpipe": "GLM-5.3（新流程）", "glm53_deflevel": "GLM-5.3（补等级定义）",
    "glm47_deflevel": "GLM-4.7（补等级定义）", "b4_r1": "蒸馏 4B",
}
