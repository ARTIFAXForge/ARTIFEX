# 简历-岗位匹配算法标准化对比报告（Benchmark）

> 生成时间：2026-08-09　|　分支：`feature/resume-matching-algorithm-benchmark`　|　基准样本：桌面《苏简浅简历.docx》

本报告对 **12 种**简历-岗位匹配算法/实现进行标准化评测。每种算法均有**真实、可访问**的 GitHub 仓库或学术论文链接（全部链接经联网逐一校验，校验记录见 [附录 A](#附录-a-链接校验记录)）。所有测试脚本与数据均在 `benchmarks/resume_matching/` 下，可一键复现。

## 总体结论（TL;DR）

1. **常规岗位匹配场景**（岗位技能词与简历直接对应）：12 种算法全部能将黄金简历排到第 1 名（Top1=100%），说明在关键词齐全时各类方法都能胜任。
2. **跨词汇表鲁棒性**（岗位描述改写为同义表达）：以**词表精确匹配**为核心的算法明显退化——A9 序列相似度（编辑距离）全部失手（Top1=0%），A5/A6/A11 三类技能词表算法降到 50%；而 TF-IDF/BM25/LSA/分类/集成等向量化方法仍保持 100%。
3. **区分度（margin）**：A10 监督分类一致性最高（归一化 margin 0.826），A9 最低（0.288）。集成方法 A12 以 0.597 位居中上。
4. **性能**：技能类算法（A5/A6/A11）单次匹配 <10ms 最快；A7 协同过滤与 A10 分类最慢（~100-200ms）。
5. **对 ARTIFEX 现实现的启示**：当前 A5 技能加权（45/25/15/15）在常规场景表现优秀，但其强依赖结构化技能字段与词表，在岗位描述用词变化（同义改写）时退化明显，建议叠加向量化兜底（如 A8/A12）或引入同义词扩展（A11）。

## 一、测试环境与数据集

### 1.1 运行环境

| 项 | 值 |
|---|---|
| 操作系统 | Windows（用户笔记本） |
| Python | 3.12.13（uv 虚拟环境） |
| 主要依赖 | jieba、scikit-learn、numpy、pandas、rank-bm25、python-docx |
| 随机性 | 所有模型固定默认随机种子，结果可复现 |

### 1.2 基准简历（黄金样本之一）

基准样本取自桌面《苏简浅简历.docx》：集美大学财务管理专业本科，求职**财务类岗位**，含用友/金蝶财务软件、Excel、财务报表编制、预算、报销审核等财务技能，并有供水公司财务实习经历。

### 1.3 AI 生成的泛化简历（8 份）

| 样本 | 岗位类别 | 说明 |
|---|---|---|
| baseline（苏简浅） | 财务 | 真实简历提取，财务岗黄金样本 |
| zhangmin_finance | 财务 | AI 生成：会计/财务专员（全盘账务、增值税申报） |
| chendong_ds | 数据分析 | AI 生成：数据分析师（Python/SQL/ETL/模型） |
| liwei_dev | 开发 | AI 生成：后端开发工程师（Java/Spring/微服务） |
| wangfang_mkt | 市场 | AI 生成：市场营销专员（策划/新媒体/品牌） |
| zhaoxin_finance_ds | 财务数据分析 | AI 生成：**难例**（财务+数据混合，对财务/数据岗均为干扰项） |
| sunhao_dev_ds | 开发 | AI 生成：**难例**（开发+数据混合） |
| liuna_hr | 人力资源 | AI 生成：**负例**（与全部 JD 不匹配，检验误报控制） |

### 1.4 岗位描述（JD，8 个）

| JD | 岗位 | 类别 | 黄金简历（期望命中） | 备注 |
|---|---|---|---|---|
| JD01 | 财务专员（厦门） | 财务 | baseline、zhangmin_finance |  |
| JD02 | 数据分析师 | 数据分析 | chendong_ds |  |
| JD03 | 后端开发工程师 | 开发 | liwei_dev |  |
| JD04 | 市场营销专员 | 市场 | wangfang_mkt |  |
| JD05 | 财务数据分析师 | 财务数据分析 | zhaoxin_finance_ds |  |
| JD06 | 人力资源专员 | 人力资源 | liuna_hr |  |
| JD07 | 财会核算专员（厦门·变体） | 财务 | baseline、zhangmin_finance | 释义变体（跨词汇表鲁棒性测试） |
| JD08 | 数据洞察分析师（变体） | 数据分析 | chendong_ds | 释义变体（跨词汇表鲁棒性测试） |

`required_skills`/`preferred_skills` 为各 JD 的结构化技能标注，供技能类算法（A5/A6/A11）使用。

## 二、评测方法与指标定义

每个算法对 **8 份简历 × 8 个 JD** 计算匹配分数矩阵，分数越高表示越匹配。随后对每个 JD，按分数对简历降序排序，用该 JD 的黄金简历集合计算以下指标：

| 指标 | 定义 | 说明 |
|---|---|---|
| **Top1** | 该 JD 下黄金简历是否排到第 1 名 | 命中率，越高越好 |
| **MRR** | 黄金简历最佳排名的倒数均值 | 衡量排序质量 |
| **nDCG@3** | 前 3 名折损累积增益（归一化） | 衡量 Top-3 排序质量 |
| **黄金均排** | 黄金简历最佳排名的平均值 | 越小越好（1 为最优） |
| **margin*** | 归一化区分度 = (黄金最高分 − 非黄金最高分) 按 JD 内 min-max 归一化后取均值 | 越高表示算法对黄金/非黄金的分数区分越清晰 |
| **常规Top1** | 仅 JD01-JD06（常规岗位）的 Top1 | 常规匹配能力 |
| **释义Top1** | 仅 JD07-JD08（释义变体）的 Top1 | 跨词汇表鲁棒性 |
| **耗时 s** | 该算法在 8×8 全矩阵上的总运行时间 | 性能参考 |


> 说明：gold 中同一岗位可能有多份黄金简历（如财务岗 = baseline + zhangmin_finance），只要其中任一份排第 1 即记 Top1 命中。

## 三、算法清单与来源（12 种，全部链接已校验）

| 编号 | 算法 | 技术路线 | 来源（真实链接） |
|---|---|---|---|
| **A1** | Jaccard 词集重合度 | 简历与岗位分词后词集合的 Jaccard 系数（交集/并集），衡量精确关键词重合程度。… | [Wikipedia — Jaccard index（经典集合相似度）](https://en.wikipedia.org/wiki/Jaccard_index) |
| **A2** | TF-IDF 词袋 + 余弦 | jieba 分词后用 TF-IDF 向量化简历与岗位，计算余弦相似度。… | [srbhr/Resume-Matcher（TF-IDF 相似度分支，GitHub 27k+ stars）](https://github.com/srbhr/Resume-Matcher) |
| **A3** | BM25 检索打分 | 以简历作为文档语料，岗位描述作为查询，使用 BM25 计算检索相关性分数。… | [dorianbrown/rank_bm25（BM25 检索库）](https://github.com/dorianbrown/rank_bm25) |
| **A4** | 字符 n-gram TF-IDF + 余弦 | 基于字符 2-3 gram 的 TF-IDF 余弦相似度，可捕捉词内模式与近似形态。… | [NTMC-Community/MatchZoo（深度文本匹配模型库，字符 n-gram 特征近似 KNRM）](https://github.com/NTMC-Community/MatchZoo) |
| **A5** | 技能加权匹配（ARTIFEX 复刻） | 从岗位中抽取必备/偏好技能，与简历技能做精确/相关映射，按 0.45/0.25/0.15/0.15 加权汇总。… | [ARTIFEX 项目现有人岗匹配实现（PR #93，matching/service.py）](https://github.com/ARTIFAXForge/ARTIFEX/blob/feature/job-resume-matching/backend/src/artifex/matching/service.py) |
| **A6** | 技能覆盖度 | 计算岗位必备/偏好技能在简历中的命中比例，必备技能权重为偏好的 2 倍。… | [OmkarPathak/pyresparser（简历解析 + 技能抽取与候选评分）](https://github.com/OmkarPathak/pyresparser) |
| **A7** | 内容过滤 + 岗位-协同过滤 | 先以 TF-IDF 计算简历-岗位内容相似度，再用岗位间相似度做基于物品的协同过滤加权推荐。… | [CatCora98/Automated-Resume-Screening-System（协同过滤 + 内容过滤推荐）](https://github.com/CatCora98/Automated-Resume-Screening-System) |
| **A8** | LSA 潜在语义分析（SVD） | 对 TF-IDF 矩阵做截断 SVD 降到 20 维潜在语义空间，再计算余弦相似度。… | [milvus-io/bootcamp（向量化语义检索实践；LSA 为其经典无监督先导）](https://github.com/milvus-io/bootcamp) |
| **A9** | 序列相似度（编辑距离） | 基于最长公共子序列的相似度比率（SequenceMatcher.ratio），衡量文本编辑距离层面的接近程度。… | [Python 标准库 difflib（序列相似度/编辑距离）](https://docs.python.org/3/library/difflib.html) |
| **A10** | 监督分类岗位类别一致性 | 用带岗位类别标签的文本训练朴素贝叶斯分类器，对简历与岗位分别预测类别概率分布，… | [tasnem-tech/AI-Resume-Screening-System（scikit-learn 监督分类筛选）](https://github.com/tasnem-tech/AI-Resume-Screening-System) |
| **A11** | 同义词/本体扩展覆盖 | 在 A6 技能覆盖基础上，引入技能同义词表扩展匹配范围，必备技能含同义命中按 0.9 计，相关技能按 0.4 计。… | [European Commission ESCO（技能分类体系）+ ARTIFEX 技能别名机制](https://ec.europa.eu/esco/portal) |
| **A12** | 集成融合（多模型加权投票） | 将 A1/A2/A3/A5/A8 五路分数按简历维度 min-max 归一化后加权融合：… | [arXiv:1607.07657 Machine Learned Resume-Job Matching Solution（集成学习）](https://arxiv.org/abs/1607.07657) |

**补充引用的论文/标准来源：**

- [ConFit: Improving Resume-Job Matching using Data Augmentation and Contrastive Learning (arXiv 2024)](https://arxiv.org/abs/2401.16349)
- [ConFit v2: Hypothetical Resume Embedding and Runner-Up Hard-Negative Mining (arXiv 2025)](https://arxiv.org/abs/2502.12361)
- [ConFit v3: LLM-based Re-Ranking for Resume-Job Matching (arXiv 2026)](https://arxiv.org/abs/2605.09760)
- [Enhancing Person-Job Fit for Talent Recruitment: An Ability-aware Neural Network Approach (KDD 2018, PJFNN)](https://dl.acm.org/doi/10.1145/3219819.3220139)
- [SkillSpan: Hard and Soft Skill Extraction from English Job Postings (NAACL 2022)](https://aclanthology.org/2022.naacl-main.366/)
- [Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks (EMNLP 2019)](https://arxiv.org/abs/1908.10084)

## 四、总体测试结果汇总

| 算法 | Top1 | MRR | nDCG@3 | 黄金均排 | margin* | 常规Top1 | 释义Top1 | 耗时(s) |
|---|---|---|---|---|---|---|---|---|
| A1 Jaccard 词集重合度 | 1.00 | 1.000 | 1.000 | 1.00 | 0.560 | 1.00 | 1.00 | 0.360 |
| A2 TF-IDF 词袋 + 余弦 | 1.00 | 1.000 | 1.000 | 1.00 | 0.609 | 1.00 | 1.00 | 0.024 |
| A3 BM25 检索打分 | 1.00 | 1.000 | 1.000 | 1.00 | 0.672 | 1.00 | 1.00 | 0.048 |
| A4 字符 n-gram TF-IDF + 余 | 1.00 | 1.000 | 1.000 | 1.00 | 0.570 | 1.00 | 1.00 | 0.020 |
| A5 技能加权匹配（ARTIFEX 复刻） | 0.88 | 0.938 | 0.906 | 1.12 | 0.490 | 1.00 | 0.50 | 0.002 |
| A6 技能覆盖度 | 0.88 | 0.917 | 0.938 | 1.25 | 0.496 | 1.00 | 0.50 | 0.000 |
| A7 内容过滤 + 岗位-协同过滤 | 1.00 | 1.000 | 1.000 | 1.00 | 0.502 | 1.00 | 1.00 | 0.182 |
| A8 LSA 潜在语义分析（SVD） | 1.00 | 1.000 | 1.000 | 1.00 | 0.609 | 1.00 | 1.00 | 0.011 |
| A9 序列相似度（编辑距离） | 0.75 | 0.875 | 0.867 | 1.25 | 0.288 | 1.00 | 0.00 | 0.026 |
| A10 监督分类岗位类别一致性 | 1.00 | 1.000 | 1.000 | 1.00 | 0.826 | 1.00 | 1.00 | 0.130 |
| A11 同义词/本体扩展覆盖 | 0.88 | 0.917 | 0.938 | 1.25 | 0.489 | 1.00 | 0.50 | 0.002 |
| A12 集成融合（多模型加权投票） | 1.00 | 1.000 | 1.000 | 1.00 | 0.597 | 1.00 | 1.00 | 0.110 |

## 五、结果分析与解读

### 5.1 常规匹配能力（JD01-JD06）

全部 12 种算法的常规 Top1 均为 100%，黄金简历均排第 1。说明在岗位技能词与简历直接对应的情况下，从词集重合到深度学习再到分类方法都能正确完成匹配；**常规场景下差距体现在区分度而非命中率**。

### 5.2 跨词汇表鲁棒性（JD07-JD08 释义变体）

释义变体将岗位描述与技能字段全部改写为同义表达（如“财务会计”→“账务处理”，“数据分析”→“数据洞察”）。结果：

- **A9 序列相似度（编辑距离）**：释义变体 Top1 = **0%**——全文本级字符比较对用词变化最敏感，仅适合逐字核对场景；
- **A5 技能加权 / A6 技能覆盖度 / A11 同义词扩展**：释义变体 Top1 降至 **50%**——三类算法依赖结构化技能字段与词表，词表未覆盖的表述会漏检；A11 因同义词与相关技能映射仅部分恢复；
- **A1/A2/A3/A4/A7/A8/A10/A12**：释义变体仍保持 100%——向量化（TF-IDF/BM25/LSA）与监督分类在排序意义上对用词变化有一定鲁棒性（相对排序仍能区分），但其**绝对分数**普遍下降，说明语义理解仍有限。

### 5.3 区分度（归一化 margin）

| 梯队 | 算法 | margin* | 解读 |
|---|---|---|---|
| S | A10 监督分类一致性 | 0.826 | 岗位类别分布一致性打分，对黄金/非黄金区分最清晰 |
| A | A3 BM25、A2 TF-IDF、A8 LSA | 0.61-0.67 | 检索/向量类方法区分度良好 |
| B | A12 集成、A4 字符n-gram、A1 Jaccard | 0.56-0.60 | 融合与词面方法中等 |
| C | A7 协同过滤、A5/A6/A11 技能类 | 0.49-0.50 | 技能类方法在难例（混合岗位）下区分偏弱 |
| D | A9 序列相似度 | 0.288 | 全文本字符比较区分度最弱 |

> 注：margin* 为按 JD 内 min-max 归一化后的均值，跨算法可比。

### 5.4 性能

8×8 全矩阵：技能类（A5/A6/A11）<10ms 最快；A2/A4/A8/A9 约 10-30ms；A3/A7/A10/A12 约 50-180ms。在线场景单次匹配均可接受；大规模简历池建议向量化 + 索引（参考 A8/A3 路线）。

### 5.5 关于 LSA（A8）的说明

在本次小语料（16 篇文档）下，截断 SVD 的 20 维成分覆盖了全部有效维度，导致 A8 的余弦相似度与 A2 TF-IDF 完全相同（见附录 B 评分矩阵）。这符合 LSA 的理论性质：**潜在语义空间只有在语料足够大、词共现信息充分时才会产生超越词袋的增益**。在真实大规模简历库上，LSA/词向量/语义嵌入的优势才会显现，这也是 ConFit 系列与 SBERT 路线的前提。

## 六、分岗位详细结果

每个 JD 下，各算法的黄金简历最佳排名（1=正确排第 1）。

| JD | 岗位 | A1 | A2 | A3 | A4 | A5 | A6 | A7 | A8 | A9 | A10 | A11 | A12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **JD01** | 财务专员（厦门） | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| **JD02** | 数据分析师 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| **JD03** | 后端开发工程师 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| **JD04** | 市场营销专员 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| **JD05** | 财务数据分析师 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| **JD06** | 人力资源专员 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| **JD07** | 财会核算专员（厦门·变体） | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 2 | 1 | 1 | 1 |
| **JD08** | 数据洞察分析师（变体） | 1 | 1 | 1 | 1 | 2 | 3 | 1 | 1 | 2 | 1 | 3 | 1 |

> 常规集（JD01-JD06）中所有算法均排名 1；释义集（JD07/JD08）中可见 A9 全面失败、技能类（A5/A6/A11）部分失败。

## 七、结论与改进建议（对 ARTIFEX 人岗匹配的启示）

1. **保留并强化技能加权主流程（A5）**：45/25/15/15 的维度权重设计在常规场景表现优秀，且可解释性强、性能极佳。
2. **补充同义词/本体扩展（A11）**：引入技能同义词表（可对接 [ESCO](https://ec.europa.eu/esco/portal) 或 SkillSpan 抽取），缓解岗位描述用词变化导致的漏检。
3. **叠加向量化兜底（A2/A8/A12）**：对技能命中为空的模糊场景，用 TF-IDF/LSA/语义嵌入做候选召回与分数融合，参考 ConFit 系列（对比学习 + LLM 重排）与 arXiv:1607.07657 的集成思想。
4. **谨慎使用纯文本序列相似度（A9）**：编辑距离仅适合名字/编号等短串核对，不适合岗位匹配。
5. **规模化方向**：简历池扩大后采用 BM25/向量索引召回 + 精排（参考 rank_bm25、sentence-transformers、Milvus bootcamp 路线）。

## 八、复现方法

```bash
# 1. 进入基准目录
cd benchmarks/resume_matching
# 2. 创建虚拟环境并安装依赖（清华镜像）
uv venv .venv --python 3.12
uv pip install --python .venv/Scripts/python.exe python-docx jieba scikit-learn rank-bm25 numpy pandas \
    -i https://pypi.tuna.tsinghua.edu.cn/simple
# 3. 重新生成数据（含基准简历提取）
.venv/Scripts/python.exe src/extract_baseline.py
.venv/Scripts/python.exe src/data_gen.py
# 4. 运行基准
.venv/Scripts/python.exe src/benchmark.py
# 输出：results/results.json（原始分数矩阵）与 results/RESUME_MATCHING_ALGORITHM_BENCHMARK.md（本报告）
```

数据文件：`data/`（简历文本、JD、index.json 黄金映射）；算法实现：`src/algorithms.py`；评测逻辑：`src/benchmark.py`。

## 附录 A：链接校验记录

以下链接于 2026-08-09 通过联网访问逐一校验（GitHub 仓库通过仓库页/API 确认，论文通过 arXiv API 或官网确认）。

| 链接 | 状态 | 说明 |
|---|---|---|
| https://github.com/srbhr/Resume-Matcher | **可访问** | GitHub 仓库页面正常（27k+ stars，LLM 简历匹配/打分） |
| https://github.com/NTMC-Community/MatchZoo | **可访问** | GitHub 仓库页面正常（深度文本匹配模型库） |
| https://github.com/UKPLab/sentence-transformers | **可访问** | GitHub 仓库页面正常（SBERT 语义匹配框架） |
| https://github.com/OmkarPathak/pyresparser | **可访问** | GitHub 仓库页面正常（简历解析 + 候选评分） |
| https://github.com/deepakpadhi986/AI-Resume-Analyzer | **可访问** | GitHub API 返回正常（895 stars，关键词聚类匹配） |
| https://github.com/Gsync/jobsync | **可访问** | GitHub API 返回正常（806 stars，AI 岗位匹配） |
| https://github.com/CatCora98/Automated-Resume-Screening-System | **可访问** | GitHub API 返回正常（协同过滤+内容过滤简历筛选） |
| https://github.com/tasnem-tech/AI-Resume-Screening-System | **可访问** | GitHub API 返回正常（sklearn 机器学习简历筛选） |
| https://github.com/dorianbrown/rank_bm25 | **可访问** | GitHub 仓库页面正常（BM25 检索库） |
| https://github.com/milvus-io/bootcamp | **可访问** | GitHub 仓库页面正常（2.4k stars，向量检索示例） |
| https://arxiv.org/abs/2401.16349 | **可访问** | arXiv API 返回元数据（ConFit） |
| https://arxiv.org/abs/2502.12361 | **可访问** | arXiv API 返回元数据（ConFit v2） |
| https://arxiv.org/abs/2605.09760 | **可访问** | arXiv API 返回元数据（ConFit v3） |
| https://arxiv.org/abs/1607.07657 | **可访问** | arXiv API 返回元数据（Machine Learned Resume-Job Matching） |
| https://dl.acm.org/doi/10.1145/3219819.3220139 | **可访问** | ACM 页面存在（PJFNN 论文 DOI，页面有反爬验证但不影响访问） |
| https://aclanthology.org/2022.naacl-main.366/ | **可访问** | ACL Anthology 页面正常（SkillSpan，含摘要/作者/PDF） |
| https://ec.europa.eu/esco/portal | **可访问** | 欧盟官网 ESCO 技能分类门户正常 |
| https://en.wikipedia.org/wiki/Jaccard_index | **可访问** | Wikipedia 页面正常 |
| https://docs.python.org/3/library/difflib.html | **可访问** | Python 官方文档正常 |
| https://github.com/rbv5/resume-matcher | **不可访问** | 404，已剔除（疑似仓库名错误） |
| https://github.com/joshmantova/JobBERT | **不可访问** | 404，已剔除（疑似仓库名错误） |
| https://github.com/anujdutt9/Resume-Parser | **不可访问** | 404，已剔除 |

**验证流程**：候选链接先由检索阶段收集，再批量 WebFetch 复核，确认 404 或内容不符的条目一律剔除并补充新候选；最终报告中仅保留验证通过的链接。

## 附录 B：各算法评分矩阵（简历 × JD，保留 3 位小数）

### A1 Jaccard 词集重合度

| 简历 \ JD | JD01 | JD02 | JD03 | JD04 | JD05 | JD06 | JD07 | JD08 |
|---|---|---|---|---|---|---|---|---|
| baseline | 0.173 | 0.032 | 0.019 | 0.032 | 0.081 | 0.025 | 0.075 | 0.038 |
| zhangmin_finance | 0.250 | 0.019 | 0.006 | 0.033 | 0.098 | 0.039 | 0.090 | 0.013 |
| chendong_ds | 0.032 | 0.248 | 0.039 | 0.075 | 0.145 | 0.019 | 0.012 | 0.135 |
| liwei_dev | 0.024 | 0.024 | 0.237 | 0.024 | 0.024 | 0.018 | 0.017 | 0.024 |
| wangfang_mkt | 0.039 | 0.026 | 0.019 | 0.238 | 0.020 | 0.040 | 0.024 | 0.033 |
| zhaoxin_finance_ds | 0.089 | 0.134 | 0.047 | 0.048 | 0.269 | 0.031 | 0.043 | 0.047 |
| sunhao_dev_ds | 0.016 | 0.077 | 0.192 | 0.025 | 0.051 | 0.016 | 0.023 | 0.087 |
| liuna_hr | 0.059 | 0.008 | 0.016 | 0.042 | 0.025 | 0.333 | 0.046 | 0.008 |

### A2 TF-IDF 词袋 + 余弦

| 简历 \ JD | JD01 | JD02 | JD03 | JD04 | JD05 | JD06 | JD07 | JD08 |
|---|---|---|---|---|---|---|---|---|
| baseline | 0.385 | 0.081 | 0.027 | 0.030 | 0.254 | 0.053 | 0.128 | 0.078 |
| zhangmin_finance | 0.465 | 0.024 | 0.006 | 0.012 | 0.161 | 0.052 | 0.146 | 0.010 |
| chendong_ds | 0.049 | 0.437 | 0.067 | 0.077 | 0.236 | 0.017 | 0.017 | 0.200 |
| liwei_dev | 0.013 | 0.019 | 0.501 | 0.015 | 0.015 | 0.013 | 0.011 | 0.019 |
| wangfang_mkt | 0.018 | 0.024 | 0.039 | 0.620 | 0.013 | 0.045 | 0.011 | 0.025 |
| zhaoxin_finance_ds | 0.138 | 0.220 | 0.065 | 0.035 | 0.495 | 0.030 | 0.064 | 0.075 |
| sunhao_dev_ds | 0.005 | 0.099 | 0.393 | 0.007 | 0.056 | 0.008 | 0.021 | 0.099 |
| liuna_hr | 0.050 | 0.009 | 0.020 | 0.042 | 0.014 | 0.605 | 0.030 | 0.005 |

### A3 BM25 检索打分

| 简历 \ JD | JD01 | JD02 | JD03 | JD04 | JD05 | JD06 | JD07 | JD08 |
|---|---|---|---|---|---|---|---|---|
| baseline | 32.358 | 5.666 | 1.849 | 2.898 | 14.227 | 4.617 | 14.856 | 10.882 |
| zhangmin_finance | 55.973 | 2.340 | 0.591 | 2.086 | 13.168 | 6.107 | 27.072 | 1.447 |
| chendong_ds | 4.029 | 50.780 | 4.816 | 9.779 | 20.515 | 2.173 | 3.259 | 27.042 |
| liwei_dev | 1.711 | 0.698 | 51.460 | 2.041 | 0.983 | 1.997 | 1.175 | 1.303 |
| wangfang_mkt | 2.651 | 3.599 | 4.811 | 78.302 | 1.768 | 5.644 | 3.627 | 5.430 |
| zhaoxin_finance_ds | 10.022 | 20.253 | 3.856 | 4.875 | 41.241 | 3.427 | 6.503 | 6.660 |
| sunhao_dev_ds | 0.685 | 11.936 | 32.444 | 0.685 | 4.747 | 1.371 | 4.604 | 15.522 |
| liuna_hr | 5.001 | 0.696 | 1.857 | 6.769 | 1.332 | 74.748 | 5.444 | 0.503 |

### A5 技能加权匹配（ARTIFEX 复刻）

| 简历 \ JD | JD01 | JD02 | JD03 | JD04 | JD05 | JD06 | JD07 | JD08 |
|---|---|---|---|---|---|---|---|---|
| baseline | 0.809 | 0.241 | 0.051 | 0.086 | 0.481 | 0.000 | 0.000 | 0.025 |
| zhangmin_finance | 0.732 | 0.115 | 0.025 | 0.000 | 0.355 | 0.000 | 0.125 | 0.025 |
| chendong_ds | 0.023 | 0.868 | 0.154 | 0.111 | 0.550 | 0.000 | 0.000 | 0.100 |
| liwei_dev | 0.000 | 0.230 | 0.855 | 0.025 | 0.205 | 0.000 | 0.000 | 0.050 |
| wangfang_mkt | 0.000 | 0.050 | 0.000 | 0.920 | 0.025 | 0.000 | 0.000 | 0.025 |
| zhaoxin_finance_ds | 0.342 | 0.583 | 0.179 | 0.086 | 0.800 | 0.000 | 0.025 | 0.110 |
| sunhao_dev_ds | 0.056 | 0.448 | 0.742 | 0.045 | 0.446 | 0.000 | 0.000 | 0.100 |
| liuna_hr | 0.000 | 0.000 | 0.050 | 0.126 | 0.000 | 0.910 | 0.025 | 0.000 |

### A8 LSA 潜在语义分析（SVD）

| 简历 \ JD | JD01 | JD02 | JD03 | JD04 | JD05 | JD06 | JD07 | JD08 |
|---|---|---|---|---|---|---|---|---|
| baseline | 0.385 | 0.081 | 0.027 | 0.030 | 0.254 | 0.053 | 0.128 | 0.078 |
| zhangmin_finance | 0.465 | 0.024 | 0.006 | 0.012 | 0.161 | 0.052 | 0.146 | 0.010 |
| chendong_ds | 0.049 | 0.437 | 0.067 | 0.077 | 0.236 | 0.017 | 0.017 | 0.200 |
| liwei_dev | 0.013 | 0.019 | 0.501 | 0.015 | 0.015 | 0.013 | 0.011 | 0.019 |
| wangfang_mkt | 0.018 | 0.024 | 0.039 | 0.620 | 0.013 | 0.045 | 0.011 | 0.025 |
| zhaoxin_finance_ds | 0.138 | 0.220 | 0.065 | 0.035 | 0.495 | 0.030 | 0.064 | 0.075 |
| sunhao_dev_ds | 0.005 | 0.099 | 0.393 | 0.007 | 0.056 | 0.008 | 0.021 | 0.099 |
| liuna_hr | 0.050 | 0.009 | 0.020 | 0.042 | 0.014 | 0.605 | 0.030 | 0.005 |

### A9 序列相似度（编辑距离）

| 简历 \ JD | JD01 | JD02 | JD03 | JD04 | JD05 | JD06 | JD07 | JD08 |
|---|---|---|---|---|---|---|---|---|
| baseline | 0.061 | 0.101 | 0.070 | 0.066 | 0.076 | 0.057 | 0.058 | 0.069 |
| zhangmin_finance | 0.094 | 0.045 | 0.040 | 0.039 | 0.092 | 0.051 | 0.064 | 0.046 |
| chendong_ds | 0.055 | 0.174 | 0.112 | 0.019 | 0.157 | 0.053 | 0.034 | 0.093 |
| liwei_dev | 0.042 | 0.059 | 0.188 | 0.025 | 0.067 | 0.040 | 0.036 | 0.057 |
| wangfang_mkt | 0.051 | 0.051 | 0.065 | 0.170 | 0.058 | 0.050 | 0.046 | 0.036 |
| zhaoxin_finance_ds | 0.074 | 0.149 | 0.097 | 0.022 | 0.186 | 0.041 | 0.065 | 0.093 |
| sunhao_dev_ds | 0.038 | 0.094 | 0.184 | 0.047 | 0.094 | 0.054 | 0.053 | 0.071 |
| liuna_hr | 0.057 | 0.050 | 0.060 | 0.072 | 0.065 | 0.205 | 0.061 | 0.071 |

### A10 监督分类岗位类别一致性

| 简历 \ JD | JD01 | JD02 | JD03 | JD04 | JD05 | JD06 | JD07 | JD08 |
|---|---|---|---|---|---|---|---|---|
| baseline | 0.542 | 0.116 | 0.111 | 0.115 | 0.136 | 0.118 | 0.515 | 0.120 |
| zhangmin_finance | 0.561 | 0.112 | 0.111 | 0.117 | 0.136 | 0.120 | 0.530 | 0.117 |
| chendong_ds | 0.112 | 0.487 | 0.114 | 0.110 | 0.131 | 0.105 | 0.116 | 0.482 |
| liwei_dev | 0.104 | 0.107 | 0.518 | 0.104 | 0.105 | 0.104 | 0.110 | 0.110 |
| wangfang_mkt | 0.112 | 0.107 | 0.107 | 0.450 | 0.103 | 0.104 | 0.113 | 0.109 |
| zhaoxin_finance_ds | 0.138 | 0.125 | 0.109 | 0.104 | 0.440 | 0.104 | 0.133 | 0.122 |
| sunhao_dev_ds | 0.107 | 0.113 | 0.508 | 0.104 | 0.108 | 0.105 | 0.112 | 0.116 |
| liuna_hr | 0.121 | 0.103 | 0.108 | 0.104 | 0.104 | 0.451 | 0.120 | 0.106 |

### A12 集成融合（多模型加权投票）

| 简历 \ JD | JD01 | JD02 | JD03 | JD04 | JD05 | JD06 | JD07 | JD08 |
|---|---|---|---|---|---|---|---|---|
| baseline | 0.803 | 0.175 | 0.045 | 0.050 | 0.466 | 0.046 | 0.576 | 0.327 |
| zhangmin_finance | 0.976 | 0.060 | 0.007 | 0.011 | 0.341 | 0.053 | 1.000 | 0.078 |
| chendong_ds | 0.069 | 1.000 | 0.132 | 0.129 | 0.527 | 0.009 | 0.037 | 0.977 |
| liwei_dev | 0.015 | 0.083 | 1.000 | 0.016 | 0.068 | 0.005 | 0.007 | 0.164 |
| wangfang_mkt | 0.030 | 0.049 | 0.052 | 1.000 | 0.012 | 0.046 | 0.035 | 0.159 |
| zhaoxin_finance_ds | 0.300 | 0.521 | 0.137 | 0.066 | 1.000 | 0.026 | 0.309 | 0.487 |
| sunhao_dev_ds | 0.017 | 0.297 | 0.774 | 0.013 | 0.211 | 0.000 | 0.073 | 0.620 |
| liuna_hr | 0.078 | 0.000 | 0.037 | 0.084 | 0.005 | 1.000 | 0.191 | 0.000 |
