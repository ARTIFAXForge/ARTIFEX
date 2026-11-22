# -*- coding: utf-8 -*-
"""T66 打分核心的自检（CPU，不用真权重）：用各模型真的分词器、对话模板和配置，把层数、宽度缩小后随机初始化，
核对四件事：
1) 切词：逐段拼起来的词元与整段一起切的完全相同（SlotScorer 初始化时自己会核对，不同就报错）；
2) 日期：模板里写「今天日期」的，换成了固定日期；
3) 缓存：用共享开头的缓存、不用缓存、一条一条单独算，三种算法给出的 28 个 d（true 与 false 的 logit 之差）相同
   （float32 下差 < 1e-4），标签相同（|d| < 1e-3 的除外）；
4) 读数：用解码器 + 输出层两行算的 d，与模型自己算整个词表 logits 再相减的结果相同（差 < 1e-4）。
用法：python scripts/t66_selftest.py <分词器与配置所在目录> [...]
"""
import datetime as dt
import os
import sys

import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from t66_core import LABELS, SlotScorer  # noqa: E402

TEXTS = ["Thanks a lot, that really helped!", "ok", "I can't believe they did that again. So annoying...",
         "Wow. Just wow. Did not see that coming at all, and honestly I'm a bit scared now.",
         "lol", "My dog passed away this morning.", "Is this the right thread for questions?"]
INSTR = ("You annotate the emotions expressed in short Reddit comments.\n\nLabels:\n" +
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
    torch.manual_seed(0)
    return AutoModelForCausalLM.from_config(cfg, dtype=torch.float32).eval()


def check(path):
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(path)
    model = tiny(path)
    sc = SlotScorer(model, tok, INSTR, thinking_off=True, frozen_date=dt.date(2026, 11, 23))
    today = dt.date.today()
    leaked = any(today.strftime(f) in sc.rendered_example for f in ("%B %d, %Y", "%d %B %Y", "%Y-%m-%d"))
    a = sc.score(TEXTS, use_prefix_cache=True)
    b = sc.score(TEXTS, use_prefix_cache=False)
    c = [sc.score([t], use_prefix_cache=False)[0] for t in TEXTS]
    d1 = max(abs(x - y) for ra, rb in zip(a, b) for x, y in zip(ra, rb))
    d2 = max(abs(x - y) for ra, rc in zip(a, c) for x, y in zip(ra, rc))
    lab_ok = all((x > 0) == (y > 0) for ra, rc in zip(a, c) for x, y in zip(ra, rc) if abs(x) > 1e-3)
    spread = (min(min(r) for r in a), max(max(r) for r in a))
    full, mine = sc.logits_check(TEXTS[2])
    d3 = abs(full - mine)
    ok = d1 < 1e-4 and d2 < 1e-4 and d3 < 1e-4 and lab_ok and not leaked
    print(f"{'PASS' if ok else 'FAIL'} {os.path.basename(os.path.dirname(os.path.dirname(path)))}: "
          f"cached-vs-uncached {d1:.2e}, cached-vs-single {d2:.2e}, labels same {lab_ok}, d range {spread[0]:.2f}..{spread[1]:.2f}, "
          f"head-vs-full-logits {d3:.2e}, "
          f"template had dates {sc.dates_frozen}, today's date leaked {leaked}, prefix tokens {len(sc.cached)}, "
          f"true/false ids {sc.t_true}/{sc.t_false}")
    return ok


if __name__ == "__main__":
    res = [check(p) for p in sys.argv[1:]]
    sys.exit(0 if all(res) else 1)
