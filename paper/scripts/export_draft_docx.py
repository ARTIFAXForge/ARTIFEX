# -*- coding: utf-8 -*-
"""把论文草稿（Markdown）导出成干净的 Word（可选再出 PDF）：去掉给审稿人的中文批注，嵌入正文引用的图，表格转成 Word 表格

去掉的：含中文的引用块（> 开头：草稿里给你看的中文说明、参考文献的核实记录）、分隔线、图说末尾的文件位置
（[`figures/...`]）；第一行的内部标题换成
「> Working title:」那一行的工作标题，「> Alternative:」那一行放在标题下面。
保留的：正文里作为例子的中文技能名（中文字体回退到宋体）。
图：正文里「**Figure N.** 图说」那一段之前插入图片：图说末尾写了文件位置（[`figures/xxx.pdf`]）就用同名的 png，
没写才用 figures/figN_*.png（只插正文引用的图）。
编号列表照原文的数字写（不用 Word 的自动编号，免得两个列表接着编号）；参考文献用悬挂缩进、不加项目符号。
另写一份去掉批注的 Markdown（与 .docx 同名的 .md），给别的 AI 审稿用。
写完核对：Word 里的文字与原文去掉标记后的文字逐段相同；Word 里剩下的字面星号逐个列出（应当只有 n* 这类记号）。

用法（在 paper/ 下，用装了 python-docx 的 Python，例如 D:\\interview-assistant\\.venv）：
  python scripts/export_draft_docx.py drafts/draft_v1_reframed.md drafts/draft_v1_clean.docx --date "3 November 2026" [--pdf]
  --pdf：用本机的 Word（pywin32，单独开一个不可见的实例）另存一份同名 PDF
"""
from __future__ import annotations

import argparse
import glob
import io
import os
import re
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

sys.stdout.reconfigure(encoding="utf-8")
CJK = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
# 行内标记：`代码`、**粗体**、*斜体*。斜体的星号前后不能紧挨字母数字，所以 n* 这类记号不会被当成斜体
TOKEN = re.compile(r"(`[^`]+`)|(\*\*(?=\S).+?(?<=\S)\*\*)|((?<![\w*])\*(?=[^\s*]).+?(?<=[^\s*])\*(?![\w*]))")
FIG_NOTE = re.compile(r"\s*\[`(figures/[^`]+)`\]")        # 图说末尾给自己看的文件位置：用它找图，导出时去掉
BODY, EAST, MATH, MONO = "Times New Roman", "SimSun", "Cambria Math", "Consolas"
TEXT_WIDTH_CM = 16.0


def plain(text: str) -> str:
    """去掉行内标记后的文字，与写进 Word 的一致。"""
    out, pos = [], 0
    for m in TOKEN.finditer(text):
        out.append(text[pos:m.start()])
        code, bold, it = m.groups()
        out.append(code[1:-1] if code else plain(bold[2:-2]) if bold else plain(it[1:-1]))
        pos = m.end()
    return "".join(out) + text[pos:]


def set_fonts(rpr, name: str) -> None:
    """拉丁字母用 name，中文用宋体；去掉主题字体，否则 Word 仍用模板里的 Calibri。"""
    fonts = rpr.get_or_add_rFonts()
    for k in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        fonts.attrib.pop(qn(f"w:{k}"), None)
    for k in ("ascii", "hAnsi", "cs"):
        fonts.set(qn(f"w:{k}"), name)
    fonts.set(qn("w:eastAsia"), EAST)


def add_runs(par, text: str, bold=False, italic=False, size=None, font=None) -> None:
    pos = 0

    def put(t, b, i, f=None):
        if t:
            r = par.add_run(t)
            r.bold, r.italic = b or None, i or None
            if size:
                r.font.size = size
            if f or font:
                set_fonts(r._element.get_or_add_rPr(), f or font)
    for m in TOKEN.finditer(text):
        put(text[pos:m.start()], bold, italic)
        code, b, it = m.groups()
        if code:
            put(code[1:-1], bold, italic, MONO)
        elif b:
            add_runs(par, b[2:-2], True, italic, size, font)
        else:
            add_runs(par, it[1:-1], bold, True, size, font)
        pos = m.end()
    put(text[pos:], bold, italic)


def shade(cell, fill: str) -> None:
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    cell._tc.get_or_add_tcPr().append(shd)


