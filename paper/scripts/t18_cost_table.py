# -*- coding: utf-8 -*-
"""T18 · 成本表（只描述，不检验）：每把尺子每千份岗位的 token、花费、耗时，和人工的一致性，桥接的代价

T18 原来是「成本-质量前沿」，16 号里改成一张小表。数字都取自已经跑出来的东西，不重跑任何东西：
- DeepSeek：语料快照里 7 月抽取时记下的用量（输入分缓存命中 / 未命中、输出、耗时），只取 deepseek-v4-flash + prompt 1.2.0 的记录。
  存档只记了最后一次回复的用量，当时如果有格式重试，真实花费会更高，所以是下限；
- GLM-5.3-Flash、GLM-4.7-Flash：读 `_raw/<label>/` 里的原始回复，每行一次请求，按岗位累加 usage（含缓存命中、思考 token）。
  格式不合规时程序会把错误发回去再问一轮（和 7 月的流程一样），这些请求也要付钱，都算在内；失败岗位的请求也算，按成功份数平摊；
- 4B：每批的 batch_seconds 除以这一批的条数，得到每条的 GPU 秒数（本机 RTX 4070 笔记本 8 GB，nf4；白天、夜里、窗口前后台混在一起）；
- 人工：T5 主项目导出里每次标注的 lead_time，所有账号合在一起取中位，不按账号报。
价格写在 PRICES 里，注明页面和查看时间。DeepSeek 的旧名字现在由后继模型按 Flash 价服务，7 月当时的价格已经查不到。
和人工的一致性读 T41 的结果，桥接效率读 T50 的结果，都不重算。还在跑的运行照样算（份数不足的会标出来），跑完重跑本脚本即可。

用法（后端 Python，在 paper/ 下）：python scripts/t18_cost_table.py → artifacts/t18_cost_table.{md,json}
"""
from __future__ import annotations

import collections
import datetime
import glob
import importlib.util
import io
import json
import os
import re
import statistics
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W, D, OUT = paths.PAPER, paths.DATA, paths.ARTIFACTS
_spec = importlib.util.spec_from_file_location("t17", os.path.join(W, "scripts", "t17_eval_t5.py"))
t17 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t17)                         # 复用 T5 导出的读入（lead_time）

EXPORT = os.path.join(D, "annotation_results", "T5_export_20261028-2256.json")
N_TRAIN_4B = 11642                                    # 4B 训练集条数（T45 用的 归*/train.jsonl 行数）
POWER_KW, YUAN_PER_KWH = (0.10, 0.15), 0.6            # 4B 电费的假设：整机功率没实测（GPU 板卡读数约 25–60 瓦）

# 元 / 百万 token：(输入未命中, 缓存命中, 输出)，以及来源
PRICES = {
    "ds_off": ((1.0, 0.02, 4.0), "DeepSeek 官方价格页（2026-10-29 17:13 查看）：旧名 deepseek-v4-flash 现由 "
                                 "DeepSeek-V4.1-Flash-1017 按 Flash 价服务"),
    "ds_peak": ((2.0, 0.04, 8.0), "同上；高峰是北京时间工作日 9–12、14–18 点"),
    "glm53": ((0.8, 0.23, 2.8), "bigmodel.cn/pricing（2026-10-30 13:10 查看）：GLM-5.3-Flash"),
    "glm53_half": ((0.4, 0.115, 1.4), "同上，限时五折，页面没写截止日期"),
    "free": ((0.0, 0.0, 0.0), "同上：GLM-4.7-Flash 输入、输出、缓存都免费"),
}
PRICE_NAME = {"ds_off": "闲时", "ds_peak": "高峰", "glm53": "标准价", "glm53_half": "五折", "free": "免费"}
GLM53 = ("glm53", "glm53_half")
# (尺子, 数据, 运行文件（相对 data/，可带通配；archive: 表示语料快照里的 7 月存档，后面是岗位清单）, 应有份数, 价格)
RUNS = [
    ("DeepSeek-V4-Flash（7 月存档）", "中文 T5", "archive:t8/T8_docs.jsonl", 300, ("ds_off", "ds_peak")),
    ("DeepSeek-V4-Flash（7 月存档）", "中文文档池", "archive:t33/pool_docs.jsonl", 4774, ("ds_off", "ds_peak")),
    ("GLM-5.3-Flash（低强度思考）", "中文 T5（r1）", "t8/runs/glm53flash_r1.jsonl", 300, GLM53),
    ("GLM-5.3-Flash（低强度思考）", "中文文档池", "t33/glm_pool/glm53flash_pool.jsonl", 4774, GLM53),
    ("GLM-5.3-Flash（低强度思考）", "英文 SkillSpan", "english/runs/ss_glm53_r1.jsonl", 263, GLM53),
    ("GLM-5.3-Flash（低强度思考）", "英文 NYC Jobs", "english/runs/nyc_glm53_r1.jsonl", 1315, GLM53),
    ("GLM-5.3-Flash（低强度思考）", "英文 USAJOBS", "english/runs/uj_glm53_r1.jsonl", 1000, GLM53),
    ("GLM-4.7-Flash（免费）", "中文 T5", "t8/runs/glm47flash_r1.jsonl", 300, ("free",)),
    ("GLM-4.7-Flash（免费）", "英文 SkillSpan", "english/runs/ss_glm47_r1.jsonl", 263, ("free",)),
    ("GLM-4.7-Flash（免费）", "英文 NYC Jobs", "english/runs/nyc_glm47_r1*.jsonl", 1315, ("free",)),   # 含分份文件
    ("GLM-4.7-Flash（免费）", "英文 USAJOBS", "english/runs/uj_glm47_r1*.jsonl", 1000, ("free",)),
    ("4B 蒸馏（本机 GPU）", "中文 T5（r1）", "model_runs/4b_ckpt2100/T5_r1.jsonl", 300, ()),
    ("4B 蒸馏（本机 GPU）", "中文文档池", "model_runs/4b_ckpt2100/pool_r1.jsonl", 4774, ()),
]


