# -*- coding: utf-8 -*-
"""T31 · 用本机的 4B 模型抽取 JD（固定的一把尺子）

把 4B 的 LoRA 合并进 4-bit 量化的基座，按训练时的输入格式，对给定的 JD 按固定分批抽取。
每次运行都把「尺子」的全部设定写进 manifest：checkpoint、adapter 哈希、基座快照、量化与合并方式、
生成参数、分批大小、系统提示词与领域表的哈希、软件版本、显卡型号，以及合并后权重的指纹。
同一个 label 续跑时设定必须完全一致，否则拒绝运行——论文里 4B 的所有结果都要来自同一把尺子。

分批规则固定：按输入文件的顺序每 BATCH 条一批。批的组成会影响数值，所以续跑时按原来的批重算，
不会把同一条 JD 放进不同的批。

输入   默认 data/t8/T8_docs.jsonl（T5 那 300 条 JD 的清洗结果）
输出   data/model_runs/4b_ckpt<checkpoint>/<label>.jsonl 与 <label>.manifest.json
       （不进库：T5 盲标结束前，模型在这 300 条上的输出不能让标注员看到）

需要装了 torch / transformers / peft / bitsandbytes 的 Python（后端虚拟环境里没有）。
模型目录读 local_paths.json 的 model_4b_root；系统提示词和领域表取自 4B 的训练数据（split_4b_dir）。

用法（在 paper/ 下）：
  <torch Python> scripts/t31_run_4b.py --label T5_r1 --limit 4      先跑一批（4 条）看看
  <torch Python> scripts/t31_run_4b.py --label T5_r1                正式跑；中断后重跑同一命令自动续跑
  <torch Python> scripts/t31_run_4b.py --label T5_r1 --export-t17   导出成 T17 的预测格式（仍放在 model_runs 下）
  <torch Python> scripts/t31_run_4b.py --self-test                  离线自检（不加载模型）
"""
from __future__ import annotations

import argparse
import datetime
import glob
import hashlib
import json
import os
import platform
import sys
import time

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")

RUNNER_VERSION = "t31-4b/1.1.0"
DEFAULT_CHECKPOINT = "2100"
BATCH = 4
GENERATION = {"do_sample": False, "max_new_tokens": 4096}
QUANTIZATION = {"load_in_4bit": True, "bnb_4bit_quant_type": "nf4", "bnb_4bit_use_double_quant": True,
                "bnb_4bit_compute_dtype": "bfloat16"}
# 不能把 LoRA 合并进 4-bit 权重：微调的改动小于 nf4 的量化步长，重新量化时几乎被舍入抹掉，
# 合并后的模型退回基座的行为（2026-10-21 实测：输出不再是训练时的格式）。
MERGE = "不合并：nf4 量化的基座 + 原样的 bf16 LoRA（PeftModel，与团队 dev 评测的加载方式相同）"
# 训练答案的格式：缺这些键、或出现基座模型自己编的键，说明 LoRA 没起作用
REQUIRED_KEYS = ("normalized_title", "field", "level", "definition", "responsibilities", "skills")
FOREIGN_KEYS = ("title", "requirements")
USER_PREFIX = "请抽取以下岗位信息：\n"
LEVELS = ("intern", "junior", "intermediate", "senior", "expert")
DEFAULT_INPUT = os.path.join(paths.DATA, "t8", "T8_docs.jsonl")
OUT_ROOT = os.path.join(paths.DATA, "model_runs")
# 这些键决定「尺子」是什么；续跑时必须与已有 manifest 完全一致
INSTRUMENT_KEYS = ("runner_version", "checkpoint", "adapter_sha256", "base_snapshot", "base_files", "quantization",
                   "merge", "generation", "batch_size", "system_prompt_sha256", "fields_sha256", "payload_schema_version",
                   "user_prefix", "versions", "gpu", "weights_fingerprint")


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_jsonl(path: str) -> list:
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:  # 中断时写了一半的最后一行
                break
    return rows


# ─── 训练时的输入格式 ───────────────────────────────────────────────

def training_file(name: str = "train.jsonl") -> str:
    root = paths.external("split_4b_dir")
    for d in sorted(glob.glob(os.path.join(root, "归*"))):
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    raise SystemExit(f"找不到 4B 训练数据 {name}：{root}（local_paths.json 的 split_4b_dir）")