def cells(line: str) -> list:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def add_table(doc, lines: list) -> None:
    head, spec, body = cells(lines[0]), cells(lines[1]), [cells(l) for l in lines[2:]]
    right = [s.endswith(":") for s in spec]
    rows = [head] + body
    lens = [max(max(min(len(plain(r[j])), 40) for r in rows),                    # 列宽按内容长短分，
                max(len(w) for r in rows for w in plain(r[j]).split() or [""]) * 1.3) + 3   # 但至少放得下最长的一个词
            for j in range(len(head))]
    widths = [Cm(TEXT_WIDTH_CM * x / sum(lens)) for x in lens]
    t = doc.add_table(rows=len(rows), cols=len(head))
    t.style, t.alignment, t.autofit = doc.styles["Table Grid"], WD_TABLE_ALIGNMENT.CENTER, False
    for i, r in enumerate(rows):
        for j, text in enumerate(r):
            c = t.cell(i, j)
            c.width = widths[j]
            p = c.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.0
            if right[j] and i:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            add_runs(p, text, bold=(i == 0), size=Pt(9))
            if i == 0:
                shade(c, "EDEDED")


def page_number(section) -> None:
    p = section.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    r, t = OxmlElement("w:r"), OxmlElement("w:t")
    t.text = "1"
    r.append(t)
    fld.append(r)
    p._p.append(fld)


def setup(doc) -> None:
    s = doc.sections[0]
    s.page_width, s.page_height = Cm(21.0), Cm(29.7)
    s.left_margin = s.right_margin = Cm(2.5)
    s.top_margin = s.bottom_margin = Cm(2.5)
    page_number(s)
    normal = doc.styles["Normal"]
    normal.font.size = Pt(11)
    set_fonts(normal.element.get_or_add_rPr(), BODY)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.15
    for name, size in (("Heading 1", 13), ("Heading 2", 11.5)):
        st = doc.styles[name]
        st.font.size, st.font.bold, st.font.color.rgb = Pt(size), True, RGBColor(0, 0, 0)
        set_fonts(st.element.get_or_add_rPr(), BODY)
        st.paragraph_format.space_before, st.paragraph_format.space_after = Pt(14), Pt(6)
    for name in ("List Bullet", "List Bullet 2"):
        doc.styles[name].paragraph_format.space_after = Pt(3)


def figure_file(fig_dir: str, n: str):
    hits = sorted(glob.glob(os.path.join(fig_dir, f"fig{n}_*.png")))
    return hits[0] if hits else None


def blocks(lines: list):
    """Markdown 行 → (类型, 内容)。类型：title、alt、h1、h2、para、bullet、bullet2、num、table、formula、ref。"""
    i, in_refs, out = 0, False, []
    while i < len(lines):
        line = lines[i].rstrip("\n")
        s = line.strip()
        if not s or s == "---":
            i += 1
            continue
        if s.startswith(">"):                    # 引用块：含中文的是批注，整块去掉
            j = i
            while j < len(lines) and lines[j].strip().startswith(">"):
                j += 1
            block = [l.strip()[1:].strip() for l in lines[i:j]]
            if not any(CJK.search(b) for b in block):
                for b in block:
                    if b.startswith("Working title:"):
                        out.append(("title", b.split(":", 1)[1].strip().strip("*")))
                    elif b.startswith("Alternative:"):
                        out.append(("alt", b.split(":", 1)[1].strip().strip("*")))
                    elif b:
                        out.append(("para", b))
            i = j
            continue
        if s.startswith("# "):                   # 内部标题：换成工作标题
            i += 1
            continue
        if s.startswith("## "):
            in_refs = s[3:].strip().lower() == "references"
            out.append(("h1", s[3:].strip()))
        elif s.startswith("### "):
            out.append(("h2", s[4:].strip()))
        elif s.startswith("|"):
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                j += 1
            out.append(("table", [l.strip() for l in lines[i:j]]))
            i = j
            continue
        elif line.startswith("  - ") or line.startswith("    - "):
            out.append(("bullet2", line.strip()[2:]))
        elif s.startswith("- "):
            out.append(("ref" if in_refs else "bullet", s[2:]))
        elif re.match(r"\d+\. ", s):
            n, rest = s.split(" ", 1)
            out.append(("num", (n, rest)))
        elif line.startswith("  "):
            out.append(("formula", s))
        else:
            out.append(("para", s))
        i += 1
    return out