def read_run(pattern: str) -> list:
    """一次运行的行，按 record_id 去重：接口运行只留成功的那条（补试成功的算成功），4B 每条只跑一次、全留。"""
    best = {}
    for p in sorted(glob.glob(os.path.join(D, pattern))):
        with io.open(p, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    if r.get("status", "succeeded") == "succeeded":
                        best[r["record_id"]] = r
    return list(best.values())


def read_raw(pattern: str) -> dict | None:
    """`_raw/<label>/<record_id>.jsonl` 里有 usage 的请求，按岗位累加：[请求数, 输入, 其中缓存命中, 输出, 其中思考, 第一次请求的输入]。"""
    label = os.path.basename(pattern).split(".")[0].rstrip("*")
    folder = os.path.join(D, os.path.dirname(pattern), "_raw", label)
    if not os.path.isdir(folder):
        return None
    per_doc = collections.defaultdict(lambda: [0, 0, 0, 0, 0, 0])
    for p in glob.glob(os.path.join(folder, "*.jsonl")):
        rid = os.path.splitext(os.path.basename(p))[0]
        with io.open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    u = (json.loads(line).get("response") or {}).get("usage")
                except (json.JSONDecodeError, AttributeError):
                    continue
                if isinstance(u, dict) and u.get("prompt_tokens") is not None:
                    d = per_doc[rid]
                    if d[0] == 0:
                        d[5] = u.get("prompt_tokens") or 0
                    d[0] += 1
                    d[1] += u.get("prompt_tokens") or 0
                    d[2] += (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
                    d[3] += u.get("completion_tokens") or 0
                    d[4] += (u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    return per_doc


def read_archive(ids_file: str) -> list:
    """语料快照里这些岗位的 7 月 DeepSeek 抽取用量。快照很大：先用正则挑出含目标 id 的行再解析。"""
    with io.open(os.path.join(D, ids_file), encoding="utf-8") as f:
        ids = {json.loads(x)["record_id"] for x in f if x.strip()}
    pat, rows = re.compile(r'"record_id":\s*"([^"]+)"'), []
    with io.open(paths.external("corpus"), encoding="utf-8") as f:
        for line in f:
            if not ids.intersection(pat.findall(line)):
                continue
            r = json.loads(line)
            if (r.get("record_id") in ids and r.get("model_name") == "deepseek-v4-flash" and r.get("prompt_version") == "1.2.0"
                    and r.get("output_tokens")):
                rows.append({"record_id": r["record_id"], "input_tokens": r["input_tokens"], "output_tokens": r["output_tokens"],
                             "cache_hit": r.get("prompt_cache_hit_tokens") or 0, "latency_ms": r.get("latency_ms"),
                             "extracted_at": r.get("extracted_at")})
    return rows


def cost(miss: float, hit: float, out: float, key: str) -> float:
    p = PRICES[key][0]
    return (miss * p[0] + hit * p[1] + out * p[2]) / 1e6


def summarize(rows: list, raw: dict | None, prices: tuple) -> dict:
    mean = lambda v: round(statistics.fmean(v), 1) if v else None
    med = lambda v: round(statistics.median(v), 1) if v else None
    s = {"n": len(rows), "source": "rows"}
    if raw:                                           # 接口：按原始回复算总用量，平摊到成功的份数
        tot = [sum(d[i] for d in raw.values()) for i in range(5)]
        n = max(len(rows), 1)
        s.update(source="raw", requests_per_doc=round(tot[0] / n, 2), input_mean=round(tot[1] / n, 1),
                 cache_hit_mean=round(tot[2] / n, 1), output_mean=round(tot[3] / n, 1), reasoning_mean=round(tot[4] / n, 1),
                 docs_with_requests=len(raw),
                 requests_hist={str(k): v for k, v in sorted(collections.Counter(d[0] for d in raw.values()).items())})
        s["cost_per_1000"] = {k: round(1000 * cost(tot[1] - tot[2], tot[2], tot[3], k) / n, 2) for k in prices}
    elif rows:
        inp, out = [r["input_tokens"] for r in rows], [r["output_tokens"] for r in rows]
        hit = [r.get("cache_hit", 0) for r in rows]
        s.update(input_mean=mean(inp), cache_hit_mean=mean(hit), output_mean=mean(out))
        s["cost_per_1000"] = {k: round(1000 * cost(s["input_mean"] - s["cache_hit_mean"], s["cache_hit_mean"], s["output_mean"], k), 2)
                              for k in prices}
    lat = [r["latency_ms"] / 1000 for r in rows if r.get("latency_ms")]
    s["latency_median_s"] = med(lat)
    if rows and "batch_seconds" in rows[0]:            # 4B：一批的耗时平摊到这批的每一条
        size = collections.Counter(r["batch_index"] for r in rows)
        gpu = [r["batch_seconds"] / size[r["batch_index"]] for r in rows]
        s["gpu_s_median"], s["gpu_s_mean"] = med(gpu), mean(gpu)
        hours = s["gpu_s_mean"] * 1000 / 3600
        s["gpu_hours_per_1000"] = round(hours, 1)
        s["electricity_yuan_per_1000"] = [round(hours * kw * YUAN_PER_KWH, 2) for kw in POWER_KW]
        s.pop("cost_per_1000", None)
    if rows and "extracted_at" in rows[0]:
        days = sorted(r["extracted_at"][:10] for r in rows if r.get("extracted_at"))
        s["extracted_between"] = [days[0], days[-1]]
    return s


def first_pass(archive_rows: list, glm_raw: dict) -> dict:
    """第一次请求就过格式校验的比例。GLM-5.3 直接数请求数；DeepSeek 存档只有最后一次回复的输入长度，只能推断：
    同一份岗位上，它和 GLM 第一次请求的输入之比若明显偏大（> 1.6），说明最后一次回复前面还有一轮。两家分词器不同，所以只是推断。"""
    one = sum(1 for d in glm_raw.values() if d[0] == 1)
    ratio = [r["input_tokens"] / glm_raw[r["record_id"]][5] for r in archive_rows
             if r["record_id"] in glm_raw and glm_raw[r["record_id"]][5]]
    return {"glm53_pool_first_pass": round(one / len(glm_raw), 4), "n_glm": len(glm_raw),
            "deepseek_ratio_median": round(statistics.median(ratio), 3),
            "deepseek_inferred_retry_share": round(sum(x > 1.6 for x in ratio) / len(ratio), 4), "n_ratio": len(ratio)}


def human_minutes() -> dict:
    lt = [a["lead_time"] / 60 for anns in t17.parse_export(EXPORT).values() for a in anns
          if isinstance(a.get("lead_time"), (int, float))]
    m = statistics.median(lt)
    return {"n": len(lt), "median_minutes": round(m, 2), "hours_per_1000": round(m * 1000 / 60, 1)}


def agreement() -> list:
    d = json.load(io.open(os.path.join(OUT, "t41_matching_ladder.json"), encoding="utf-8"))
    pick = [("人对人（双标 67 条）", d["doubles"]["人1 vs 人2"]), ("人工首标 vs DeepSeek（299 条）", d["all"]["人工首标 vs DeepSeek"]),
            ("人工首标 vs 4B（299 条）", d["all"]["人工首标 vs 4B_r1"]), ("人工首标 vs GLM-5.3（299 条）", d["all"]["人工首标 vs GLM_r1"])]
    return [{"pair": name, **{lv: v[lv]["mean_jaccard"] for lv in ("L1", "L3", "L5")}} for name, v in pick]


def bridge(cost_new: dict) -> list:
    """每个 1,000 份的窗口：拿新尺子补测旧窗口的 f 份。效率 e(f) 是 T50 的逐技能中位（全部 / S / T）。"""
    e = json.load(io.open(os.path.join(OUT, "t50_critical_window_glm.json"), encoding="utf-8"))["summary"]
    rows = [{"f": f, "docs": round(1000 * f), "cost": {k: round(f * v, 2) for k, v in cost_new.items()},
             "eff": {g: e[g]["eff_median"][str(f)] for g in ("all", "S", "T")}} for f in (0.1, 0.3, 0.5)]
    return rows + [{"f": 1.0, "docs": 1000, "cost": dict(cost_new), "eff": {"all": 1.0, "S": 1.0, "T": 1.0}}]


def fmt(x, nd=0):
    return "—" if x is None else f"{x:,.{nd}f}"


def write_md(o: dict, path: str) -> None:
    L = []
    w = L.append
    w("# T18 · 成本表：每把尺子每千份岗位要多少钱、多少时间，和人工有多一致\n")
    w(f"> 由 `scripts/t18_cost_table.py` 生成（{o['run_at']}）。只描述，不检验。标「在跑」的运行还没跑完，跑完重跑本脚本。\n")
    w("## 一、每千份岗位的用量和花费\n")
    w("| 尺子 | 数据 | 份数 | 每份请求数 | 每份输入 token（其中缓存命中） | 每份输出 token（其中思考） | 每千份花费（元） | 每份耗时（中位） |")
    w("|---|---|---:|---:|---|---|---|---|")
    for r in o["runs"]:
        s = r["stats"]
        if r["file"].startswith("archive:"):
            n = f"{s['n']:,}" + ("" if s["n"] >= r["target"] else f"（存档缺 {r['target'] - s['n']} 份）")
        else:
            n = f"{s['n']:,}" + ("" if s["n"] >= r["target"] else f" / {r['target']:,}（在跑）")
        req = fmt(s.get("requests_per_doc"), 2) if s.get("requests_per_doc") else ("1" if "gpu_s_mean" in s else "—")
        inp = fmt(s["input_mean"]) + (f"（{fmt(s['cache_hit_mean'])}）" if s.get("cache_hit_mean") else "")
        out = fmt(s["output_mean"]) + (f"（{fmt(s['reasoning_mean'])}）" if s.get("reasoning_mean") else "")
        if "electricity_yuan_per_1000" in s:
            lo, hi = s["electricity_yuan_per_1000"]
            money = f"电费约 {lo:.2f}–{hi:.2f}"
        else:
            money = "；".join(f"{PRICE_NAME[k]} {v:,.2f}" for k, v in s.get("cost_per_1000", {}).items()) or "—"
        if "gpu_s_mean" in s:
            t = f"GPU {fmt(s['gpu_s_median'])} 秒（每千份 {s['gpu_hours_per_1000']} GPU 小时）"
        else:
            t = f"{fmt(s['latency_median_s'])} 秒" if s.get("latency_median_s") else "—"
        w(f"| {r['instrument']} | {r['data']} | {n} | {req} | {inp} | {out} | {money} | {t} |")
    h = o["human"]
    w(f"| 人工 | 中文 T5 | {h['n']} 次标注 | — | — | — | 约 {h['hours_per_1000']:,.0f} 工时 | {h['median_minutes']} 分钟 |")
    w("")
    w("- 接口的用量取自原始回复，含格式重试的请求和失败岗位的请求，平摊到成功的份数；DeepSeek 存档只记了最后一次回复的用量，是下限。")
    fp = o["first_pass"]
    w(f"- 第一次请求就过格式校验的比例（中文文档池）：GLM-5.3 只有 {fp['glm53_pool_first_pass']:.1%}（{fp['n_glm']:,} 份），其余都是程序按 7 月流程"
      f"把校验错误发回去、再问一轮才合格。DeepSeek 只能推断：同一份岗位上，存档里最后一次回复的输入是 GLM 第一次请求的 "
      f"{fp['deepseek_ratio_median']} 倍（中位），明显偏大（> 1.6 倍）、像是前面还有一轮的占 {fp['deepseek_inferred_retry_share']:.1%}。"
      "英文运行换了只要技能列表的简单格式，两个模型都一次就过。")
    w("- 接口的「每份耗时」是一次请求的时长，不是整批跑完的时间：整批时间取决于并发和排队（GLM-4.7 免费接口白天常排队，"
      "同样的份数白天比夜里慢好几倍）。英文运行的行里没记时长。")
    w(f"- 4B 的一次性成本没算进每千份：训练集 {N_TRAIN_4B:,} 份要先请 DeepSeek 标注"
      f"（按上表文档池的单价，闲时约 {o['distill_labels_yuan']['ds_off']:,.0f} 元、高峰约 {o['distill_labels_yuan']['ds_peak']:,.0f} 元），"
      "训练在别的机器上做，算力没有记录。")
    w(f"- 4B 电费按整机 {POWER_KW[0]}–{POWER_KW[1]} 千瓦、{YUAN_PER_KWH} 元/度估，整机功率没实测。")
    a, b = next(r for r in o["runs"] if r["file"] == "archive:t33/pool_docs.jsonl")["stats"]["extracted_between"]
    w(f"- DeepSeek 存档（文档池）的抽取日期：{a} 至 {b}。")
    w("\n价格来源（元 / 百万 token：输入未命中、缓存命中、输出）：\n")
    for k, (p, src) in PRICES.items():
        w(f"- {PRICE_NAME[k]}：{p[0]} / {p[1]} / {p[2]}。{src}")
    w("\n## 二、和人工的一致性（T5，平均 Jaccard，读 T41）\n")
    w("| 比较 | L1 规则（主口径） | L3 包含 | L5 类别 |")
    w("|---|---:|---:|---:|")
    for x in o["agreement"]:
        w(f"| {x['pair']} | {x['L1']:.3f} | {x['L3']:.3f} | {x['L5']:.3f} |")
    w("| GLM-4.7 | T5 跑完后补 | | |")
    w("\n## 三、桥接的代价（每个 1,000 份的窗口；新尺子 GLM-5.3，中文文档池单价；效率读 T50）\n")
    w("| 补测比例 | 补测份数 | 花费（元） | 等效于全部重测的比例 e(f)：全部 / S / T |")
    w("|---:|---:|---|---|")
    for x in o["bridge"]:
        money = "；".join(f"{PRICE_NAME[k]} {v:,.2f}" for k, v in x["cost"].items())
        e = x["eff"]
        w(f"| {x['f']:.0%} | {x['docs']:,} | {money} | {e['all']:.3f} / {e['S']:.3f} / {e['T']:.3f} |")
    w("\ne(f) = 1 / (ρ² + (1 − ρ²) / f)，ρ 是同一份岗位上新旧尺子读数的相关。e(f) 只比 f 大一点，"
      "说明旧尺子的读数帮不上多少忙：桥接的价值在于读数无偏，不在于省钱。")
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def main() -> int:
    runs, kept = [], {}
    for inst, data, pattern, target, prices in RUNS:
        if pattern.startswith("archive:"):
            rows, raw = read_archive(pattern.split(":", 1)[1]), None
        else:
            rows, raw = read_run(pattern), read_raw(pattern)
        kept[pattern] = (rows, raw)
        runs.append({"instrument": inst, "data": data, "file": pattern, "target": target, "prices": list(prices),
                     "stats": summarize(rows, raw, prices)})
        print(f"{inst} · {data}: {len(rows)} 份" + (f"，原始回复 {len(raw)} 份" if raw else ""))
    fp = first_pass(kept["archive:t33/pool_docs.jsonl"][0], kept["t33/glm_pool/glm53flash_pool.jsonl"][1])
    pool_ds = next(r for r in runs if r["file"] == "archive:t33/pool_docs.jsonl")["stats"]["cost_per_1000"]
    pool_glm = next(r for r in runs if r["file"].startswith("t33/glm_pool"))["stats"]["cost_per_1000"]
    o = {"run_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "runs": runs, "first_pass": fp, "human": human_minutes(),
         "agreement": agreement(), "bridge": bridge(pool_glm),
         "distill_labels_yuan": {k: round(v * N_TRAIN_4B / 1000) for k, v in pool_ds.items()},
         "prices": {k: {"yuan_per_m": p, "source": s} for k, (p, s) in PRICES.items()},
         "assumptions": {"power_kw": POWER_KW, "yuan_per_kwh": YUAN_PER_KWH, "n_train_4b": N_TRAIN_4B}}
    os.makedirs(OUT, exist_ok=True)
    json.dump(o, io.open(os.path.join(OUT, "t18_cost_table.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_md(o, os.path.join(OUT, "t18_cost_table.md"))
    print("已写出 artifacts/t18_cost_table.{md,json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