def payload_of(user: str) -> dict:
    return json.loads(user[user.find("{"):])


def training_contract(rows: list) -> tuple:
    """从训练数据取系统提示词、领域表和 payload 的 schema_version，并确认全部样本一致。"""
    system = rows[0]["messages"][0]["content"]
    first = payload_of(rows[0]["messages"][1]["content"])
    fields, version = first["available_fields"], first["schema_version"]
    for r in rows:
        p = payload_of(r["messages"][1]["content"])
        if r["messages"][0]["content"] != system or p["available_fields"] != fields or p["schema_version"] != version:
            raise SystemExit("训练数据里的系统提示词或领域表不唯一，停下检查")
    return system, fields, version


def render_user(fields: list, version: str, cleaning: dict) -> str:
    payload = {
        "schema_version": version,
        "available_fields": fields,
        "job_posting": {
            "cleaning_schema_version": cleaning["schema_version"],
            "normalized_title": cleaning["normalized_title"],
            "segments": [{"segment_id": s["segment_id"], "kind": s["kind"], "text": s["text"]}
                         for s in cleaning["segments"]],
        },
    }
    return USER_PREFIX + json.dumps(payload, ensure_ascii=False)


# ─── 输出解析 ───────────────────────────────────────────────────────

def parse_output(text: str):
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None, "no_json"
    try:
        return json.loads(text[start:end + 1]), None
    except json.JSONDecodeError as e:
        return None, f"json_error: {e.msg}"


def problems_of(obj: dict, field_codes: set) -> list:
    out = []
    if any(k not in obj for k in REQUIRED_KEYS) or any(k in obj for k in FOREIGN_KEYS):
        out.append("format_mismatch")
    if obj.get("field") not in field_codes:
        out.append("field_not_in_catalog")
    if obj.get("level") not in LEVELS:
        out.append("level_invalid")
    skills = obj.get("skills")
    if not isinstance(skills, list):
        out.append("skills_missing")
    elif any(not isinstance(s, dict) or not str(s.get("name") or "").strip() for s in skills):
        out.append("skill_without_name")
    return out


# ─── 分批与续跑 ─────────────────────────────────────────────────────

def batches(record_ids: list, size: int = BATCH) -> list:
    return [record_ids[i:i + size] for i in range(0, len(record_ids), size)]


def pending_batches(record_ids: list, done: set) -> list:
    """返回 (批号, 批内全部 record_id) 中还有缺的批；整批重算以保持批的组成不变。"""
    return [(k, b) for k, b in enumerate(batches(record_ids)) if not all(r in done for r in b)]


# ─── 模型（只有真跑时才导入 torch） ─────────────────────────────────

def base_snapshot(root: str) -> str:
    snaps = glob.glob(os.path.join(root, "hf_cache", "models--Qwen--Qwen3.5-4B", "snapshots", "*"))
    if len(snaps) != 1:
        raise SystemExit(f"Qwen3.5-4B 基座快照应恰好 1 个，找到 {len(snaps)} 个：{root}")
    return snaps[0]


def weights_fingerprint(model) -> str:
    import torch
    h = hashlib.sha256()
    for name, t in sorted(model.state_dict().items()):
        x = t.detach().to("cpu").contiguous()
        if x.dtype == torch.bfloat16:
            x = x.view(torch.int16)
        h.update(name.encode("utf-8"))
        h.update(str(x.dtype).encode())
        h.update(str(tuple(x.shape)).encode())
        h.update(x.numpy().tobytes())
    return h.hexdigest()