def build(src: str, dst: str, date: str) -> dict:
    lines = io.open(src, encoding="utf-8").read().split("\n")
    bl = blocks(lines)
    fig_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(src))), "figures")
    doc = Document()
    setup(doc)
    expect, figs, md = [], [], []
    for kind, x in bl:
        if kind == "title":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_runs(p, x, bold=True, size=Pt(16))
            p2 = doc.add_paragraph()
            p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_runs(p2, f"Draft of {date}. Internal review copy; not for circulation.", italic=True, size=Pt(10))
            expect += [plain(x), f"Draft of {date}. Internal review copy; not for circulation."]
            md += [f"# {x}", "", f"*Draft of {date}. Internal review copy; not for circulation.*", ""]
        elif kind == "alt":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_runs(p, f"Alternative title: {x}", italic=True, size=Pt(10))
            expect.append(f"Alternative title: {plain(x)}")
            md += [f"*Alternative title: {x}*", ""]
        elif kind in ("h1", "h2"):
            doc.add_heading(x, level=1 if kind == "h1" else 2)
            expect.append(x)
            md += [("## " if kind == "h1" else "### ") + x, ""]
        elif kind == "table":
            add_table(doc, x)
            md += x + [""]
        elif kind in ("bullet", "bullet2"):
            p = doc.add_paragraph(style="List Bullet" if kind == "bullet" else "List Bullet 2")
            add_runs(p, x)
            expect.append(plain(x))
            md += [("- " if kind == "bullet" else "  - ") + x]
        elif kind == "num":
            n, rest = x
            p = doc.add_paragraph()
            p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Cm(0.75), Cm(-0.75)
            p.add_run(n + "\t")
            add_runs(p, rest)
            expect.append(n + "\t" + plain(rest))
            md += [f"{n} {rest}"]
        elif kind == "ref":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Cm(0.75), Cm(-0.75)
            p.paragraph_format.space_after = Pt(3)
            add_runs(p, x, size=Pt(10))
            expect.append(plain(x))
            md += [f"- {x}"]
        elif kind == "formula":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_runs(p, x, font=MATH)
            expect.append(plain(x))
            md += ["", f"  {x}", ""]
        else:
            note = FIG_NOTE.search(x)
            x = FIG_NOTE.sub("", x)
            m = re.match(r"\*\*Figure ([A-Z]?\d+)\.\*\*", x)          # 正文的数字图号，也认附录的 F1、F2
            if m:
                # 图说末尾写了文件位置就按它找（图号可以重排）；没写才按图号找 figN_*.png
                f = os.path.join(os.path.dirname(fig_dir), os.path.splitext(note.group(1))[0] + ".png") if note else \
                    figure_file(fig_dir, m.group(1))
                if not f or not os.path.exists(f):
                    raise SystemExit(f"图 {m.group(1)} 找不到图片文件：{f}")
                doc.add_picture(f, width=Cm(TEXT_WIDTH_CM))
                doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
                figs.append(os.path.basename(f))
            p = doc.add_paragraph()
            caption = bool(m) or x.startswith("*Table ")
            add_runs(p, x, size=Pt(10) if caption else None)
            expect.append(plain(x))
            md += [x, ""]
        if kind in ("bullet", "bullet2", "num", "ref") and md and md[-1] != "":
            pass
    doc.save(dst)
    clean_md = re.sub(r"\n{3,}", "\n\n", "\n".join(md)).strip() + "\n"
    io.open(os.path.splitext(dst)[0] + ".md", "w", encoding="utf-8").write(clean_md)
    return {"expect": expect, "figures": figs, "blocks": len(bl)}


def check(dst: str, expect: list) -> None:
    """逐段核对 Word 里的文字；列出剩下的字面星号和中文。"""
    doc = Document(dst)
    got = [p.text for p in doc.paragraphs if p.text.strip()]
    missing = [e for e in expect if e not in got]
    extra = [g for g in got if g not in expect]
    if missing or extra:
        raise SystemExit(f"Word 里的文字与原文对不上：缺 {missing[:3]}，多 {extra[:3]}")
    text = "\n".join(got + [c.text for t in doc.tables for row in t.rows for c in row.cells])
    stars = [text[max(0, k - 25):k + 15].replace("\n", " ") for k in [m.start() for m in re.finditer(r"\*", text)]]
    cjk = sorted({m.group(0) for m in re.finditer(r"[\u4e00-\u9fff]+", text)})
    print(f"核对通过：{len(got)} 段文字与原文一致，表格 {len(doc.tables)} 张，图 {len(doc.inline_shapes)} 张")
    print(f"剩下的字面星号 {len(stars)} 个：" + "；".join(stars))
    print(f"剩下的中文 {len(cjk)} 处：{cjk}")


def to_pdf(dst: str) -> str:
    import win32com.client
    pdf = os.path.splitext(os.path.abspath(dst))[0] + ".pdf"
    word = win32com.client.DispatchEx("Word.Application")      # 单独的实例，不碰你开着的 Word
    word.Visible, word.DisplayAlerts = False, 0
    try:
        d = word.Documents.Open(os.path.abspath(dst), ReadOnly=True)
        try:
            d.ExportAsFixedFormat(pdf, 17)                     # 17 = wdExportFormatPDF
        finally:
            d.Close(False)
    finally:
        word.Quit()
    return pdf


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--date", required=True, help="写在标题下面的草稿日期，例如 \"3 November 2026\"")
    ap.add_argument("--pdf", action="store_true")
    a = ap.parse_args()
    o = build(a.src, a.dst, a.date)
    check(a.dst, o["expect"])
    print(f"已写出 {a.dst} 和 {os.path.splitext(a.dst)[0]}.md；插入的图：{o['figures']}")
    if a.pdf:
        print(f"已写出 {to_pdf(a.dst)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
