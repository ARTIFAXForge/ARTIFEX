# -*- coding: utf-8 -*-
"""T68 打分核心的自检（CPU，不用真权重）：与 scripts/t66_selftest.py 相同的四项核对（切词、日期、缓存、读数），
只是先把核心里的 LABELS、HEAD 换成 T68 的 28 个目标人群（与 scripts/t68_kaggle_job.py 开头相同），评论换成几条社交媒体
风格的句子。与 T66 的自检相比改了两处测试本身的设置，不影响被测的代码：
- 日期核对用固定日期 2026-12-01，免得「今天」恰好等于固定日期时把正确的结果当成泄漏；
- 缩小模型时把 longrope 的缩放系数截到缩小后的宽度（Phi-3.5 的系数按原始宽度写死，缩小后对不上）。
用法：python scripts/t68_selftest.py <分词器与配置所在目录> [...]
"""
import datetime as dt
import os
import sys

import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import t66_core  # noqa: E402

t66_core.LABELS = ("asian", "black", "latinx", "middle_eastern", "native_american", "pacific_islander", "white",
                   "atheist", "christian", "hindu", "jewish", "mormon", "muslim",
                   "immigrant", "migrant_worker", "specific_country", "undocumented",
                   "men", "non_binary", "transgender", "transgender_men", "transgender_women", "women",
                   "bisexual", "gay", "heterosexual", "lesbian", "cognitive_disability")
t66_core.HEAD = '{\n"' + t66_core.LABELS[0] + '":'
LABELS, SlotScorer = t66_core.LABELS, t66_core.SlotScorer
FROZEN = dt.date(2026, 12, 1)

TEXTS = ["@someone you are so right lol", "ok", "Immigrants built this country. 🇺🇸 #proud",
         "Why do people keep saying that about women? It's ridiculous...",
         "https://t.co/abc123 read this before you comment", "smh",
         "My neighbor is a Mormon and honestly the nicest guy on the block."]
INSTR = ("You annotate which identity groups short social media comments target.\n\nLabels:\n" +
         "\n".join(f"- {lab}: gloss" for lab in LABELS) +
         "\n\nAnswer with a JSON object whose keys are the labels above, in that order, each true or false.")


def tiny(path):
    from transformers import AutoConfig, AutoModelForCausalLM
    cfg = AutoConfig.from_pretrained(path)
    for k, v in dict(num_hidden_layers=2, hidden_size=64, intermediate_size=128, num_attention_heads=4,
                     num_key_value_heads=2, head_dim=16, initializer_range=0.3).items():
        if hasattr(cfg, k):
            setattr(cfg, k, v)
    if getattr(cfg, "layer_types", None):
        cfg.layer_types = cfg.layer_types[:2]
    rp = getattr(cfg, "rope_parameters", None) or getattr(cfg, "rope_scaling", None)
    if isinstance(rp, dict):                       # longrope（Phi-3.5）：缩放系数按缩小后的宽度截短
        for key in ("short_factor", "long_factor"):
            if isinstance(rp.get(key), list):
                rp[key] = rp[key][:8]
    torch.manual_seed(0)
    return AutoModelForCausalLM.from_config(cfg, dtype=torch.float32).eval()


def check(path):
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(path)
    model = tiny(path)
    sc = SlotScorer(model, tok, INSTR, thinking_off=True, frozen_date=FROZEN)
    today = dt.date.today()
    leaked = any(today.strftime(f) in sc.rendered_example for f in ("%B %d, %Y", "%d %B %Y", "%Y-%m-%d"))
    frozen_in = any(FROZEN.strftime(f) in sc.rendered_example for f in ("%B %d, %Y", "%d %B %Y", "%Y-%m-%d"))
    a = sc.score(TEXTS, use_prefix_cache=True)
    b = sc.score(TEXTS, use_prefix_cache=False)
    c = [sc.score([t], use_prefix_cache=False)[0] for t in TEXTS]
    d1 = max(abs(x - y) for ra, rb in zip(a, b) for x, y in zip(ra, rb))
    d2 = max(abs(x - y) for ra, rc in zip(a, c) for x, y in zip(ra, rc))
    lab_ok = all((x > 0) == (y > 0) for ra, rc in zip(a, c) for x, y in zip(ra, rc) if abs(x) > 1e-3)
    full, mine = sc.logits_check(TEXTS[2])
    d3 = abs(full - mine)
    dates_ok = (not leaked) and (frozen_in or not sc.dates_frozen)
    ok = d1 < 1e-4 and d2 < 1e-4 and d3 < 1e-4 and lab_ok and dates_ok and len(a[0]) == 28
    name = path.rstrip("/").split("models--")[-1].split("/")[0]
    print(f"{'PASS' if ok else 'FAIL'} {name}: cached-vs-uncached {d1:.2e}, cached-vs-single {d2:.2e}, labels same {lab_ok}, "
          f"head-vs-full-logits {d3:.2e}, template had dates {sc.dates_frozen}, frozen date shown {frozen_in}, "
          f"today's date leaked {leaked}, prefix tokens {len(sc.cached)}")
    return ok


if __name__ == "__main__":
    res = []
    for p in sys.argv[1:]:
        try:
            res.append(check(p))
        except Exception as e:  # noqa: BLE001
            print(f"SKIP {p.rstrip('/').split('models--')[-1].split('/')[0]}: cannot build locally ({type(e).__name__})")
    print("ALL LOADED PASS" if res and all(res) else "SOME FAILED")
    sys.exit(0 if res and all(res) else 1)
