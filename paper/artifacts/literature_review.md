# T22 · 相关工作文献整理

> 2026-10-02。按论文第 2 章的四个小节组织，每篇标注「与我们的关系」。
> 所有链接均在调研中实际打开或检索到；**引用前每篇仍须读摘要**，不能只凭标题。
>
> 关系标注：**基线** = 我们与之对比 · **对标** = 同类问题，需讲清差异 · **支撑** = 为我们的论点提供依据 ·
> **威胁** = 审稿人可能据此质疑我们 · **动机** = 说明问题存在

---

## 2.1 技能抽取与分类体系链接

这片**拥挤且规模悬殊**。我们**不在这里正面竞争**，只说明为什么不比。

| 文献 | 要点 | 关系 |
|---|---|---|
| [Large Language Models as Batteries-Included Zero-Shot ESCO Skills Matchers](https://arxiv.org/pdf/2307.03539) | 嵌入召回 + LLM 判定，零样本对齐 ESCO | **基线**（已复现：acc 0.940 / F1 0.936） |
| [Skill-LLM: Repurposing General-Purpose LLMs for Skill Extraction](https://arxiv.org/pdf/2410.12052) | 通用 LLM 改造为技能抽取器 | 对标 |
| [MELO: Multilingual Entity Linking of Occupations](https://arxiv.org/pdf/2410.08319) | 多语言职业实体链接基准 | 对标 |
| [Efficient Text Encoders for Labor Market Analysis (JobBERT V2)](https://arxiv.org/pdf/2505.24640) | 300 万+ 岗位、50 万句，GPT-4o-mini 监督 | 对标（规模参照） |
| [TalentCLEF 2025 · NLPnorth](https://arxiv.org/pdf/2506.19058) | 职位名与技能匹配评测 | 对标 |
| [LLM4Jobs](https://www.sciencedirect.com/science/article/pii/S0950705125003491) | 无监督职业抽取与标准化 | 对标 |
| [Enhancing Job Matching: ESCO and EQF Linking](https://arxiv.org/pdf/2512.03195) | 职业、技能、资质三重链接 | 对标 |
| [Job Skill Extraction via LLM-Centric Multi-Module Framework](https://arxiv.org/pdf/2604.21525) | 多模块 LLM 技能抽取框架 | 对标 |
| **[Chinese-SkillSpan](https://arxiv.org/html/2604.23009)** ⭐ | **中文**招聘文本 span 级能力抽取，2 万+ 实例，ESCO 对齐，**人工 κ = 0.554、严格 span F1 = 0.532**，已公开 | **对标 + 支撑**：唯一的中文同类资源；其低 IAA 说明任务本身对人也难，是我们 Jaccard 0.25 的参照系。我们做文档级结构化抽取 + 变化检测，它做 span 级标注，**互补不竞争** |
| [A Survey on Skill Extraction and Classification from Job Postings (NLP4HR 2024)](https://aclanthology.org/2024.nlp4hr-1.1.pdf) | 技能抽取综述 | 动机 |

---

## 2.2 LLM 抽取的稳定性与测量效度 ⭐ 主战场

这片**活跃且在升温**，是我们该站的位置。共同的局限是**都停在「测出来不稳定」**。

| 文献 | 要点 | 关系 |
|---|---|---|
| [Clean Engineering, Unstable Measurement](https://arxiv.org/html/2609.04198v1) | 预注册研究：LLM 观察者的测量工具本身没通过信度验证 | **支撑**（同一问题在另一领域） |
| [Sensitivity of LLM Structured Extraction to Prompt, Model, and Schema Choices](https://arxiv.org/pdf/2606.05970) | 临床出院小结，结构化抽取对 prompt/模型/schema 敏感 | **对标**（最接近的工作，领域不同） |
| [LLM Data Extraction Reproducibility: 7 Models](https://blog.pebblous.ai/blog/llm-cross-model-consensus-extraction/en/) | 7 个模型读 5 次，仅 76.4% 每次都对；5 模型投票到 93.3% | 支撑（数值参照） |
| [Self-prompting and Cross-model Consensus for Reproducible Extraction](https://arxiv.org/pdf/2608.19025) | 跨模型共识提升可复现性 | 对标 |
| [When LLMs Annotate: Reliability Challenges in Low-Resource NLI](https://aclanthology.org/2026.loreslm-1.17/) | LLM 标注的信度问题 | 支撑 |
| [Reproducibility and Robustness of LLMs for Functional Status Extraction](https://pmc.ncbi.nlm.nih.gov/articles/PMC13060412/) | 临床抽取的可复现性 | 支撑 |
| [Validating LLM-assisted Data Extraction from Clinical Notes](https://pmc.ncbi.nlm.nih.gov/articles/PMC13195338/) | 建议同时报告 LLM–LLM 与 human–LLM 一致性 | **支撑**（方法论依据：我们两者都报） |
| [Evaluating LLMs for Detecting Architectural Decision Violations](https://arxiv.org/pdf/2602.07609) | 4 个 LLM 间 Jaccard 0.73–0.94 | 支撑（**数值下界参照**之一） |
| [Who's Keeping Score? Attune](https://arxiv.org/pdf/2608.14948) | 跨模型 Jaccard 0.53 / 0.76 / 0.84，差异主要来自**分解粒度** | **支撑 ⭐**（同样观察到粒度是主因，与我们的「粒度漂移」一致） |

> **我们的差异点**：上述工作测出不稳定之后就结束了。我们有下一步——
> 归一与融合能回收多少（S1/T8a/A2）、以及**下游的变化检测门禁如何在不稳定输入上不出假结论**（A3）。

---

## 2.3 劳动力市场变化检测

这些工作**默认抽取是可靠的**，直接在抽取结果上做时间比较。**这就是空位。**

| 文献 | 要点 | 关系 |
|---|---|---|
| [Noise is Signal: Density-Based Outliers as Leading Indicators of Occupational Emergence](https://arxiv.org/pdf/2606.22769) | 新兴职业检测，85K+ 岗位；分数 > 0.75 时精确率 77% | **动机**（默认抽取可靠） |
| [Extracting O\*NET Features from the NLx Corpus](https://arxiv.org/pdf/2510.01470) | 公共劳动力市场数据构建 | 动机 |
| [Explainable Labor Market Intelligence: Multi-Frequency Skill Demand Monitoring](https://www.researchsquare.com/article/rs-10061142/v1) | 技能需求监测与预测 | 动机 |
| [Skill Requirements across Firms and Labor Markets (NBER)](https://scholar.harvard.edu/files/ddeming/files/w23328.pdf) | 经济学视角的技能需求测量 | 动机（下游使用者） |

---

## 2.4 变化检测的统计基础 ⚠️ 重要定位修正

**A3（门禁在抽取噪声下的 FDR 控制）的核心结论不是新的统计发现。**
流行病学早已确立：

| 文献 | 要点 | 关系 |
|---|---|---|
| [Benjamini & Hochberg 1995 · Controlling the False Discovery Rate](https://www.semanticscholar.org/paper/Controlling-the-false-discovery-rate:-a-practical-Benjamini-Hochberg/fcef2258a963f3d3984a486185ddc4349c43aa35) | BH 过程 | **方法来源**（门禁所用） |
| [Benjamini & Yekutieli 2001 · FDR under Dependency](https://projecteuclid.org/journals/annals-of-statistics/volume-29/issue-4/The-control-of-the-false-discovery-rate-in-multiple-testing/10.1214/aos/1013699998.full) | 正回归相依下 BH 仍控 FDR | **威胁**：同一 JD 的技能计数相依，需讨论 |
| [Storey 2002 · A Direct Approach to False Discovery Rates](https://genomics.princeton.edu/storeylab/papers/directfdr.pdf) | q 值 | 背景 |
| [Beware of Counter-intuitive Levels of False Discoveries with Strong Intra-correlations](https://pmc.ncbi.nlm.nih.gov/articles/PMC12359981/) | 强相关下 BH 可能报出大量假阳性 | **威胁**：与我们的场景相关 |
| [Differential and Non-differential Misclassification (UNC ERIC)](https://sph.unc.edu/wp-content/uploads/sites/112/2015/07/nciph_ERIC14.pdf) | **非差异性错分使效应偏向零；差异性错分可偏向任意方向** | **⭐ A3 的理论来源** |
| [Bias due to Differential and Non-differential Misclassification (PLOS ONE)](https://journals.plos.org/plosone/article?id=10.1371%2Fjournal.pone.0199180) | 疫苗效力研究中的两类错分偏差 | 支撑 |
| [Proper Interpretation of Non-differential Misclassification (IJE 2005)](https://academic.oup.com/ije/article/34/3/680/682302) | 非差异性错分**在期望上**偏向零，单项研究可偏离 | 支撑（对称情形的细节） |

> **定位修正**：A3 的「对称噪声安全、非对称噪声失控」正是**非差异性 vs 差异性错分**
> 在多重检验下的表现。我们**不应声称发现了它**。
>
> **我们真正的贡献**：
> 1. **识别**出「两个时间窗用不同模型/版本抽取」在结构上就是差异性错分
> 2. 在 BH 多重检验框架下**量化**了临界不对称度随样本量的变化（n=1000 时 0.08）
> 3. 揭示了「**样本越大越糟**」这一对实践者反直觉的后果
> 4. 用实测 Jaccard **反推**出真实系统所处的位置（A3c：不对称度 0.060）
>
> 这样写更诚实，也更有说服力——**借经典理论的力，做领域内没人做过的量化**。

---

## 2.5 LLM 辅助标注与锚定偏差 ⚠️ 对我们的人工标注构成威胁

| 文献 | 要点 | 关系 |
|---|---|---|
| **[Just Put a Human in the Loop? LLM-Assisted Annotation for Subjective Tasks (ACL Findings 2025)](https://aclanthology.org/2025.findings-acl.1323.pdf)** ⭐ | 展示 LLM 预标注后，专家与 LLM 一致率从 **43.9% 升到 71.5%**；标注员服从模型建议 | **威胁 ⭐⭐** |
| [Bias in the Loop: How Humans Evaluate AI-Generated Suggestions](https://arxiv.org/html/2509.08514v1) | 人对 AI 建议的评估偏差 | 威胁 |
| [Bias in the Loop (HDSR 2026)](https://hdsr.mitpress.mit.edu/pub/nrcn4h7d) | 同上，期刊版 | 威胁 |
| [Double Triangle Annotation](https://arxiv.org/pdf/2605.25781) | 先独立判断、后展示模型输出，缓解锚定 | **缓解方案依据** |
| [WhoSaidIt: Human-LLM Collaborative Annotation](https://arxiv.org/pdf/2605.26070) | 人机协作标注 | 背景 |

> **对我们意味着什么**：2,065 条标注是在**显示模型预测**的 Label Studio 界面上做的。
>
> - **高一致率要降格为上界**：96.69%（field）、99.87%（skill_category）、99.5%（技能保留）
>   都可能被锚定抬高，不能写成「模型在 X 上 99.87% 准确」
> - **纠正率反而是下界，结论更稳**：锚定让人倾向接受模型，所以 level 被改 15%、
>   降级:升级 7.09:1、估计类 vs 归类类 2.88× —— 这些是**在锚定压力下仍然发生**的纠正
> - **比值比绝对值更稳**：2.88× 是同一界面、同一锚定条件下两类字段的相对比较，
>   锚定对两者作用相同，比值受影响小于各自的绝对值
>
> **必须改变的做法**：T5（300 条独立测试集）与 T6（κ 盲标）**都要在不显示模型预测的条件下标注**。
> 否则它们继承同样的锚定偏差，起不到独立验证的作用。

---

## 2.6 LLM 蒸馏中的老师偏差（当佐证，不当主菜）

| 文献 | 要点 | 关系 |
|---|---|---|
| [Coupled Calibration and Learning: Mitigating Teacher Bias in LLM Distillation](https://arxiv.org/abs/2609.17474v1) | 2026-09，缓解老师偏差的方法 | 对标（他们做方法，我们做测量） |
| [Auditing Social-Desirability Bias in LLM Annotators](https://arxiv.org/pdf/2606.12426) | 审计 LLM 标注者的系统偏差 | 支撑 |
| [A Survey of On-Policy Distillation for LLMs](https://arxiv.org/pdf/2604.00626) | 蒸馏综述 | 背景 |

---

## 2.7 实体消解：blocking 与匹配

| 文献 | 要点 | 关系 |
|---|---|---|
| [Engineering Entity Resolution for the LLM Era](https://cbsoft.sbc.org.br/2026/data/papers/workshops/Engineering%20Entity%20Resolution%20for%20the%20LLM%20Era%20Requirements,%20Architecture,%20and%20Evaluation%20of%20an%20Open-Source%20Library.pdf) | blocking 已从键/词元方案转向**稠密嵌入近邻检索** | **对标**：OpenFuse 主路径仍是 lexical blocking，T13 显示它够不到跨语言对 |
| [Beyond Scale and Generation: Understanding LM-based Entity Matching](https://arxiv.org/pdf/2607.24688) | LM 实体匹配的分析 | 对标 |
| [Cost-Efficient RAG for Entity Matching with LLMs: A Blocking-based Exploration](https://arxiv.org/pdf/2602.05708) | 以 blocking 控制 LLM 匹配成本 | 对标（与 OpenFuse 的有界 LLM 复核同思路） |
| [GER-LLM: Geospatial Entity Resolution (EMNLP 2025)](https://aclanthology.org/2025.emnlp-main.1186.pdf) | LLM 实体消解 | 对标 |

> **一个可以写进论文的组合观察**：文献说稠密嵌入是好的 **blocking**（召回）默认选择；
> 我们的 S1 发现嵌入是很差的 **matching**（判定）依据——中文技能上同义对与相邻对的余弦分布几乎重合
> （0.689 vs 0.664）。两者不矛盾：**嵌入适合找候选，不适合下结论**。
> 这正好支持「稠密 blocking + 规则/LLM 判定」的两段式设计。

---

## 2.8 LLM 管道的可复现性、定义不足与中心趋势（2026-10-02 补充）⭐

> 这 5 篇**都已逐篇打开 arXiv 摘要页核实**（标题、作者、日期、结论），不是只凭检索摘要转述。

| 文献 | 要点（据摘要） | 关系 |
|---|---|---|
| **[Messing (2026). Hidden Measurement Error in LLM Pipelines Distorts Annotation, Evaluation, and Benchmarking](https://arxiv.org/abs/2604.11581)** | 标准置信区间忽略了评判模型选择、temperature、prompt 措辞带来的方差；朴素标准误比校正后小 40–60%；**这部分方差不随样本量缩小，所以朴素区间的覆盖率随 n 增大而下降**；建议做方差分解、对多个评判模型取平均 | **⚠️ 必须引用并区分（最接近第 6 章的工作）**。它讨论的是**单一数值的估计**；据其全文，它**不涉及**两组/两个时间窗用不同模型测量的比较，**不涉及**多重检验与 FDR，也没有接流行病学的错分理论。我们是它的**比较 + 多重检验 + 差异性错分**版本：差异性误差直接偏移的是「差值」，而不只是放大方差。「样本越大越糟」这一现象不能再说成只有我们发现，要写成「与 Messing (2026) 在单一估计场景的发现一致，我们给出比较场景下的临界阈值」 |
| [Atil et al. (2024/2025). Non-Determinism of "Deterministic" LLM Settings](https://arxiv.org/abs/2408.04667) | 5 个模型在「确定性」设置下各跑 10 次、8 个任务：准确率在自然发生的多次运行间相差可达 15%，最好与最坏可差 70% | **支撑**：同模型重跑也不可复现。我们 temperature=0 的领域重标重跑一致率 95.3%（κ=0.949），见 `within_model_relabel.md`；T8 的同模型重跑臂据此设计 |
| [Yang et al. (2025/2026). What Prompts Don't Say: Understanding and Managing Underspecification in LLM Prompts](https://arxiv.org/abs/2505.13360) | 定义不足的 prompt 在换模型或改 prompt 时**退化的可能性是 2 倍**，有时准确率掉 20% 以上；**简单补上明确要求并不能可靠地改善**（指令遵循能力有限、要求之间会冲突） | **支撑 ⭐**：等级在抽取 prompt 里没有定义（`level_definition.md`），正是这类情形。**也是一个提醒**：在 prompt 里补定义未必有效，不能想当然 |
| [Pecher et al. (2026). Revisiting Prompt Sensitivity in LLMs for Text Classification: The Role of Prompt Underspecification](https://arxiv.org/abs/2602.04297) | 文本分类中观察到的 prompt 敏感性有相当部分来自 prompt 定义不足；带明确指令的 prompt 更稳定 | 支撑 |
| [Zhang et al. (2026). Auditing Multimodal LLM Raters: Central Tendency Bias in Clinical Ordinal Scoring](https://arxiv.org/abs/2605.16386) | 三个 LLM 家族在有序评分上都有明显的**中心趋势（两端向中间压缩）**：低分被高估、高分被低估；few-shot 覆盖全量程、去掉专业术语都消除不了 | **支撑 ⭐（领域不同，作类比证据）**：我们的等级数据呈同样形态——低年限档模型高于人工、5 年以上档低于人工（`level_definition.md`）。T22 要的检索已完成，第 4.3 节可以引用 |

> **对第 6 章定位的影响**：加入 Messing (2026) 后，第 6 章的新意应写成三点——
> ① 比较场景：两窗用不同模型 = 差异性错分，偏移的是差值本身；② 多重检验：BH 的 FDR 在这种偏移下失控，并给出随 n 下降的临界不对称度；
> ③ 应用：首次在岗位技能抽取的变化检测上量化。它建议的「对多个模型取平均」在我们的场景里对应「两窗使用相同的模型组合」，可以写进讨论。

---

## 汇总

| 小节 | 篇数 | 状态 |
|---|---:|---|
| 2.1 技能抽取与链接 | 10 | 足够 |
| 2.2 测量效度 ⭐ | 9 | 足够，主战场 |
| 2.3 劳动力市场变化 | 4 | **偏少，写作时再补 4–6 篇** |
| 2.4 统计基础 | 7 | 足够 |
| 2.5 标注锚定 | 5 | 足够 |
| 2.6 蒸馏偏差 | 3 | 足够（佐证） |
| 2.7 实体消解 | 4 | 足够 |
| 2.8 可复现性 / 定义不足 / 中心趋势 | 5 | 🆕 已逐篇核实 |
| **合计** | **47** | 达到 40–60 篇目标 |

> **两个需要人工补的缺口**：
> 1. 2.3 劳动力市场变化检测偏少，建议补经济学与计量方向的文献（如 Lightcast/Burning Glass 数据的研究）
> 2. 每一篇都要**真读摘要**再引；本文只保证链接真实存在、要点来自检索结果
