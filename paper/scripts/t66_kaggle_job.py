# -*- coding: utf-8 -*-
# T66 · Kaggle 上的正式任务主体（按 artifacts/t66_criterion_plan.md 第二节）。
# 上传的文件 = scripts/t66_core.py 原文 + PROMPTS、IDS 常量 + 本文件原文（scripts/t66_build_kernel.py 拼接）。
# 任务：从 GoEmotions 官方地址下载三个 CSV 并核对 sha256，按 IDS 取出 10,000 条正文并核对样本的 sha256；
# 两块 T4 各跑 GPU_PLAN 里分给它的运行，每次运行把 10,000 × 28 的 d（true 与 false 的 logit 之差）存成
# /kaggle/working/t66/<运行>.npz（ids、d），另存 <运行>.json（设置、版本、用时、显存不够拆批的次数、失败条数等）。
# 结束时写 manifest.json（每个输出文件的 sha256）。超过 TIME_LIMIT_H 小时不再开始新的运行。
import collections as _col
import csv as _csv
import datetime as _dt3
import gc as _gc
import hashlib as _hl
import io as _io
import json as _js
import os as _os2
import random as _rnd
import subprocess as _sp2
import sys as _sys2
import time as _tm
import urllib.request as _ur

GE_URL = "https://storage.googleapis.com/gresearch/goemotions/data/full_dataset/goemotions_{}.csv"
CSV_SHA = {1: "cac049036bad5d68d1081f72b65f2cc51e4df82af05e3e22cfa747051cac1af3",
           2: "f699ecc5aa425c1720c1d02475f1e41815244b680bd75b282eb770d2c76cd84d",
           3: "467f1e7191af00f2e76cc7f425885c2dc304bea8aff284b10e8c460d22f2e1af"}
SAMPLE_SHA = "6b23a7ef727d016317e33f84b74b6ce5dc462eb09cdd4e310cff48e9cf29d0fc"
FROZEN_DATE = _dt3.date(2026, 11, 23)
SHUFFLE_SEED = 20261125
TIME_LIMIT_H = 11.0
OUT_DIR = "/kaggle/working/t66"
SAMPLE_TMP = "/tmp/t66_sample.json"

REV = {"Qwen/Qwen2-1.5B-Instruct": "2ebb13f1f55edeb5bd4b108d0ad589397a6ee4ac",
       "Qwen/Qwen2.5-1.5B-Instruct": "989aa7980e4cf806f80c7fef2b1adb7bc71aa306",
       "Qwen/Qwen2.5-3B-Instruct": "aa8e72537993ba99e69dfaafa59ed015b17504d1",
       "Qwen/Qwen3-4B-Instruct-2507": "cdbee75f17c01a7cc42f958dc650907174af0554",
       "microsoft/Phi-3-mini-4k-instruct": "f39ac1d28e925b323eae81227eaba4464caced4e",
       "microsoft/Phi-3.5-mini-instruct": "2fe192450127e6a83f7441aef6e3ca586c338b77",
       "microsoft/Phi-4-mini-instruct": "cfbefacb99257ffa30c83adab238a50856ac3083",
       "ibm-granite/granite-3.1-2b-instruct": "bbc2aed595bd38bd770263dc3ab831db9794441d",
       "ibm-granite/granite-3.3-2b-instruct": "707f574c62054322f6b5b04b6d075f0a8f05e0f0",
       "HuggingFaceTB/SmolLM2-1.7B-Instruct": "31b70e2e869a7173562077fd711b654946d38674",
       "HuggingFaceTB/SmolLM3-3B": "a07cc9a04f16550a088caea529712d1d335b0ac1"}

