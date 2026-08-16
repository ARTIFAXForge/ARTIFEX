# 简历-岗位匹配算法基准（Resume-Job Matching Benchmark）

本目录包含对 **12 种简历-岗位匹配算法** 的标准化基准测试。基准样本取自桌面《苏简浅简历.docx》（财务岗），
并辅以 AI 生成的泛化简历与多个岗位描述（含释义变体），用于对比不同匹配算法的排序能力、跨词汇表鲁棒性、
区分度与性能。

## 目录结构

```
benchmarks/resume_matching/
├── README.md                  # 本文件
├── requirements.txt           # 依赖清单
├── data/                      # 测试数据（简历、JD、黄金映射 index.json）
│   ├── baseline_resume.txt    # 苏简浅简历（从桌面 docx 提取）
│   ├── resumes/               # AI 生成泛化简历
│   ├── index.json             # 简历/JD/黄金映射/类别标签
├── src/
│   ├── extract_baseline.py    # 提取桌面 docx -> data/baseline_resume.txt
│   ├── data_gen.py            # 生成 JD 与泛化简历、技能词表、黄金映射
│   ├── algorithms.py          # 12 种匹配算法实现
│   ├── benchmark.py           # 评测运行器（输出 results.json）
│   └── report_gen.py          # 由 results.json 生成最终对比 .md 报告
├── results/
│   └── results.json                           # 原始分数矩阵与指标
└── 报告交付位置：仓库根目录 docs/research/
    ├── resume-matching-algorithm-benchmark.md  # 12 算法对比最终报告（report_gen.py 生成）
    └── a10-production-model-report.md          # A10 生产级分类模型报告（train_a10.py 评测）
```

## 12 种算法

| 编号 | 算法 | 来源 |
|---|---|---|
| A1 | Jaccard 词集重合度 | [Wikipedia Jaccard index](https://en.wikipedia.org/wiki/Jaccard_index) |
| A2 | TF-IDF 词袋 + 余弦 | [srbhr/Resume-Matcher](https://github.com/srbhr/Resume-Matcher) |
| A3 | BM25 检索打分 | [dorianbrown/rank_bm25](https://github.com/dorianbrown/rank_bm25) |
| A4 | 字符 n-gram TF-IDF + 余弦 | [NTMC-Community/MatchZoo](https://github.com/NTMC-Community/MatchZoo) |
| A5 | 技能加权匹配（ARTIFEX 复刻） | [ARTIFEX PR#93 matching/service.py](https://github.com/ARTIFAXForge/ARTIFEX/blob/feature/job-resume-matching/backend/src/artifex/matching/service.py) |
| A6 | 技能覆盖度 | [OmkarPathak/pyresparser](https://github.com/OmkarPathak/pyresparser) |
| A7 | 内容过滤 + 岗位-协同过滤 | [CatCora98/Automated-Resume-Screening-System](https://github.com/CatCora98/Automated-Resume-Screening-System) |
| A8 | LSA 潜在语义分析（SVD） | [milvus-io/bootcamp](https://github.com/milvus-io/bootcamp) |
| A9 | 序列相似度（编辑距离） | [Python difflib 文档](https://docs.python.org/3/library/difflib.html) |
| A10 | 监督分类岗位类别一致性 | [tasnem-tech/AI-Resume-Screening-System](https://github.com/tasnem-tech/AI-Resume-Screening-System) |
| A11 | 同义词/本体扩展覆盖 | [EU ESCO 技能分类](https://ec.europa.eu/esco/portal) |
| A12 | 集成融合（多模型加权投票） | [arXiv:1607.07657](https://arxiv.org/abs/1607.07657) |

所有链接均经联网校验（2026-08-09），校验记录见最终报告附录 A。

## 复现步骤

```bash
# 1. 创建虚拟环境并安装依赖（清华镜像加速）
uv venv .venv --python 3.12
uv pip install --python .venv/Scripts/python.exe -r requirements.txt \
    -i https://pypi.tuna.tsinghua.edu.cn/simple

# 2. 生成数据（需要桌面存在 苏简浅简历.docx 作为基准）
.venv/Scripts/python.exe src/extract_baseline.py
.venv/Scripts/python.exe src/data_gen.py

# 3. 运行基准测试
.venv/Scripts/python.exe src/benchmark.py

# 4. 生成最终对比报告（输出到 ../../docs/research/resume-matching-algorithm-benchmark.md）
.venv/Scripts/python.exe src/report_gen.py
```

## 评测指标

Top1 命中率、MRR、nDCG@3、黄金简历平均排名、归一化区分度 margin*、常规集/释义变体 Top1、运行耗时。
指标定义详见最终报告第二节。
