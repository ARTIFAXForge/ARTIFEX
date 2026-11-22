# -*- coding: utf-8 -*-
"""T66 · 逐类别读概率的打分核心（Kaggle 上的运行脚本把这个文件原样嵌进去；本机自检也用它）。

做法：一条用户消息 = 说明（含 28 个类别的一句话释义）+ 评论；助手的回答强制成一个 JSON 对象，
28 个键按固定顺序，形如 {\n"admiration": true,\n"amusement": false,\n ... "neutral": false\n}。
每到一个值的位置，比较模型给「true」与「false」两个词元的对数概率，P(true) = sigmoid(差)；
取大的那个接着往下写。这样得到的标签与「按这个 JSON 格式约束的贪心解码」相同，另外每个类别有一个概率。

切词：先把整段（对话模板 + 说明 + 评论 + 回答）当一个字符串切词，再按字符位置找出每个值是哪个词元、
两个值之间是哪些词元；初始化时核对「逐段拼起来的词元」与「整段一起切的词元」完全相同（全 true、全 false、
两种随机组合），不同就报错。这样不受各家分词器在段首加空格之类差别的影响。
加速：所有评论共用的开头（对话模板开头 + 说明，去掉最后一个词元）只算一次，KV 缓存复制给一批里的每条评论；
每条评论自己的部分整段切词后左边补齐。位置编号按真实词元连续计数，补齐的位置在注意力里屏蔽，
所以与整段从头算的结果相同（自检核对）。开头对不上的评论（理论上不会出现）退回不用缓存的算法。
日期：有的对话模板会写进「今天的日期」（Granite、SmolLM3），这里换成固定日期，保证不同日子跑的提示词逐字相同。
读数：不取整个词表的 logits，而是取解码器最后一层在该位置的隐藏状态 h，用输出层 true、false 两行在 float32 下算
d = (h·(w_true − w_false) + 偏置差) / 输出缩放（Granite 的 logits_scaling；其他模型为 1）。d 就是两者 logit 之差、
P(true) = sigmoid(d)；用 float32 算是为了分辨率：fp16 的 logit 只有约 0.02 的间隔，一万条里会出现大量并列值，
门槛对齐时没法按条数精确切分。标签 = d > 0，与贪心选择一致。score() 返回每条评论 28 个 d。
"""
from __future__ import annotations

import copy
import datetime as _dt
import random
import re

LABELS = ("admiration", "amusement", "anger", "annoyance", "approval", "caring", "confusion", "curiosity", "desire",
          "disappointment", "disapproval", "disgust", "embarrassment", "excitement", "fear", "gratitude", "grief", "joy",
          "love", "nervousness", "optimism", "pride", "realization", "relief", "remorse", "sadness", "surprise", "neutral")
SENTINEL = "⁣T66_COMMENT⁣"
_STRFTIME = re.compile(r"strftime_now\(\s*(['\"])(.*?)\1\s*\)")


def freeze_dates(template: str, day: _dt.date) -> str:
    """把模板里的 strftime_now('<格式>') 换成固定日期按同一格式写出的字面量。"""
    return _STRFTIME.sub(lambda m: repr(day.strftime(m.group(2))), template)


def answer_text(values) -> str:
    """values: 28 个 bool。返回完整的回答字符串（含右花括号）。"""
    body = ",\n".join(f'"{lab}": {"true" if v else "false"}' for lab, v in zip(LABELS, values))
    return "{\n" + body + "\n}"


HEAD = '{\n"' + LABELS[0] + '":'