# 运行：标签 → (模型, 精度, 关思考, 提示词, 顺序)
RUN_SPECS = {
    "ge66_qwen2_15b_r1": ("Qwen/Qwen2-1.5B-Instruct", "fp16", False, "v1", "len"),
    "ge66_qwen25_15b_r1": ("Qwen/Qwen2.5-1.5B-Instruct", "fp16", False, "v1", "len"),
    "ge66_qwen25_3b_r1": ("Qwen/Qwen2.5-3B-Instruct", "fp16", False, "v1", "len"),
    "ge66_qwen3_4b_r1": ("Qwen/Qwen3-4B-Instruct-2507", "fp16", True, "v1", "len"),
    "ge66_phi3_mini_r1": ("microsoft/Phi-3-mini-4k-instruct", "fp16", False, "v1", "len"),
    "ge66_phi35_mini_r1": ("microsoft/Phi-3.5-mini-instruct", "fp16", False, "v1", "len"),
    "ge66_phi4_mini_r1": ("microsoft/Phi-4-mini-instruct", "fp16", False, "v1", "len"),
    "ge66_granite31_2b_r1": ("ibm-granite/granite-3.1-2b-instruct", "fp16", False, "v1", "len"),
    "ge66_granite33_2b_r1": ("ibm-granite/granite-3.3-2b-instruct", "fp16", False, "v1", "len"),
    "ge66_smollm2_17b_r1": ("HuggingFaceTB/SmolLM2-1.7B-Instruct", "fp16", False, "v1", "len"),
    "ge66_smollm3_3b_r1": ("HuggingFaceTB/SmolLM3-3B", "fp16", True, "v1", "len"),
    "ge66_qwen25_3b_int8_r1": ("Qwen/Qwen2.5-3B-Instruct", "int8", False, "v1", "len"),
    "ge66_qwen25_3b_nf4_r1": ("Qwen/Qwen2.5-3B-Instruct", "nf4", False, "v1", "len"),
    "ge66_phi35_mini_nf4_r1": ("microsoft/Phi-3.5-mini-instruct", "nf4", False, "v1", "len"),
    "ge66_qwen25_3b_para_r1": ("Qwen/Qwen2.5-3B-Instruct", "fp16", False, "para", "len"),
    "ge66_phi35_mini_para_r1": ("microsoft/Phi-3.5-mini-instruct", "fp16", False, "para", "len"),
    "ge66_qwen3_4b_r2": ("Qwen/Qwen3-4B-Instruct-2507", "fp16", True, "v1", "shuffle"),
    "ge66_phi4_mini_r2": ("microsoft/Phi-4-mini-instruct", "fp16", False, "v1", "shuffle"),
    "ge66_qwen25_3b_nf4_r2": ("Qwen/Qwen2.5-3B-Instruct", "nf4", False, "v1", "shuffle"),
}
# 每个模型（含精度）的批大小。按每条序列约 700–800 个词元的 KV 缓存（fp16）加权重估算，留出余量；
# 某一批显存不够时对半拆开（见 run_one），所以这里宁小勿大。
BATCH = {"Qwen/Qwen2-1.5B-Instruct|fp16": 64, "Qwen/Qwen2.5-1.5B-Instruct|fp16": 64,
         "Qwen/Qwen2.5-3B-Instruct|fp16": 64, "Qwen/Qwen2.5-3B-Instruct|int8": 32, "Qwen/Qwen2.5-3B-Instruct|nf4": 64,
         "Qwen/Qwen3-4B-Instruct-2507|fp16": 32,
         "microsoft/Phi-3-mini-4k-instruct|fp16": 12, "microsoft/Phi-3.5-mini-instruct|fp16": 12,
         "microsoft/Phi-3.5-mini-instruct|nf4": 24, "microsoft/Phi-4-mini-instruct|fp16": 32,
         "ibm-granite/granite-3.1-2b-instruct|fp16": 64, "ibm-granite/granite-3.3-2b-instruct|fp16": 64,
         "HuggingFaceTB/SmolLM2-1.7B-Instruct|fp16": 32, "HuggingFaceTB/SmolLM3-3B|fp16": 64}
# 每块卡依次跑的运行：先跑版本升级的两端，再跑量化、改述、重跑（额度不够时，前面的先有）
GPU_PLAN = {0: ["ge66_qwen25_3b_r1", "ge66_qwen3_4b_r1", "ge66_qwen2_15b_r1", "ge66_qwen25_15b_r1",
                "ge66_smollm2_17b_r1", "ge66_smollm3_3b_r1", "ge66_qwen25_3b_nf4_r1", "ge66_qwen25_3b_int8_r1",
                "ge66_qwen25_3b_para_r1", "ge66_qwen3_4b_r2", "ge66_qwen25_3b_nf4_r2"],
            1: ["ge66_phi35_mini_r1", "ge66_phi4_mini_r1", "ge66_phi3_mini_r1", "ge66_granite31_2b_r1",
                "ge66_granite33_2b_r1", "ge66_phi35_mini_nf4_r1", "ge66_phi35_mini_para_r1", "ge66_phi4_mini_r2"]}
assert sorted(GPU_PLAN[0] + GPU_PLAN[1]) == sorted(RUN_SPECS)


def _sha(b):
    return _hl.sha256(b).hexdigest()


