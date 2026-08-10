"""提取 苏简浅简历.docx 的文本内容到 data/baseline_resume.txt"""
from pathlib import Path

from docx import Document

SRC = Path(r"C:\Users\asd\Desktop\苏简浅简历.docx")
OUT = Path(r"C:\Users\asd\Desktop\ARTIFEX\benchmarks\resume_matching\data\baseline_resume.txt")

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