class SlotScorer:
    def __init__(self, model, tok, instructions: str, *, thinking_off: bool = False, frozen_date: _dt.date | None = None,
                 device=None):
        self.model, self.tok = model, tok
        self.device = device if device is not None else (next(model.parameters()).device if model is not None else "cpu")
        template = tok.chat_template
        if isinstance(template, dict):
            template = template.get("default")
        if not isinstance(template, str):
            raise ValueError("tokenizer has no single chat template")
        self.dates_frozen = bool(_STRFTIME.search(template))
        if frozen_date is not None:
            template = freeze_dates(template, frozen_date)
        msgs = [{"role": "user", "content": instructions + "\n\nComment:\n" + SENTINEL}]
        kw = {"enable_thinking": False} if thinking_off else {}
        rendered = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, chat_template=template, **kw)
        if rendered.count(SENTINEL) != 1:
            raise ValueError("chat template does not keep the comment placeholder exactly once")
        self.pre, self.post = rendered.split(SENTINEL)
        self.rendered_example = rendered.replace(SENTINEL, "<COMMENT>")
        pre_ids = self._enc(self.pre)
        self.cached = pre_ids[:-1]          # 最后一个词元留给每条评论自己切，免得与评论开头合并
        self._derive_answer_tokens()
        self._verify()
        self._prefix_cache = None

    # ---- 切词 ----
    def _enc(self, s):
        return self.tok.encode(s, add_special_tokens=False)

    def _derive_answer_tokens(self):
        """从整段切词里按字符位置找出每个值的词元和值之间的词元。"""
        ctx = self.pre + "x" + self.post
        found = {}
        for flag in (True, False):
            ans = answer_text([flag] * len(LABELS))
            enc = self.tok(ctx + ans, add_special_tokens=False, return_offsets_mapping=True)
            ids, offs = enc["input_ids"], enc["offset_mapping"]
            word = "true" if flag else "false"
            spans, pos = [], len(ctx)
            for lab in LABELS:
                k = (ctx + ans).index(f'"{lab}": {word}', pos)
                s = k + len(f'"{lab}": ')
                spans.append((s, s + len(word)))
                pos = s + len(word)
            idx = []
            for s, e in spans:
                hit = [j for j, (a, b) in enumerate(offs) if a < e and b > s]
                if len(hit) != 1:
                    raise ValueError(f"value '{word}' is not exactly one token here: {[ids[j] for j in hit]}")
                a, b = offs[hit[0]]
                if b > e or a < s - 1:
                    raise ValueError(f"value token for '{word}' merges with neighbouring text: offsets {(a, b)} vs {(s, e)}")
                idx.append(hit[0])
            vals = {ids[j] for j in idx}
            if len(vals) != 1:
                raise ValueError(f"'{word}' maps to different tokens at different slots: {vals}")
            keys = [ids[idx[k - 1] + 1: idx[k]] for k in range(1, len(LABELS))]
            found[flag] = (vals.pop(), keys, ids[idx[-1] + 1:])
        if found[True][1] != found[False][1]:
            raise ValueError("tokens between values depend on the values")
        self.t_true, self.t_false = found[True][0], found[False][0]
        if self.t_true == self.t_false:
            raise ValueError("true and false share a token")
        self.keys = [None] + found[True][1]      # keys[k] (k >= 1): 第 k-1 个值之后、第 k 个值之前的词元
        self.tail = found[True][2]

    def _comment_ids(self, text):
        ids = self._enc(self.pre + text + self.post + HEAD)
        P = len(self.cached)
        return (ids[P:], True) if ids[:P] == self.cached else (ids, False)

    def _verify(self):
        rng = random.Random(20261122)
        patterns = [[True] * len(LABELS), [False] * len(LABELS)] + [[rng.random() < 0.5 for _ in LABELS] for _ in range(2)]
        for text in ("x", "This is a made-up comment, isn't it?"):
            part, ok = self._comment_ids(text)
            if not ok:
                raise ValueError("comment tokens do not start with the cached prefix for a plain test comment")
            for vals in patterns:
                built = self.cached + part
                for k, v in enumerate(vals):
                    if k > 0:
                        built = built + self.keys[k]
                    built = built + [self.t_true if v else self.t_false]
                built = built + self.tail
                joint = self._enc(self.pre + text + self.post + answer_text(vals))
                if built != joint:
                    raise ValueError("slot-by-slot tokens differ from tokenizing the whole answer at once")

    # ---- 打分 ----
    def _decoder(self):
        dec = self.model.get_decoder() if hasattr(self.model, "get_decoder") else self.model.model
        return dec if dec is not None else self.model.model

    def _head(self):
        """输出层 true、false 两行之差（float32）、偏置差、输出缩放。不支持带 logit 软截断的模型。"""
        cfg = self.model.config
        if getattr(cfg, "final_logit_softcapping", None):
            raise ValueError("models with final logit softcapping are not supported")
        head = self.model.get_output_embeddings()
        w = head.weight[self.t_true].float() - head.weight[self.t_false].float()
        b = getattr(head, "bias", None)
        c = float(b[self.t_true].float() - b[self.t_false].float()) if b is not None else 0.0
        scale = float(getattr(cfg, "logits_scaling", 1.0) or 1.0)
        return w, c, scale

    def _forward(self, **kw):
        """解码器前向：返回 (最后一个位置的 d, KV 缓存)。"""
        o = self._decoder()(**kw, use_cache=True)
        h = o.last_hidden_state[:, -1, :].float()
        return (h @ self._w + self._c) / self._scale, o.past_key_values

    def logits_check(self, text):
        """核对：用解码器 + 两行输出层算的 d，与模型自己算整个词表 logits 再相减的结果（第一个值的位置）。"""
        import torch
        ids = torch.tensor([self.cached + self._comment_ids(text)[0]], device=self.device)
        with torch.no_grad():
            full = self.model(input_ids=ids).logits[0, -1].float()
            self._w, self._c, self._scale = self._head()
            mine, _ = self._forward(input_ids=ids)
        return float(full[self.t_true] - full[self.t_false]), float(mine[0])

    def _prefix_kv(self):
        import torch
        if self._prefix_cache is None:
            ids = torch.tensor([self.cached], device=self.device)
            with torch.no_grad():
                _, self._prefix_cache = self._forward(input_ids=ids)
        return self._prefix_cache

    def score(self, texts, use_prefix_cache: bool = True):
        """每条评论 → 28 个 d（true 与 false 的 logit 之差，P(true) = sigmoid(d)）；标签 = d > 0，与贪心选择一致。
        返回列表，顺序同输入。"""
        parts = [self._comment_ids(t) for t in texts]
        out = [None] * len(texts)
        cached_idx = [i for i, (_, ok) in enumerate(parts) if ok and use_prefix_cache]
        plain_idx = [i for i, (_, ok) in enumerate(parts) if not (ok and use_prefix_cache)]
        if cached_idx:
            seqs = [parts[i][0] for i in cached_idx]
            for i, r in zip(cached_idx, self._run(seqs, cached=True)):
                out[i] = r
        if plain_idx:
            seqs = [(self.cached + parts[i][0]) if parts[i][1] else parts[i][0] for i in plain_idx]
            for i, r in zip(plain_idx, self._run(seqs, cached=False)):
                out[i] = r
        return out

    def _run(self, seqs, cached):
        import torch
        tok, dev = self.tok, self.device
        if not hasattr(self, "_w"):
            self._w, self._c, self._scale = self._head()
        pad = tok.pad_token_id if tok.pad_token_id is not None else tok.eos_token_id
        B, L = len(seqs), max(len(s) for s in seqs)
        inp = torch.full((B, L), pad, dtype=torch.long)
        msk = torch.zeros((B, L), dtype=torch.long)
        for i, s in enumerate(seqs):
            inp[i, L - len(s):] = torch.tensor(s)
            msk[i, L - len(s):] = 1
        inp, msk = inp.to(dev), msk.to(dev)
        with torch.no_grad():
            if cached:
                P = len(self.cached)
                past = copy.deepcopy(self._prefix_kv())
                past.batch_repeat_interleave(B)
                att = torch.cat([torch.ones((B, P), dtype=torch.long, device=dev), msk], dim=1)
                pos = (P + msk.cumsum(-1) - 1).clamp(min=P)
                d, past = self._forward(input_ids=inp, attention_mask=att, position_ids=pos, past_key_values=past)
            else:
                att = msk
                pos = (msk.cumsum(-1) - 1).clamp(min=0)
                d, past = self._forward(input_ids=inp, attention_mask=att, position_ids=pos)
            nxt = pos[:, -1:] + 1
            res = torch.empty((B, len(LABELS)), dtype=torch.float32, device=dev)
            for k in range(len(LABELS)):
                res[:, k] = d
                if k == len(LABELS) - 1:
                    break
                choice = torch.where(d > 0, self.t_true, self.t_false)
                step = torch.cat([choice[:, None], torch.tensor(self.keys[k + 1], device=dev).repeat(B, 1)], dim=1)
                att = torch.cat([att, torch.ones_like(step)], dim=1)
                pos = nxt + torch.arange(step.shape[1], device=dev)[None, :]
                d, past = self._forward(input_ids=step, attention_mask=att, position_ids=pos, past_key_values=past)
                nxt = pos[:, -1:] + 1
        return res.cpu().tolist()