def fetch_sample():
    texts = {}
    for k in (1, 2, 3):
        data = _ur.urlopen(GE_URL.format(k), timeout=300).read()
        if _sha(data) != CSV_SHA[k]:
            raise SystemExit(f"goemotions_{k}.csv sha256 mismatch")
        for r in _csv.DictReader(_io.StringIO(data.decode("utf-8"), newline="")):
            texts.setdefault(r["id"], r["text"])
    ids = IDS.split(",")
    canon = _js.dumps([[i, texts[i]] for i in ids], ensure_ascii=False, separators=(",", ":"))
    if _sha(canon.encode("utf-8")) != SAMPLE_SHA:
        raise SystemExit("sample sha256 mismatch")
    return ids, [texts[i].strip() for i in ids]


def load_model(repo, quant):
    import torch
    from huggingface_hub import snapshot_download
    from transformers import AutoModelForCausalLM, AutoTokenizer
    t = _tm.time()
    path = snapshot_download(repo, revision=REV[repo], allow_patterns=["*.json", "*.safetensors", "tokenizer*", "*.model",
                                                                       "*.txt", "*.jinja", "*.tiktoken"])
    dl = _tm.time() - t
    tok = AutoTokenizer.from_pretrained(path)
    kw = {"dtype": torch.float16, "device_map": {"": 0}}
    if quant in ("int8", "nf4"):
        from transformers import BitsAndBytesConfig
        kw["quantization_config"] = (BitsAndBytesConfig(load_in_8bit=True) if quant == "int8" else
                                     BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                                        bnb_4bit_compute_dtype=torch.float16))
    t = _tm.time()
    model = AutoModelForCausalLM.from_pretrained(path, **kw).eval()
    return tok, model, round(dl, 1), round(_tm.time() - t, 1)