def load_instrument(root: str, checkpoint: str):
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    import bitsandbytes
    import peft
    import torch
    import transformers
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    base = base_snapshot(root)
    adapter = os.path.join(root, "qwen35-4b-lora", f"checkpoint-{checkpoint}")
    if not os.path.exists(os.path.join(adapter, "adapter_model.safetensors")):
        raise SystemExit(f"找不到 checkpoint-{checkpoint}：{adapter}")
    q = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                           bnb_4bit_compute_dtype=torch.bfloat16)
    tok = AutoTokenizer.from_pretrained(base)
    tok.padding_side = "left"
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    model = AutoModelForCausalLM.from_pretrained(base, quantization_config=q, device_map={"": 0}, dtype=torch.bfloat16)
    model = PeftModel.from_pretrained(model, adapter)
    lora_b = [p for n, p in model.named_parameters() if "lora_B" in n]
    if not lora_b or any(float(p.detach().float().abs().sum()) == 0.0 for p in lora_b):
        raise SystemExit("LoRA 权重没有加载上（存在全零的 lora_B），停下检查")
    model.eval()
    info = {
        "checkpoint": checkpoint,
        "adapter_sha256": sha256_file(os.path.join(adapter, "adapter_model.safetensors")),
        "base_snapshot": os.path.basename(base),
        "base_files": {os.path.basename(p): os.path.getsize(p) for p in sorted(glob.glob(os.path.join(base, "*.safetensors")))},
        "versions": {"python": platform.python_version(), "torch": torch.__version__, "cuda": torch.version.cuda,
                     "transformers": transformers.__version__, "peft": peft.__version__,
                     "bitsandbytes": bitsandbytes.__version__},
        "gpu": torch.cuda.get_device_name(0),
        "weights_fingerprint": weights_fingerprint(model),
    }
    return tok, model, info


LONG_BATCH_TOKENS = 6000      # 某批最长的输入超过它，这批逐条生成：按长度定，与机器显存无关，换机器结果相同
TRAIN_MAX_TOKENS = 5120       # 4B 训练时的 max_seq_length；超过的输入单独标记
MAX_INPUT_TOKENS = 8192       # 与生产抽取的输入上限相同；超过的不生成，记为 input_too_long（评测时算没有结果）
BATCH_POLICY = (f"{BATCH} 条一批；某批最长输入超过 {LONG_BATCH_TOKENS} token 时该批逐条生成（batch_mode=single_long_input）；"
                f"输入超过 {MAX_INPUT_TOKENS} token 的不生成（parse_error=input_too_long）")
OOM_POLICY = ("每批前清显存缓存；仍显存不足时逐条生成并标为 batch_mode=single_after_oom（与机器有关，出现时要在论文里说明）")


def _single(tok, model, prompts: list):
    results, seconds = [], 0.0
    for p in prompts:
        n = len(tok(p)["input_ids"])
        if n > MAX_INPUT_TOKENS:
            results.append({"input_tokens": n, "output_tokens": 0, "hit_limit": False, "raw_text": "",
                            "skipped": "input_too_long"})
            continue
        r, s = generate(tok, model, [p])
        results += r
        seconds += s
    return results, seconds


def generate_by_policy(tok, model, prompts: list):
    """按 BATCH_POLICY 生成；万一还是显存不足，按 OOM_POLICY 逐条生成并标记。"""
    import gc

    import torch
    if max(len(tok(p)["input_ids"]) for p in prompts) > LONG_BATCH_TOKENS:
        return (*_single(tok, model, prompts), "single_long_input")
    try:
        return (*generate(tok, model, prompts), "batch")
    except (torch.cuda.OutOfMemoryError, RuntimeError) as e:
        if "out of memory" not in str(e):
            raise
    gc.collect()
    torch.cuda.empty_cache()
    print("    显存不足，这一批改为逐条生成", flush=True)
    return (*_single(tok, model, prompts), "single_after_oom")


def generate(tok, model, prompts: list):
    import torch
    torch.cuda.empty_cache()          # 只释放缓存块，不影响数值
    enc = tok(prompts, return_tensors="pt", padding=True).to(model.device)
    torch.cuda.synchronize()
    t = time.perf_counter()
    with torch.no_grad():
        out = model.generate(**enc, **GENERATION, pad_token_id=tok.pad_token_id)
    torch.cuda.synchronize()
    seconds = time.perf_counter() - t
    width = enc["input_ids"].shape[1]
    stops = {tok.pad_token_id, tok.eos_token_id}
    results = []
    for i in range(len(prompts)):
        ids = out[i, width:].tolist()
        n = next((j for j, x in enumerate(ids) if x in stops), len(ids))
        results.append({"input_tokens": int(enc["attention_mask"][i].sum()), "output_tokens": n,
                        "hit_limit": n >= GENERATION["max_new_tokens"],
                        "raw_text": tok.decode(ids[:n], skip_special_tokens=True)})
    return results, seconds


