# -*- coding: utf-8 -*-
"""T69 · 托管模型的新旧版本读 GoEmotions：GLM-4.7-Flash 与 GLM-5.3-Flash（按 artifacts/t69_glm_plan.md 第二节）

样本：T66 样本（data/goemotions/t66/t66_pool.jsonl 的前 10,000 条，样本哈希 6b23a7ef…，读入时核对）里的前 5,000 条。
提示词：prompts/goemotions_slots_v1.md（T66 用的同一份），用户消息 = 提示词 + "\\n\\nComment:\\n" + 评论（同 T66）。
模型设置与论文里的托管升级相同（scripts/t8_run_legacy.py 的 extra_body）：温度 0、do_sample 关；
GLM-5.3-Flash 只能开思考，强度用最低的 low；GLM-4.7-Flash 关思考。
每条评论最多两次机会（回答解析不出 28 个布尔值算一次失败）；限流、超时、5xx 不算机会，按 TRANSIENT_WAITS 等了再试。
密钥：网络代理替 open.bigmodel.cn 的请求带上用户的密钥，这里的 Authorization 头只是占位。
输出：data/goemotions/t69/runs/<运行>.jsonl（每行：编号、标签、机会次数、模型回报的名字、用量），
原始回复另存 data/goemotions/t69/runs/_raw/<运行>.jsonl（不进库）。可以中断后接着跑（跳过已完成的编号）。
用法（在 paper/ 下）：
  python scripts/t69_glm_runner.py --self-test [--pool <样本文件>]
  python scripts/t69_glm_runner.py --label ge69_glm47_r1 --model glm-4.7-flash [--workers 4]
  python scripts/t69_glm_runner.py --ping --model glm-4.7-flash          只发一条自己编的句子，检查密钥和接口
分段并行（T69 amendment 2，几个智谱账号各跑一段，之后用 scripts/t69_merge_parts.py 合成一个运行文件）：
  python scripts/t69_glm_runner.py --label ge69_glm47_r1 --model glm-4.7-flash --workers 6 \
      --start 2000 --stop 3500 --part p2 [--pool data/goemotions/t69/t69_sample.jsonl]
  --start/--stop 是样本顺序里的下标（前 5,000 条里的 [start, stop)），--part 让输出写到 <运行>.<part>.jsonl；
  --pool 给没有 T66 池文件的会话用（scripts/t69_fetch_sample.py 从官方 CSV 重建，样本哈希照样核对）。
  不加这几个参数时，行为与登记的版本相同。
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
POOL = os.path.join(W, "data", "goemotions", "t66", "t66_pool.jsonl")
SAMPLE_SHA = "6b23a7ef727d016317e33f84b74b6ce5dc462eb09cdd4e310cff48e9cf29d0fc"
PROMPT_PATH = os.path.join(W, "prompts", "goemotions_slots_v1.md")
OUT_DIR = os.path.join(W, "data", "goemotions", "t69", "runs")
URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
LABELS = ("admiration", "amusement", "anger", "annoyance", "approval", "caring", "confusion", "curiosity", "desire",
          "disappointment", "disapproval", "disgust", "embarrassment", "excitement", "fear", "gratitude", "grief", "joy",
          "love", "nervousness", "optimism", "pride", "realization", "relief", "remorse", "sadness", "surprise", "neutral")
RUNS = {"ge69_glm47_r1": "glm-4.7-flash", "ge69_glm53_r1": "glm-5.3-flash", "ge69_glm53_r2": "glm-5.3-flash"}
TEMPERATURE, MAX_TOKENS, TIMEOUT_S = 0.0, 4096, 600
TRANSIENT_WAITS = (15, 30, 60, 120, 240, 300, 300, 300)   # 同 scripts/t8_run_legacy.py；用完以后每次等 300 秒，最多 24 次
MAX_TRANSIENT = 32
N_SAMPLE, N_USE = 10_000, 5_000


def extra_body(model: str) -> dict:
    """与 scripts/t8_run_legacy.extra_body 对智谱模型的设置相同。"""
    if model.startswith("glm-5.3"):
        return {"do_sample": False, "thinking": {"type": "enabled"}, "reasoning_effort": "low"}
    return {"do_sample": False, "thinking": {"type": "disabled"}}


def request_body(model: str, instructions: str, text: str) -> dict:
    return {"model": model, "messages": [{"role": "user", "content": instructions + "\n\nComment:\n" + text}],
            "temperature": TEMPERATURE, "max_tokens": MAX_TOKENS, **extra_body(model)}


def parse(content: str | None):
    """回答 → 28 个布尔值（按 LABELS 的顺序），解析不出或缺键、值不是布尔就返回 None。允许 ```json 代码块和前后空白。"""
    if not content:
        return None
    s = content.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.S)
    if m:
        s = m.group(1)
    else:
        a, b = s.find("{"), s.rfind("}")
        if a < 0 or b < a:
            return None
        s = s[a:b + 1]
    try:
        obj = json.loads(s)
    except ValueError:
        return None
    if not isinstance(obj, dict) or set(obj) != set(LABELS) or not all(isinstance(obj[k], bool) for k in LABELS):
        return None
    return [bool(obj[k]) for k in LABELS]


def load_sample(n: int = N_USE, pool: str | None = None):
    """读 T66 的 10,000 条样本、核对哈希，返回前 n 条。pool：样本文件（默认 POOL；每行要有 record_id 和 text）。"""
    rows = []
    for line in io.open(pool or POOL, encoding="utf-8"):
        if line.strip():
            rows.append(json.loads(line))
            if len(rows) == N_SAMPLE:
                break
    canon = json.dumps([[r["record_id"], r["text"]] for r in rows], ensure_ascii=False, separators=(",", ":"))
    if hashlib.sha256(canon.encode("utf-8")).hexdigest() != SAMPLE_SHA:
        raise SystemExit("sample sha256 mismatch")
    return [(r["record_id"], r["text"].strip()) for r in rows[:n]]


class Transient(Exception):
    """限流、服务繁忙、超时、5xx：等一会儿再试，不算机会。"""


class Blocked(Exception):
    """内容审核拦下了这条输入（智谱 1301）：算一次机会。"""


class Fatal(Exception):
    """额度用完、密钥无效等：整个运行停下，这条不记，换密钥后接着跑。"""


QUOTA_HINTS = ("1113", "欠费", "余额", "资源包", "insufficient", "balance")
BLOCK_HINTS = ("1301", "敏感", "不安全", "sensitive", "unsafe")


def classify(code: int, payload: str) -> Exception:
    """智谱的错误 → 三类之一（判断看 HTTP 状态和返回里的错误码、提示词）。"""
    if any(h in payload for h in QUOTA_HINTS):
        return Fatal(f"HTTP {code} {payload[:300]}")
    if code == 429 or code >= 500:
        return Transient(f"HTTP {code} {payload[:300]}")
    if code == 400 and any(h in payload for h in BLOCK_HINTS):
        return Blocked(f"HTTP {code} {payload[:300]}")
    return Fatal(f"HTTP {code} {payload[:300]}")


def http_call(body: dict) -> dict:
    req = urllib.request.Request(URL, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer proxy-injected"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise classify(e.code, e.read()[:800].decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise Transient(repr(e))


def err_code(e: Exception) -> str:
    m = re.search(r'"code"\s*:\s*"?(\d+)', str(e))
    return m.group(1) if m else type(e).__name__


def read_one(model: str, instructions: str, rid: str, text: str, call=http_call, sleep=time.sleep, codes=None):
    """一条评论：最多两次机会；限流等暂时性错误不算机会；内容被拦算一次机会；Fatal 直接往外抛。
    返回 (结果行, 原始回复行)。codes：统计暂时性错误码的 dict（可选）。"""
    body = request_body(model, instructions, text)
    raw, transient_n, attempts = [], 0, 0
    while attempts < 2:
        try:
            resp = call(body)
        except Blocked as e:
            attempts += 1
            raw.append({"blocked": str(e)[:300]})
            continue
        except Transient as e:
            if codes is not None:
                k = err_code(e)
                codes[k] = codes.get(k, 0) + 1
            if transient_n >= MAX_TRANSIENT:
                return ({"id": rid, "labels": None, "attempts": attempts, "error": f"transient x{transient_n}: {e}"[:300]},
                        {"id": rid, "raw": raw})
            sleep(TRANSIENT_WAITS[min(transient_n, len(TRANSIENT_WAITS) - 1)] * (1 + 0.1 * random.random()))
            transient_n += 1
            continue
        attempts += 1
        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        content = msg.get("content")
        raw.append({"content": content, "reasoning_content": msg.get("reasoning_content"), "model": resp.get("model"),
                    "usage": resp.get("usage"), "finish_reason": (resp.get("choices") or [{}])[0].get("finish_reason")})
        labels = parse(content)
        if labels is not None:
            u = resp.get("usage") or {}
            return ({"id": rid, "labels": labels, "attempts": attempts, "model": resp.get("model"),
                     "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                     "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                     "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
                     "transient_retries": transient_n}, {"id": rid, "raw": raw})
    err = "blocked" if raw and all("blocked" in x for x in raw) else "unparseable or blocked twice"
    return ({"id": rid, "labels": None, "attempts": attempts, "error": err, "transient_retries": transient_n},
            {"id": rid, "raw": raw})


PART_RE = re.compile(r"^p[1-9]$")


def run(label: str, model: str, workers: int, n: int = N_USE, call=http_call, out_dir: str = OUT_DIR,
        sleep=time.sleep, start: int = 0, stop: int | None = None, part: str | None = None,
        pool: str | None = None) -> dict:
    """start/stop：只读样本顺序里 [start, stop) 这一段；part：输出写到 <label>.<part>.jsonl（分段并行用）。"""
    instructions = io.open(PROMPT_PATH, encoding="utf-8").read().rstrip("\n")
    if part is not None and not PART_RE.match(part):
        raise SystemExit("--part 要写成 p1…p9")
    items = load_sample(n, pool)[start:stop]
    os.makedirs(os.path.join(out_dir, "_raw"), exist_ok=True)
    name = label + ("." + part if part else "")
    out_path, raw_path = os.path.join(out_dir, name + ".jsonl"), os.path.join(out_dir, "_raw", name + ".jsonl")
    done = set()
    if os.path.exists(out_path):
        for line in io.open(out_path, encoding="utf-8"):
            if line.strip():
                done.add(json.loads(line)["id"])
    todo = [(rid, t) for rid, t in items if rid not in done]
    lock = threading.Lock()
    fo, fr = io.open(out_path, "a", encoding="utf-8"), io.open(raw_path, "a", encoding="utf-8")
    t0, counter, codes, stop = time.time(), {"n": 0, "failed": 0}, {}, {"fatal": None}

    def work(it):
        if stop["fatal"]:
            return
        try:
            res, raw = read_one(model, instructions, it[0], it[1], call=call, sleep=sleep, codes=codes)
        except Fatal as e:
            stop["fatal"] = stop["fatal"] or str(e)
            return
        res["finished_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        with lock:
            fo.write(json.dumps(res, ensure_ascii=False) + "\n")
            fo.flush()
            fr.write(json.dumps(raw, ensure_ascii=False) + "\n")
            fr.flush()
            counter["n"] += 1
            counter["failed"] += res["labels"] is None
            if counter["n"] % 200 == 0:
                print(f"{label} {len(done) + counter['n']}/{len(items)} failed {counter['failed']} {time.time() - t0:.0f}s "
                      f"transient {dict(codes)}", flush=True)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(work, todo))
    fo.close()
    fr.close()
    return {"label": label, "part": part, "range": [start, start + len(items)], "done_before": len(done),
            "done_now": counter["n"], "failed_now": counter["failed"], "seconds": round(time.time() - t0, 1),
            "transient_codes": codes, "stopped": stop["fatal"]}


PING_TEXT = "Thank you so much, this honestly made my day!"   # 自己编的句子，不是研究数据


def ping(model: str, call=http_call) -> int:
    """接口检查：发一条自己编的句子，看密钥能不能用、回答能不能解析。"""
    instructions = io.open(PROMPT_PATH, encoding="utf-8").read().rstrip("\n")
    try:
        res, _ = read_one(model, instructions, "ping", PING_TEXT, call=call)
    except Fatal as e:
        print("FATAL:", str(e)[:300], flush=True)
        return 3
    print(json.dumps({"parsed": res["labels"] is not None, "model": res.get("model"), "attempts": res["attempts"],
                      "transient_retries": res.get("transient_retries"),
                      "true_labels": [LABELS[i] for i, v in enumerate(res["labels"] or []) if v]}, ensure_ascii=False),
          flush=True)
    return 0 if res["labels"] is not None else 1


def self_test() -> int:
    import tempfile
    ok = True

    def check(cond, msg):
        nonlocal ok
        print(("通过 " if cond else "失败 ") + msg)
        ok = ok and bool(cond)

    good = "{" + ",".join(f'"{k}": {"true" if i in (2, 27) else "false"}' for i, k in enumerate(LABELS)) + "}"
    check(parse(good) == [i in (2, 27) for i in range(28)], "解析：合法的 JSON")
    check(parse("```json\n" + good + "\n```") is not None and parse("  " + good + "  ") is not None, "解析：代码块和空白")
    check(parse(good.replace('"neutral": true', '"neutral": "true"')) is None, "解析：值不是布尔 → None")
    check(parse(good.replace('"neutral": true', '"neutralx": true')) is None and parse("no json") is None, "解析：缺键、没有 JSON → None")
    check(extra_body("glm-5.3-flash") == {"do_sample": False, "thinking": {"type": "enabled"}, "reasoning_effort": "low"}
          and extra_body("glm-4.7-flash") == {"do_sample": False, "thinking": {"type": "disabled"}},
          "模型设置与 t8_run_legacy.extra_body 相同")
    b = request_body("glm-4.7-flash", "INSTR", "hello")
    check(b["messages"][0]["content"] == "INSTR\n\nComment:\nhello" and b["temperature"] == 0.0, "用户消息与温度")
    # 两次机会与暂时性错误
    seq = iter([Transient("429"), {"choices": [{"message": {"content": "oops"}}]},
                {"choices": [{"message": {"content": good}}], "model": "glm-x", "usage": {"prompt_tokens": 5}}])

    def fake(body):
        x = next(seq)
        if isinstance(x, Exception):
            raise x
        return x
    res, raw = read_one("glm-4.7-flash", "I", "c1", "t", call=fake, sleep=lambda s: None)
    check(res["labels"] is not None and res["attempts"] == 2 and res["transient_retries"] == 1 and len(raw["raw"]) == 2,
          "一次限流不算机会；第一次解析失败、第二次成功")
    seq2 = iter([{"choices": [{"message": {"content": "bad"}}]}] * 2)
    res2, _ = read_one("glm-4.7-flash", "I", "c2", "t", call=lambda b: next(seq2), sleep=lambda s: None)
    check(res2["labels"] is None and res2["attempts"] == 2, "两次都解析失败 → 失败，不再试")
    # 中断后接着跑
    with tempfile.TemporaryDirectory() as d:
        calls = {"n": 0}

        def fake_ok(body):
            calls["n"] += 1
            return {"choices": [{"message": {"content": good}}], "model": "glm-x", "usage": {}}
        r1 = run("x", "glm-4.7-flash", workers=3, n=30, call=fake_ok, out_dir=d)
        lines = io.open(os.path.join(d, "x.jsonl"), encoding="utf-8").read().splitlines()
        io.open(os.path.join(d, "x.jsonl"), "w", encoding="utf-8").write("\n".join(lines[:10]) + "\n")
        r2 = run("x", "glm-4.7-flash", workers=3, n=30, call=fake_ok, out_dir=d)
        ids = [json.loads(x)["id"] for x in io.open(os.path.join(d, "x.jsonl"), encoding="utf-8") if x.strip()]
        check(r1["done_now"] == 30 and r2["done_before"] == 10 and r2["done_now"] == 20 and len(set(ids)) == 30,
              "中断后接着跑：只补没做完的编号")
    # 内容被拦算一次机会；两次都被拦 → 失败
    seq3 = iter([Blocked("HTTP 400 1301"), {"choices": [{"message": {"content": good}}], "model": "m", "usage": {}}])

    def fake3(b):
        x = next(seq3)
        if isinstance(x, Exception):
            raise x
        return x
    r3, _ = read_one("glm-4.7-flash", "I", "c3", "t", call=fake3, sleep=lambda s: None)
    check(r3["labels"] is not None and r3["attempts"] == 2, "内容被拦算一次机会，第二次成功")
    seq4 = iter([Blocked("1301"), Blocked("1301")])

    def fake4(b):
        raise next(seq4)
    r4, _ = read_one("glm-4.7-flash", "I", "c4", "t", call=fake4, sleep=lambda s: None)
    check(r4["labels"] is None and r4["error"] == "blocked", "两次都被拦 → 失败（blocked）")
    check(isinstance(classify(429, '{"error":{"code":"1113","message":"余额不足"}}'), Fatal)
          and isinstance(classify(429, '{"error":{"code":"1305"}}'), Transient)
          and isinstance(classify(400, '{"error":{"code":"1301","message":"敏感"}}'), Blocked)
          and isinstance(classify(401, '{"error":{"code":"1001"}}'), Fatal) and isinstance(classify(503, ''), Transient),
          "错误分类：欠费 → 停；1305 → 等；1301 → 算机会；401 → 停；5xx → 等")
    # 额度用完：整个运行停下，那条不记；换密钥后接着跑能补齐
    with tempfile.TemporaryDirectory() as d:
        state = {"n": 0}

        def fake_quota(body):
            state["n"] += 1
            if state["n"] > 12:
                raise Fatal('HTTP 429 {"code":"1113"}')
            return {"choices": [{"message": {"content": good}}], "model": "m", "usage": {}}
        ra = run("y", "glm-5.3-flash", workers=1, n=30, call=fake_quota, out_dir=d)
        n_after_stop = sum(1 for x in io.open(os.path.join(d, "y.jsonl"), encoding="utf-8") if x.strip())
        rb = run("y", "glm-5.3-flash", workers=2, n=30, call=lambda b: {"choices": [{"message": {"content": good}}],
                                                                        "model": "m", "usage": {}}, out_dir=d)
        ids = [json.loads(x)["id"] for x in io.open(os.path.join(d, "y.jsonl"), encoding="utf-8") if x.strip()]
        check(ra["stopped"] and n_after_stop == 12 and rb["done_before"] == 12 and len(set(ids)) == 30 and len(ids) == 30,
              "额度用完 → 停下、不记那条；换密钥后接着跑补齐 30 条")
    # 分段并行：各段只读自己的下标范围、写各自的文件，几段合起来正好是全部，不重不漏
    with tempfile.TemporaryDirectory() as d:
        def fake_ok2(body):
            return {"choices": [{"message": {"content": good}}], "model": "glm-x", "usage": {}}
        whole = [rid for rid, _ in load_sample(40)]
        outs = [run("z", "glm-4.7-flash", workers=2, n=40, call=fake_ok2, out_dir=d, start=a, stop=b, part=p)
                for a, b, p in ((0, 15, "p1"), (15, 31, "p2"), (31, None, "p3"))]
        got = {p: [json.loads(x)["id"] for x in io.open(os.path.join(d, f"z.{p}.jsonl"), encoding="utf-8") if x.strip()]
               for p in ("p1", "p2", "p3")}
        check(set(got["p1"]) == set(whole[:15]) and set(got["p2"]) == set(whole[15:31]) and set(got["p3"]) == set(whole[31:])
              and sum(len(v) for v in got.values()) == 40 and not os.path.exists(os.path.join(d, "z.jsonl"))
              and [o["range"] for o in outs] == [[0, 15], [15, 31], [31, 40]], "分段：各段只读自己的范围、写各自的文件，合起来不重不漏")
        again = run("z", "glm-4.7-flash", workers=2, n=40, call=fake_ok2, out_dir=d, start=15, stop=31, part="p2")
        check(again["done_before"] == 16 and again["done_now"] == 0, "分段：中断后接着跑只补本段没做完的")
        bad = False
        try:
            run("z", "glm-4.7-flash", workers=1, n=40, call=fake_ok2, out_dir=d, part="x9")
        except SystemExit:
            bad = True
        check(bad, "分段：--part 只能是 p1…p9")
    check(ping("glm-4.7-flash", call=lambda b: {"choices": [{"message": {"content": good}}], "model": "m", "usage": {}}) == 0
          and ping("glm-4.7-flash", call=lambda b: (_ for _ in ()).throw(Fatal("HTTP 401"))) == 3, "接口检查：能解析 → 0；密钥无效 → 3")
    print("自检", "全部通过" if ok else "有失败")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--label", choices=sorted(RUNS))
    ap.add_argument("--model")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--stop", type=int, default=N_USE)
    ap.add_argument("--part")
    ap.add_argument("--pool")
    ap.add_argument("--ping", action="store_true")
    a = ap.parse_args()
    global POOL
    if a.pool:
        POOL = a.pool
    if a.self_test:
        return self_test()
    if a.ping:
        if a.model not in set(RUNS.values()):
            print("--ping 要给 --model：", sorted(set(RUNS.values())))
            return 2
        return ping(a.model)
    if not a.label or a.model != RUNS[a.label]:
        print("要给 --label 和与之相符的 --model：", RUNS)
        return 2
    if not 0 <= a.start < a.stop <= N_USE:
        print("要 0 <= --start < --stop <=", N_USE)
        return 2
    out = run(a.label, a.model, a.workers, start=a.start, stop=a.stop, part=a.part)
    print(json.dumps(out, ensure_ascii=False), flush=True)
    if out["stopped"]:
        print("STOPPED: 额度用完或密钥无效等，换密钥后用同样命令接着跑", flush=True)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