def run_one(label, ids, texts, log):
    import numpy as np
    import torch
    repo, quant, think_off, pkey, order = RUN_SPECS[label]
    bs = BATCH.get(f"{repo}|{quant}", 16)
    meta = {"run": label, "repo": repo, "revision": REV[repo], "quant": quant, "thinking_off": think_off, "prompt": pkey,
            "prompt_sha256": _sha(PROMPTS[pkey].encode("utf-8")), "order": order, "batch": bs, "frozen_date": str(FROZEN_DATE),
            "gpu": torch.cuda.get_device_name(0), "started_utc": _dt3.datetime.utcnow().isoformat(timespec="seconds")}
    import transformers
    meta["versions"] = {"torch": torch.__version__, "transformers": transformers.__version__, "cuda": torch.version.cuda}
    try:
        import bitsandbytes
        meta["versions"]["bitsandbytes"] = bitsandbytes.__version__
    except Exception:  # noqa: BLE001
        pass
    tok, model, meta["download_s"], meta["load_s"] = load_model(repo, quant)
    sc = SlotScorer(model, tok, PROMPTS[pkey], thinking_off=think_off, frozen_date=FROZEN_DATE)
    meta.update({"prefix_tokens": len(sc.cached), "true_id": sc.t_true, "false_id": sc.t_false,
                 "template_dates_frozen": sc.dates_frozen, "rendered_example": sc.rendered_example})
    full, mine = sc.logits_check(texts[0])
    meta["head_vs_full_logits"] = [full, mine]
    a = sc.score(texts[:8], True)                       # 缓存一致：前 8 条，三种算法
    b = sc.score(texts[:8], False)
    c = [sc.score([t], False)[0] for t in texts[:8]]
    meta["cache_check"] = {"max_diff_cached_vs_uncached": max(abs(x - y) for ra, rb in zip(a, b) for x, y in zip(ra, rb)),
                           "max_diff_cached_vs_single": max(abs(x - y) for ra, rc in zip(a, c) for x, y in zip(ra, rc)),
                           "label_mismatch_cached_vs_single": sum((x > 0) != (y > 0) for ra, rc in zip(a, c) for x, y in zip(ra, rc))}
    parts = [sc._comment_ids(t) for t in texts]
    meta["uncached_fallback"] = sum(not ok for _, ok in parts)
    lens = [len(p) for p, _ in parts]
    idx = list(range(len(texts)))
    if order == "len":
        idx.sort(key=lambda i: (-lens[i], i))
    else:
        _rnd.Random(SHUFFLE_SEED).shuffle(idx)
    D = np.full((len(texts), len(LABELS)), np.nan, dtype=np.float32)
    ev = _col.Counter()

    def go(chunk):
        try:
            for i, r in zip(chunk, sc.score([texts[i] for i in chunk])):
                D[i] = r
        except torch.cuda.OutOfMemoryError:
            _gc.collect()
            torch.cuda.empty_cache()
            ev["oom_splits"] += 1
            if len(chunk) == 1:
                raise
            go(chunk[:len(chunk) // 2])
            go(chunk[len(chunk) // 2:])

    t0 = _tm.time()
    torch.cuda.reset_peak_memory_stats()
    for b in range(0, len(idx), bs):
        chunk = idx[b:b + bs]
        try:
            go(chunk)                                   # 第一次机会：整批
        except Exception as e:  # noqa: BLE001
            ev["batch_errors"] += 1
            log(f"{label} batch {b} error {e!r}"[:500])
            for i in chunk:                             # 第二次机会：逐条
                try:
                    go([i])
                except Exception as e2:  # noqa: BLE001
                    ev["failed"] += 1
                    log(f"{label} comment {ids[i]} failed twice {e2!r}"[:500])
        if (b // bs) % 50 == 0:
            log(f"{label} {b + len(chunk)}/{len(idx)} {_tm.time() - t0:.0f}s")
    meta["score_s"] = round(_tm.time() - t0, 1)
    meta["peak_gb"] = round(torch.cuda.max_memory_allocated() / 2 ** 30, 2)
    meta["events"] = dict(ev)
    meta["nan_rows"] = int(np.isnan(D).any(axis=1).sum())
    ok = ~np.isnan(D).any(axis=1)
    meta["labels_per_comment"] = round(float((D[ok] > 0).sum(1).mean()), 3) if ok.any() else None
    meta["finished_utc"] = _dt3.datetime.utcnow().isoformat(timespec="seconds")
    _os2.makedirs(OUT_DIR, exist_ok=True)
    np.savez_compressed(f"{OUT_DIR}/{label}.npz", ids=np.array(ids), d=D)
    meta["npz_sha256"] = _sha(open(f"{OUT_DIR}/{label}.npz", "rb").read())
    _js.dump(meta, open(f"{OUT_DIR}/{label}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    del model, sc
    _gc.collect()
    torch.cuda.empty_cache()
    return meta


def worker(g):
    t_start = float(_os2.environ["T66_T0"])
    smp = _js.load(open(SAMPLE_TMP, encoding="utf-8"))
    ids, texts = smp["ids"], smp["texts"]
    logf = open(f"{OUT_DIR}/worker_gpu{g}.log", "a", encoding="utf-8")

    def log(msg):
        line = f"{_dt3.datetime.utcnow().isoformat(timespec='seconds')} gpu{g} {msg}"
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    queue = GPU_PLAN[g]
    for n, label in enumerate(queue):
        if (_tm.time() - t_start) / 3600 > TIME_LIMIT_H:
            log(f"time limit reached; not starting {label}")
            continue
        try:
            m = run_one(label, ids, texts, log)
            log(f"{label} done: {m['score_s']}s, peak {m['peak_gb']} GB, labels/comment {m['labels_per_comment']}, "
                f"events {m['events']}, nan rows {m['nan_rows']}")
        except Exception as e:  # noqa: BLE001
            import traceback
            log(f"{label} FAILED {e!r}"[:800])
            log(traceback.format_exc()[-3000:])
        repo = RUN_SPECS[label][0]
        if n + 1 >= len(queue) or RUN_SPECS[queue[n + 1]][0] != repo:     # 下一个不是同一个模型就删缓存，省磁盘
            _sp2.run(["rm", "-rf", _os2.path.expanduser("~/.cache/huggingface/hub/models--" + repo.replace("/", "--"))])


def main():
    t0 = _tm.time()
    _os2.makedirs(OUT_DIR, exist_ok=True)
    p = _sp2.run([_sys2.executable, "-m", "pip", "install", "-q", "bitsandbytes"], capture_output=True, text=True)
    print("pip bitsandbytes", p.returncode, p.stderr[-800:], flush=True)
    ids, texts = fetch_sample()
    _js.dump({"ids": ids, "texts": texts}, open(SAMPLE_TMP, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"sample ok: {len(ids)} comments", flush=True)
    procs = [_sp2.Popen([_sys2.executable, "-u", __file__, "--worker", str(g)],
                        env={**_os2.environ, "CUDA_VISIBLE_DEVICES": str(g), "T66_T0": str(t0)}) for g in sorted(GPU_PLAN)]
    for pr in procs:
        pr.wait()
    man = {f: _sha(open(f"{OUT_DIR}/{f}", "rb").read()) for f in sorted(_os2.listdir(OUT_DIR)) if f.endswith((".npz", ".json"))}
    _js.dump({"files": man, "total_s": round(_tm.time() - t0, 1)}, open(f"{OUT_DIR}/manifest.json", "w"), indent=1)
    print("DONE", round(_tm.time() - t0, 1), "s;", len(man), "files", flush=True)


if __name__ == "__main__":
    if len(_sys2.argv) > 2 and _sys2.argv[1] == "--worker":
        worker(int(_sys2.argv[2]))
    else:
        main()