# ─── 运行 ──────────────────────────────────────────────────────────

def keep_awake() -> None:
    """运行期间阻止 Windows 空闲睡眠：进程退出即恢复，不改电源设置（合上盖子仍会睡眠）。"""
    if os.name == "nt":
        import ctypes
        es_continuous, es_system_required = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(es_continuous | es_system_required)


def run(args) -> int:
    docs = read_jsonl(args.input)
    ids = [d["record_id"] for d in docs]
    if len(set(ids)) != len(ids):
        raise SystemExit("输入里有重复的 record_id")
    by_id = {d["record_id"]: d for d in docs}
    system, fields, version = training_contract(read_jsonl(training_file())[:200])
    codes = {f["code"] for f in fields}

    out_dir = os.path.join(OUT_ROOT, f"4b_ckpt{args.checkpoint}")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{args.label}.jsonl")
    man_path = os.path.join(out_dir, f"{args.label}.manifest.json")
    done = {r["record_id"] for r in read_jsonl(out_path)} if os.path.exists(out_path) else set()
    todo = pending_batches(ids, done)
    if args.limit:
        todo = todo[: max(1, args.limit // BATCH)]
    print(f"{args.label}：共 {len(ids)} 条，已完成 {len(done)} 条，本次要跑 {sum(len(b) for _, b in todo)} 条", flush=True)
    if not todo:
        return 0

    keep_awake()
    t0 = time.time()
    tok, model, info = load_instrument(paths.external("model_4b_root"), args.checkpoint)
    manifest = {
        "runner_version": RUNNER_VERSION, **info, "quantization": QUANTIZATION, "merge": MERGE,
        "generation": GENERATION, "batch_size": BATCH,
        "system_prompt_sha256": sha256_text(system),
        "fields_sha256": sha256_text(json.dumps(fields, ensure_ascii=False)),
        "payload_schema_version": version, "user_prefix": USER_PREFIX,
        "input": paths.describe(args.input), "input_sha256": sha256_file(args.input), "input_records": len(ids),
        "batch_policy": BATCH_POLICY, "oom_policy": OOM_POLICY,
    }
    if os.path.exists(man_path):
        old = json.load(open(man_path, encoding="utf-8"))
        diff = [k for k in INSTRUMENT_KEYS if old.get(k) != manifest.get(k)]
        if diff or old.get("input_sha256") != manifest["input_sha256"]:
            raise SystemExit(f"与这个 label 已有的设定不一致（{diff or ['input_sha256']}），不是同一把尺子。换一个 --label 重新跑。")
        manifest["started_at"] = old.get("started_at")
        manifest["sessions"] = old.get("sessions", []) + [datetime.datetime.now().isoformat(timespec="seconds")]
        manifest["notes"] = old.get("notes", [])
    else:
        manifest["started_at"] = datetime.datetime.now().isoformat(timespec="seconds")
        manifest["sessions"] = [manifest["started_at"]]
    with open(man_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f"模型已加载（{time.time() - t0:.0f} 秒），权重指纹 {info['weights_fingerprint'][:16]}…", flush=True)

    with open(out_path, "a", encoding="utf-8") as f:
        for n, (k, batch) in enumerate(todo, 1):
            prompts = [tok.apply_chat_template(
                [{"role": "system", "content": system},
                 {"role": "user", "content": render_user(fields, version, by_id[r]["cleaning_result"])}],
                tokenize=False, add_generation_prompt=True, enable_thinking=False) for r in batch]
            results, seconds, mode = generate_by_policy(tok, model, prompts)
            stamp = datetime.datetime.now().isoformat(timespec="seconds")
            lines = []
            for pos, (rid, res) in enumerate(zip(batch, results)):
                if rid in done:
                    continue
                obj, err = parse_output(res["raw_text"]) if not res.get("skipped") else (None, res["skipped"])
                lines.append(json.dumps({
                    "record_id": rid, "label": args.label, "batch_index": k, "batch_position": pos, "batch_mode": mode,
                    **res, "over_training_length": res["input_tokens"] > TRAIN_MAX_TOKENS,
                    "batch_seconds": round(seconds, 1), "parsed": obj, "parse_error": err,
                    "problems": problems_of(obj, codes) if obj else [], "finished_at": stamp,
                }, ensure_ascii=False))
            if n == 1 and lines and all("format_mismatch" in json.loads(x)["problems"] for x in lines):
                raise SystemExit("第一批输出全部不是训练时的格式（LoRA 可能没起作用），已停止，结果未写入")
            f.write("\n".join(lines) + "\n")
            f.flush()
            done.update(batch)
            print(f"  批 {k}（{n}/{len(todo)}）{seconds:.0f} 秒；累计 {len(done)}/{len(ids)}", flush=True)
    print(f"完成：{out_path}", flush=True)
    return 0


def export_t17(args) -> int:
    out_dir = os.path.join(OUT_ROOT, f"4b_ckpt{args.checkpoint}")
    rows = read_jsonl(os.path.join(out_dir, f"{args.label}.jsonl"))
    model_name = f"artifex-4b-ckpt{args.checkpoint}-nf4-lora"          # 不合并：nf4 基座 + 原样的 LoRA（见 MERGE）
    path = os.path.join(out_dir, f"{args.label}.t17.jsonl")
    n_bad = 0
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            p = r.get("parsed") or {}
            n_bad += not p
            f.write(json.dumps({
                "record_id": r["record_id"], "model": model_name, "prompt_version": "4b-training-prompt",
                "field": p.get("field"), "level": p.get("level"),
                "skills": [{"name": s.get("name"), "requirement_type": s.get("requirement_type")}
                           for s in p.get("skills") or [] if isinstance(s, dict)],
            }, ensure_ascii=False) + "\n")
    print(f"已导出 {len(rows)} 条（其中 {n_bad} 条没解析出 JSON）：{path}")
    return 0


def self_test() -> int:
    rows = read_jsonl(training_file())[:200]
    system, fields, version = training_contract(rows)
    for r in rows[:20]:  # 用训练样本自己的内容重建，必须与训练时的输入逐字相同
        p = payload_of(r["messages"][1]["content"])
        jp = p["job_posting"]
        cleaning = {"schema_version": jp["cleaning_schema_version"], "normalized_title": jp["normalized_title"],
                    "segments": jp["segments"]}
        assert render_user(fields, version, cleaning) == r["messages"][1]["content"], "输入格式与训练时不一致"
        obj, err = parse_output(r["messages"][2]["content"])
        assert err is None and problems_of(obj, {f["code"] for f in fields}) == [], (err, obj and problems_of(obj, set()))
    docs = read_jsonl(DEFAULT_INPUT)
    for d in docs:
        u = render_user(fields, version, d["cleaning_result"])
        assert payload_of(u)["job_posting"]["segments"], d["record_id"]
    codes = {f["code"] for f in fields}
    bad = {"schema_version": "1.3.0", "title": "x", "field": fields[0]["code"], "level": "junior",
           "skills": [{"name": "沟通能力"}], "requirements": []}
    assert "format_mismatch" in problems_of(bad, codes)
    assert parse_output("前缀 {\"a\": 1} 后缀") == ({"a": 1}, None)
    assert parse_output("{\"a\": }")[1].startswith("json_error") and parse_output("{\"a\": ")[1] == "no_json"
    ids = [f"r{i}" for i in range(10)]
    assert [k for k, _ in pending_batches(ids, {"r0", "r1", "r2", "r3", "r4"})] == [1, 2]
    assert pending_batches(ids, set(ids)) == []
    print(f"自检通过：系统提示词与领域表在 200 条训练样本里唯一；20 条训练样本按本脚本重建的输入与训练时逐字相同；"
          f"{len(docs)} 条 T5 文档都能构造输入；解析与分批续跑逻辑正常。未加载模型。")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", default=DEFAULT_INPUT)
    p.add_argument("--label", help="这次运行的名字，例如 T5_r1；同名即续跑")
    p.add_argument("--checkpoint", default=DEFAULT_CHECKPOINT)
    p.add_argument("--limit", type=int, help="只跑前若干条（按整批取）")
    p.add_argument("--export-t17", action="store_true")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        return self_test()
    if not a.label:
        raise SystemExit("需要 --label")
    return export_t17(a) if a.export_t17 else run(a)


if __name__ == "__main__":
    raise SystemExit(main())
