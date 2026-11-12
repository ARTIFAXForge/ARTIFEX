# -*- coding: utf-8 -*-
"""E37 · 把初稿导出成 Word：公式转成 Word 公式、表格转成 Word 表格，在第一次提到「图 N」的段落后面插图，文末附参考文献。

去掉的：引用块（> 开头，给自己看的说明）、稿末的附录清单、英文稿里「References (to be completed)」那一节。
加上的：标题下面一行「内部讨论稿」和日期；文末的参考文献（取自 draft/references.md，去掉链接）。
导出后另写一份 Word 里的纯文字（段落加表格，data/ 下，不入库），供 e33 核对数字。
用法（要 pypandoc（带 pandoc）和 python-docx；本机用 D:/python 3.13.1/python.exe）：
  python e37_export_docx.py ../draft/draft_v0.md --lang zh
  python e37_export_docx.py ../draft/draft_v0_en.md --lang en
"""
from __future__ import annotations

import argparse
import io
import os
import re
import sys

import pypandoc
from docx import Document
from docx.oxml.ns import qn

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIGS = {1: "fig1_pool_rulers", 2: "fig2_t5_rulers", 3: "fig3_correction", 4: "fig4_boundaries_by_years", 5: "fig5_threshold_sim"}
CAPTIONS = {
    "zh": {1: "图 1　验证池上三把尺子的等级占比（a）、分档溢价（b）和按排序换算的梯度（c）。点是估计值，横线是 95% 置信区间。",
           2: "图 2　盲标样本上十把尺子的估计相对人工盲标的比值（人工 = 1）。",
           3: "图 3　抽样框内校正前后的等级溢价。空心是不校正，实心是用盲标校正（DSL 式）；灰色带是只用盲标的估计 ± 1.96 个标准误。",
           4: "图 4　原文写明同样经验年限的广告，三把尺子各判成什么等级（只看读数，不涉及工资）。",
           5: "图 5　模拟（合成数据）：只挪一条分界线时，分档溢价和按排序换算的梯度怎么变。竖线是基准和换厂商两把尺子的实际占比。"},
    "en": {1: "Figure 1. Level shares (a), premia by level (b) and rank-based gradients (c) of the three rulers in the validation pool. Points are estimates; bars are 95% confidence intervals.",
           2: "Figure 2. Estimates of the ten rulers on the blind-coded sample relative to the estimates from blind human codes (human = 1).",
           3: "Figure 3. Seniority premia in the sampling frame before and after correction. Hollow: uncorrected; filled: corrected with blind codes (DSL-style); grey band: blind codes only ± 1.96 standard errors.",
           4: "Figure 4. How the three rulers classify postings that state the same years of experience (readings only; no wages).",
           5: "Figure 5. Simulation (synthetic data): premia by level and the rank-based gradient when one boundary moves. Vertical lines mark the actual shares of the baseline ruler and the vendor switch."},
}
SUBTITLE = {"zh": "内部讨论稿，2026 年 11 月 13 日", "en": "Internal draft, 13 November 2026"}
STOP = {"zh": ("## 附录",), "en": ("## Appendices", "## References")}
REF_HEAD = {"zh": "## 参考文献", "en": "## References"}
LINK = re.compile(r"\s*\[[^\]]+\]\([^)]+\)")


def references() -> list:
    """draft/references.md 里的英文和中文文献条目，去掉核对用的链接。"""
    out, keep = [], False
    for line in io.open(os.path.join(HERE, "draft", "references.md"), encoding="utf-8"):
        s = line.rstrip("\n")
        if s.startswith("## "):
            keep = s[3:].strip() in ("英文文献", "中文文献")
            continue
        if keep and s.startswith("- "):
            out.append(LINK.sub("", s[2:]).strip())
    return out


def prepare(src: str, lang: str) -> str:
    lines, out, seen = io.open(src, encoding="utf-8").read().split("\n"), [], set()
    title = next(l[2:].strip() for l in lines if l.startswith("# "))
    for line in lines:
        if line.startswith("# "):
            continue
        if any(line.startswith(h) for h in STOP[lang]):
            break
        if line.lstrip().startswith(">"):
            continue
        out.append(line)
        if not line.strip() or line.lstrip().startswith(("|", "#", "-", "$$")):
            continue
        for n, stem in FIGS.items():
            key = f"图 {n}" if lang == "zh" else f"Figure {n}"
            if n not in seen and re.search(re.escape(key) + r"(?!\d)", line):
                seen.add(n)
                out += ["", f"![{CAPTIONS[lang][n]}](figures/{stem}_{lang}.png){{width=16cm}}", ""]
    missing = [n for n in FIGS if n not in seen]
    if missing:
        raise SystemExit(f"稿子里没有提到这些图：{missing}")
    out += ["", REF_HEAD[lang], ""] + [f"- {r}" for r in references()]
    head = ["---", f"title: \"{title}\"", f"subtitle: \"{SUBTITLE[lang]}\"", "---", ""]
    return "\n".join(head + out) + "\n"


