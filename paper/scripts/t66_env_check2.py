# -*- coding: utf-8 -*-
# T66 · Kaggle 环境检查第二次（不是检验，不属于任何研究；只用编造的句子，不读任何研究数据）。
# 上传到 Kaggle 的文件 = scripts/t66_core.py 原文 + 本文件原文 + 末尾写入的提示词常量（由 build 步骤拼接）。
# 查：11 个候选模型（及 3 种 bitsandbytes 量化）能否下载、加载；SlotScorer 的切词核对能否通过；
# 用缓存、不用缓存、逐条单独算三种算法在 fp16 真权重上差多少；各批大小下的速度与显存；输出是否退化（全 true/全 false/NaN）。
# 两块 T4 各跑一半模型，结果写到 /kaggle/working/check2_gpu{0,1}.jsonl，主进程合并为 check2.json。
import datetime as _dt2
import gc
import json as _json
import os as _os
import random as _random
import subprocess as _sp
import sys as _sys
import time as _time

SPECS = {
    0: [("Qwen/Qwen2-1.5B-Instruct", "2ebb13f1f55edeb5bd4b108d0ad589397a6ee4ac", "fp16", False),
        ("Qwen/Qwen2.5-1.5B-Instruct", "989aa7980e4cf806f80c7fef2b1adb7bc71aa306", "fp16", False),
        ("Qwen/Qwen2.5-3B-Instruct", "aa8e72537993ba99e69dfaafa59ed015b17504d1", "fp16", False),
        ("Qwen/Qwen2.5-3B-Instruct", "aa8e72537993ba99e69dfaafa59ed015b17504d1", "int8", False),
        ("Qwen/Qwen2.5-3B-Instruct", "aa8e72537993ba99e69dfaafa59ed015b17504d1", "nf4", False),
        ("Qwen/Qwen3-4B-Instruct-2507", "cdbee75f17c01a7cc42f958dc650907174af0554", "fp16", True),
        ("HuggingFaceTB/SmolLM2-1.7B-Instruct", "31b70e2e869a7173562077fd711b654946d38674", "fp16", False)],
    1: [("microsoft/Phi-3-mini-4k-instruct", "f39ac1d28e925b323eae81227eaba4464caced4e", "fp16", False),
        ("microsoft/Phi-3.5-mini-instruct", "2fe192450127e6a83f7441aef6e3ca586c338b77", "fp16", False),
        ("microsoft/Phi-3.5-mini-instruct", "2fe192450127e6a83f7441aef6e3ca586c338b77", "nf4", False),
        ("microsoft/Phi-4-mini-instruct", "cfbefacb99257ffa30c83adab238a50856ac3083", "fp16", False),
        ("ibm-granite/granite-3.1-2b-instruct", "bbc2aed595bd38bd770263dc3ab831db9794441d", "fp16", False),
        ("ibm-granite/granite-3.3-2b-instruct", "707f574c62054322f6b5b04b6d075f0a8f05e0f0", "fp16", False),
        ("HuggingFaceTB/SmolLM3-3B", "a07cc9a04f16550a088caea529712d1d335b0ac1", "fp16", True)],
}
FROZEN = _dt2.date(2026, 11, 23)
OUT = "/kaggle/working"

_FRAG = ["Thanks so much for sharing this", "lol that's hilarious", "I really don't get why people keep saying that",
         "This is exactly what I needed today", "Honestly I'm kind of worried about the exam tomorrow",
         "Wow, did not expect that ending at all", "Ugh, the smell in the subway was disgusting",
         "I'm so proud of my little brother for finishing the race", "Can someone explain what happened here?",
         "That's a fair point, I agree with you", "No, that's just wrong and you know it",
         "My grandpa passed away last week and I miss him", "I hope things get better for you soon",
         "Same here, nothing special going on", "The update is scheduled for Monday morning",
         "Oh I just realized I left my keys at work", "I would love to try that recipe sometime",
         "Sorry, I didn't mean to hurt anyone", "Phew, glad that's finally over",
         "This makes me so angry I can't even", "What a beautiful photo, great job", "I'm curious how this works in practice",
         "Not sure if this is sarcasm or not", "Meh, could have been worse", "That's so embarrassing, I wanted to hide",
         "Go team!!! Best season ever", "I'm a bit nervous about moving to a new city", "Well that was disappointing"]


def made_up(n, seed=7):
    rng = _random.Random(seed)
    return [". ".join(rng.sample(_FRAG, rng.choice([1, 1, 1, 2, 2, 3, 4]))) + rng.choice([".", "!", "", "?", " :)"])
            for _ in range(n)]


def load(repo, rev, quant):
    import torch
    from huggingface_hub import snapshot_download
    from transformers import AutoModelForCausalLM, AutoTokenizer
    t = _time.time()
    path = snapshot_download(repo, revision=rev, allow_patterns=["*.json", "*.safetensors", "tokenizer*", "*.model",
                                                                  "*.txt", "*.jinja", "*.tiktoken"])
    dl = _time.time() - t
    tok = AutoTokenizer.from_pretrained(path)
    kw = {"dtype": torch.float16, "device_map": {"": 0}}
    if quant in ("int8", "nf4"):
        from transformers import BitsAndBytesConfig
        kw["quantization_config"] = (BitsAndBytesConfig(load_in_8bit=True) if quant == "int8" else
                                     BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                                        bnb_4bit_compute_dtype=torch.float16))
    t = _time.time()
    model = AutoModelForCausalLM.from_pretrained(path, **kw).eval()
    return tok, model, path, round(dl, 1), round(_time.time() - t, 1)


