"""提取 苏简浅简历.docx 的文本内容到 data/baseline_resume.txt"""
import os
from pathlib import Path

from docx import Document

BASE = Path(__file__).resolve().parents[1]
OUT = BASE / "data" / "baseline_resume.txt"
# 源 docx 为仓库外的本地文件，可用环境变量 ARTIFEX_BASELINE_DOCX 指定路径
SRC = Path(os.environ.get("ARTIFEX_BASELINE_DOCX", r"C:\Users\asd\Desktop\苏简浅简历.docx"))

doc = Document(SRC)
lines = []
for para in doc.paragraphs:
    t = para.text.strip()
    if t:
        lines.append(t)
for table in doc.tables:
    for row in table.rows:
        cells = [c.text.strip() for c in row.cells]
        joined = " | ".join(c for c in cells if c)
        if joined:
            lines.append(joined)

text = "\n".join(lines)
OUT.write_text(text, encoding="utf-8")
print(f"字符数: {len(text)}")
print("----- 前 2000 字符 -----")
print(text[:2000])