def fonts(path: str) -> None:
    """拉丁字母用 Times New Roman，中文用宋体（去掉主题字体，否则 Word 仍用模板里的字体）。"""
    doc = Document(path)
    for st in doc.styles:
        el = getattr(st, "element", None)
        if el is None or st.type != 1:             # 只改段落样式
            continue
        rpr = el.get_or_add_rPr()
        f = rpr.get_or_add_rFonts()
        for k in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            f.attrib.pop(qn(f"w:{k}"), None)
        for k in ("ascii", "hAnsi", "cs"):
            f.set(qn(f"w:{k}"), "Times New Roman")
        f.set(qn("w:eastAsia"), "SimSun")
    doc.save(path)


def widths(path: str, total_cm: float = 16.0) -> None:
    """按每列最长的文字分配列宽（中文按两个字符宽算，每列至少 8、至多 40 个字符），合计为版心宽度。"""
    from docx.shared import Cm
    doc = Document(path)
    for t in doc.tables:
        ncol = len(t.columns)
        lens = []
        for j in range(ncol):
            m = max((sum(2 if "一" <= ch <= "鿿" else 1 for ch in c.text) for c in t.columns[j].cells), default=4)
            lens.append(max(8, min(m, 40)))
        ws = [Cm(total_cm * x / sum(lens)) for x in lens]
        t.autofit = False
        for row in t.rows:
            for j, cell in enumerate(row.cells):
                cell.width = ws[j]
    doc.save(path)


def text_of(path: str) -> str:
    doc = Document(path)
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n".join(parts)


APPX = {"zh": ["appendix_A_registration.md", "appendix_BCD_tables.md", "appendix_C2_skill_rules.md", "appendix_E_methods.md",
               "appendix_F_descriptives.md"],
        "en": ["appendix_A_registration_en.md", "appendix_BCD_tables_en.md", "appendix_C2_skill_rules_en.md", "appendix_E_methods_en.md",
               "appendix_F_descriptives_en.md"]}
APPX_TITLE = {"zh": "同一批招聘、不同的尺子：附录", "en": "Same Postings, Different Rulers: Appendices"}


def appendices(lang: str) -> int:
    """把附录 A、B–D、C2、E、F 按顺序合成一份 Word（draft/appendices_{lang}.docx）。附录里的标题不降级，引用块（出处说明）保留。"""
    parts = [io.open(os.path.join(HERE, "draft", f), encoding="utf-8").read().strip() for f in APPX[lang]]
    head = ["---", f"title: \"{APPX_TITLE[lang]}\"", f"subtitle: \"{SUBTITLE[lang]}\"", "---", "", ""]
    dst = os.path.join(HERE, "draft", f"appendices_{lang}.docx")
    pypandoc.convert_text("\n".join(head) + "\n\n".join(parts) + "\n", "docx", format="markdown", outputfile=dst,
                          extra_args=[f"--resource-path={HERE}"])
    fonts(dst)
    widths(dst)
    doc = Document(dst)
    n_math = len(doc.element.body.findall(".//" + qn("m:oMath")))
    print(f"写出 {os.path.relpath(dst, HERE)}：段落 {len(doc.paragraphs)}，表格 {len(doc.tables)}，公式 {n_math}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?")
    ap.add_argument("--lang", required=True, choices=("zh", "en"))
    ap.add_argument("--appendices", action="store_true", help="导出附录 A–F 的合订本，不导出正文")
    a = ap.parse_args()
    if a.appendices:
        return appendices(a.lang)
    if not a.src:
        ap.error("要导出正文时给出稿子的路径")
    md = prepare(a.src, a.lang)
    dst = os.path.splitext(os.path.abspath(a.src))[0] + ".docx"
    pypandoc.convert_text(md, "docx", format="markdown", outputfile=dst,
                          extra_args=[f"--resource-path={HERE}", "--shift-heading-level-by=-1"])
    fonts(dst)
    widths(dst)
    doc = Document(dst)
    body = doc.element.body
    n_math = len(body.findall(".//" + qn("m:oMath")))
    print(f"写出 {os.path.relpath(dst, HERE)}：段落 {len(doc.paragraphs)}，表格 {len(doc.tables)}，图 {len(doc.inline_shapes)}，公式 {n_math}")
    os.makedirs(os.path.join(HERE, "data"), exist_ok=True)
    txt = os.path.join(HERE, "data", f"_docx_text_{a.lang}.md")
    io.open(txt, "w", encoding="utf-8").write(text_of(dst))
    print("Word 里的文字写到", os.path.relpath(txt, HERE), "（不入库），可以用 e33 核对数字")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