def check_one(repo, rev, quant, think_off):
    import torch
    res = {"repo": repo, "revision": rev, "quant": quant}
    t0 = _time.time()
    tok, model, path, res["download_s"], res["load_s"] = load(repo, rev, quant)
    res["weights_gb"] = round(torch.cuda.memory_allocated() / 2 ** 30, 2)
    sc = SlotScorer(model, tok, PROMPT, thinking_off=think_off, frozen_date=FROZEN)
    res.update({"prefix_tokens": len(sc.cached), "true_id": sc.t_true, "false_id": sc.t_false,
                "template_dates_frozen": sc.dates_frozen, "rendered_head": sc.rendered_example[:300],
                "rendered_tail": sc.rendered_example[-300:]})
    texts = made_up(8, seed=1)
    a = sc.score(texts, True)
    b = sc.score(texts, False)
    c = [sc.score([x], False)[0] for x in texts]
    res["max_diff_cached_vs_uncached"] = max(abs(x - y) for ra, rb in zip(a, b) for x, y in zip(ra, rb))
    res["max_diff_cached_vs_single"] = max(abs(x - y) for ra, rc in zip(a, c) for x, y in zip(ra, rc))
    res["label_mismatch_cached_vs_single"] = sum((x > 0.5) != (y > 0.5) for ra, rc in zip(a, c) for x, y in zip(ra, rc))
    res["speed"] = {}
    texts = made_up(256, seed=2)
    for bs in (16, 32, 64, 96):
        try:
            torch.cuda.reset_peak_memory_stats()
            sc.score(texts[:bs])                      # 预热
            torch.cuda.synchronize()
            t = _time.time()
            probs = []
            for i in range(0, len(texts), bs):
                probs += sc.score(texts[i:i + bs])
            torch.cuda.synchronize()
            sec = _time.time() - t
            res["speed"][bs] = {"texts_per_s": round(len(texts) / sec, 2),
                                "peak_gb": round(torch.cuda.max_memory_allocated() / 2 ** 30, 2)}
        except torch.cuda.OutOfMemoryError:
            res["speed"][bs] = "OOM"
            gc.collect()
            torch.cuda.empty_cache()
            break
    flat = [p for r in probs for p in r]
    res["nan"] = sum(p != p for p in flat)
    res["labels_per_text"] = round(sum(p > 0.5 for p in flat) / len(probs), 2)
    res["neutral_rate"] = round(sum(r[-1] > 0.5 for r in probs) / len(probs), 3)
    res["mean_p_by_label"] = {lab: round(sum(r[k] for r in probs) / len(probs), 3) for k, lab in enumerate(LABELS)}
    res["total_s"] = round(_time.time() - t0, 1)
    del model, sc
    gc.collect()
    torch.cuda.empty_cache()
    return res


def worker(g):
    for repo, rev, quant, off in SPECS[g]:
        try:
            r = check_one(repo, rev, quant, off)
        except Exception as e:  # noqa: BLE001
            import traceback
            r = {"repo": repo, "quant": quant, "error": repr(e)[:800], "trace": traceback.format_exc()[-2000:]}
        print(_json.dumps(r)[:1500], flush=True)
        with open(f"{OUT}/check2_gpu{g}.jsonl", "a", encoding="utf-8") as f:
            f.write(_json.dumps(r) + "\n")
        if not any(s[0] == repo for s in SPECS[g][SPECS[g].index((repo, rev, quant, off)) + 1:]):
            _sp.run(["rm", "-rf", _os.path.expanduser("~/.cache/huggingface/hub/models--" + repo.replace("/", "--"))])


def main():
    info = {"t0": _time.time()}
    print(_sp.run(["nvidia-smi"], capture_output=True, text=True).stdout, flush=True)
    p = _sp.run([_sys.executable, "-m", "pip", "install", "-q", "bitsandbytes"], capture_output=True, text=True)
    info["pip_bitsandbytes"] = (p.returncode, p.stdout[-500:], p.stderr[-1500:])
    import torch
    import transformers
    info.update({"torch": torch.__version__, "transformers": transformers.__version__, "cuda": torch.version.cuda,
                 "gpus": [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())]})
    try:
        import bitsandbytes
        info["bitsandbytes"] = bitsandbytes.__version__
    except Exception as e:  # noqa: BLE001
        info["bitsandbytes"] = repr(e)[:500]
    print(info, flush=True)
    procs = [_sp.Popen([_sys.executable, "-u", __file__, "--worker", str(g)],
                       env={**_os.environ, "CUDA_VISIBLE_DEVICES": str(g)},
                       stdout=open(f"{OUT}/check2_gpu{g}.log", "w"), stderr=_sp.STDOUT)
             for g in (0, 1)]
    for pr in procs:
        pr.wait()
    runs = []
    for g in (0, 1):
        fn = f"{OUT}/check2_gpu{g}.jsonl"
        if _os.path.exists(fn):
            runs += [_json.loads(x) for x in open(fn, encoding="utf-8") if x.strip()]
    info["runs"] = runs
    info["total_s"] = round(_time.time() - info["t0"], 1)
    _json.dump(info, open(f"{OUT}/check2.json", "w"), indent=1)
    print("DONE", info["total_s"], flush=True)


if __name__ == "__main__":
    if len(_sys.argv) > 2 and _sys.argv[1] == "--worker":
        worker(int(_sys.argv[2]))
    else:
        main()
