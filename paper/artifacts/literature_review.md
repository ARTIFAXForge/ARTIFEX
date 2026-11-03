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
| [Zhang, Jensen, Sonniks & Plank (2022). SkillSpan: Hard and Soft Skill Extraction from English Job Postings](https://arxiv.org/abs/2204.12811)（NAACL 2022） | 英文岗位句子级 span 标注，14.5K 句、12.5K+ 个 span，领域专家标注；三人 Fleiss κ 在细则修订后为 0.70–0.75（token 级与 span 级），最初几轮约 0.59–0.62（据检索摘要，引用前读原文核对） | **⚠️ 威胁 + 参照**：审稿人可能拿它说我们人工一致性低（技能 Jaccard 0.25、F1 0.40）是标注问题。要讲清单位不同：句内 span 对齐 vs 文档级、规范化后的技能清单（后者要名字和粒度都对上）。更可比的是 Chinese-SkillSpan 的严格 span F1 0.532。**论点要写成「自由列清单这种格式（大模型流水线的常用输出）本身可靠性低，要求原文有据能明显改善」**（T35：只留原文有据的技能，模型对两位标注员并集的精确率 0.65 → 0.78） |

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

10-29 补充（两篇都已打开 arXiv 摘要页核实）：

| 文献 | 要点（据摘要） | 关系 |
|---|---|---|
| **[Nakamura, Tan & Yean (2026). Observational Equivalence of LLM and Human Annotation](https://arxiv.org/abs/2609.22133)** ⭐ | 复现 14 篇政治学研究的文本分类：10 个大模型、3 位专家、165 名众包用同一份编码手册；大模型与专家的一致性与专家之间相当，原因是文本与编码规则本身的歧义；人工标签不应仅凭标注质量被当成特权真值 | **⚠️ 先于我们：我们「人与人约等于人与模型」的发现（T35）是在开放词表的技能抽取上的印证，不是新发现**；要引用。我们的新意在后面：这种「低一致性」本身不妨碍趋势分析，换模型才会 |
| **[Zhang & Yang (2026). LLM-as-a-Judge Version Shift: The Instrument Changed, Not the Standard](https://arxiv.org/abs/2610.32986)** ⭐ | 同一家族相邻版本替换后，打分的位置、准则结构、分辨力都可能变；新版本不只是「更严」；整体重新校准修正了均值，解释不了逐对象的离散；提出约 200 次调用的分层锚点审计来诊断失效类型 | **⚠️ 讲法最接近（「仪器换了」）**：他们的场景是 LLM 评审打分、给出诊断；我们是开放词表抽取 + 多重检验下的变化检测、给出可估计的修法（设计型桥接）和代价公式。他们「重新校准只修均值」与我们「比例换算有偏、设计型桥接无偏」相互印证。引言不能把「仪器换了」当成自己的新说法 |
| [Beyond the Mean: Within-Model Reliable Change Detection for LLM Evaluation](https://arxiv.org/abs/2604.27405)；[No Universal Signal Predicts Sample-Level LLM Regression under Version Updates](https://arxiv.org/abs/2608.13607) | 版本更新时逐题的变化被平均数掩盖（检索摘要，**未打开核实**） | 背景：评测侧的版本更新研究，引用前要读 |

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
| **[Chen, Fang, Wang & Yang (2026). The Pulse Beneath the Job Title: Monthly Readings of Requirements and Tasks from 750 Million Chinese Job Ads](https://arxiv.org/abs/2608.26924)** ⭐ | 中国五大招聘平台 2022–2026 年 7.526 亿条岗位，建了 20,721 项要求、44,479 项任务的目录并逐月读市场；摘要说验证了「文本到条目」的映射，但没写抽取用的是什么模型，也没提四年间换模型的影响 | **动机 ⭐**：正是我们审视的做法（大规模、按月、跨多年）。引用时只说「摘要未讨论」，不能说他们没做 |
| [Rony (2026). LLM Meets Job Advertisements: Unmasking Skill Premia in the UK](https://ideas.repec.org/p/unm/unumer/2026010.html)（UNU-MERIT 工作论文 010） | 用 GPT-4 零样本从 2016–2022 年英国招聘广告里抽技能并归类，再做工资溢价回归；摘要页没有抽取准确性的验证 | 动机：经济学已在用大模型抽取的结果做下游统计推断 |
| [De Santo et al. (2026). SkiLLens: Recognising and Mapping Novel Skills from Millions of Job Ads Across Europe](https://aclanthology.org/2026.eacl-industry.65/)（EACL 2026 Industry） | 多语言、人在环的流水线：词向量抽候选，再用编码器链接 ESCO、用大语言模型精修，用于及时监测新技能；摘要没写模型和 ESCO 的版本 | 动机：持续监测的系统必然跨模型、跨分类体系版本 |

> 10-29 补的三篇都已打开摘要页核实。它们共同说明：用语言模型抽技能、再做跨时间或跨样本的统计，已经是经济学和产业界的现成做法；摘要里都没有讨论抽取模型更换对结论的影响。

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

10-29 补充（同一个名字下的 API 模型会变，是「换了尺子」最常见的来源）：

| 文献 | 要点 | 关系 |
|---|---|---|
| [Chen, Zaharia & Zou (2023). How is ChatGPT's behavior changing over time?](https://arxiv.org/abs/2307.09009) | 同一个名字的 GPT-3.5、GPT-4，2023 年 3 月和 6 月两个版本在 7 类任务上行为明显不同；例如 GPT-4 判断质数的准确率从 84% 降到 51%（已核实摘要） | **支撑**：API 模型会在同一个名字下悄悄变化，即使「一直用同一个模型」也可能已经换了尺子 |
| Palmer, Smith & Spirling (2024). Using proprietary language models in academic research requires explicit justification. *Nature Computational Science* 4(1): 2–3 | 只核实了出处，**未读到正文**，引用前必须读原文 | 支撑（待核实内容）：可复现性角度，专有模型会被更新、下线 |

> **对第 6 章定位的影响**：加入 Messing (2026) 后，第 6 章的新意应写成三点——
> ① 比较场景：两窗用不同模型 = 差异性错分，偏移的是差值本身；② 多重检验：BH 的 FDR 在这种偏移下失控，并给出随 n 下降的临界不对称度；
> ③ 应用：首次在岗位技能抽取的变化检测上量化。它建议的「对多个模型取平均」在我们的场景里对应「两窗使用相同的模型组合」，可以写进讨论。

---

## 2.9 用大模型标注做下游推断时的误差修正（2026-10-29 补充）⚠️ 对 RQ5 构成直接威胁

> 10-29 复盘时发现的缺口：这一片已经是成熟方向，第 6 章的「桥接换算」必须正面区分，否则审稿人第一个问题就是「这和 PPI、Egami & Shin 有什么不同」。
> 下表除 Kolen & Brennan（心理测量教科书，未打开）外，每篇都已打开 arXiv 摘要页或 ACL Anthology 页核实。

| 文献 | 要点（据摘要） | 关系 |
|---|---|---|
| [Angelopoulos et al. (2023). Prediction-Powered Inference](https://arxiv.org/abs/2301.09633)（Science 2023） | 用一小份有真实答案的数据，修正机器预测在大数据上的偏差，对均值、分位数、回归系数给出有效置信区间，不对预测模型做任何假设 | **⚠️ 威胁 + 基线**：需要金标准。我们有 T5 的 300 条，可以直接做 PPI 修正的两窗比较当对照组 |
| [Egami, Hinck, Stewart & Wei (2023). Using Imperfect Surrogates for Downstream Inference: DSL](https://arxiv.org/abs/2306.04746)（NeurIPS 2023） | 大模型标注当「不完美替代」，在抽样概率已知的子集上补金标准，双重稳健估计；即使准确率 80–90%，直接用替代标签也会有明显偏差、区间失效 | **⚠️ 威胁 + 支撑**：「直接用会偏」是我们第 6 章的同类结论；需要按设计抽样的金标准 |
| [Audinet de Pieuchon et al. (2025). Benchmarking Debiasing Methods for LLM-based Parameter Estimates](https://arxiv.org/abs/2506.09627)（EMNLP 2025 主会） | 在 4 个数据集上比较 DSL 与 PPI：DSL 偏差更小但更依赖数据集；只覆盖单任务分类、逻辑回归、英德短文本 | **对标**：EMNLP 主会接收了「比较几种修正方法」的论文；我们的场景（开放词表的集合输出、两窗比较、多重检验、换仪器）它没覆盖 |
| **[Egami & Shin (2026). Debiased Inference for AI-Generated Data without Gold-Standard Labels](https://arxiv.org/abs/2608.18294)** ⭐ | 组合多个不完美的 AI 测量，**不需要金标准**就做有效的下游推断；关键假设是「给定真实标签和文本特征，各测量的错误条件独立」，并给出诊断方法 | **⚠️ 最直接的威胁**：和「不需要新人工标注的桥接换算」思路最近。区别见下方定位 |
| [Chen, Rambachan & Tamer (2026). Partial Identification from LLM Prompts](https://arxiv.org/abs/2606.15031) | 多个大模型的错误可能相关时，潜在标签的流行率**完全不可识别**，弱假设下识别集仍是 [0,1]；识别力只能来自外部校准 | **支撑**：只靠模型互证估不出绝对水平（T5 必须留）；也说明桥接换算必须靠一个明确的识别假设，不能空手套白狼 |
| [Said & Villaneau (2026). When LLM Consensus Diverges from Human Judgment](https://aclanthology.org/2026.cas-1.11/)（CAS @ LREC 2026） | 用 Dawid-Skene 从多个大模型的一致性估 GPT-5.2 准确率得 90.7%，对照人工答案只有 71.0%，原因是几个模型**共有的偏差**；还颠倒了模型排名 | **支撑 ⭐**：「错误相关 → 依赖条件独立的潜类方法失效」的现成证据，和我们「蒸馏学生与老师错误相关」互相印证 |
| [BLS (1994). CPS 改版前的新旧问卷平行调查](https://www.bls.gov/osmr/research-papers/1994/pdf/cp940050.pdf)；Kolen & Brennan《Test Equating, Scaling, and Linking》 | 换测量工具时，用两套工具同时测同一批对象来衔接，是官方统计和心理测量的标准做法 | **支撑（经典来源）**：桥接换算不是我们发明的，要引用；我们的新意在于用到大模型抽取器的切换上 |

> **第 6 章（RQ5）的定位要据此改写**：
> - **估计目标不同**：PPI、DSL、Egami & Shin 估的是「真实的流行率是多少」；桥接换算只回答「两个时间窗能不能比」，目标更弱，所以需要的假设也不同。
> - **假设不同**：Egami & Shin 要求各测量的错误条件独立；桥接换算用的是同一批 JD 上两把尺子抽出比例之比，**不要求错误独立**，但要求「同一模型对同一技能的漏抽率在两窗不变」和「误抽很少（或误抽也不变）」。后一条在我们的数据上不一定成立（10-29：模型抽出的技能约 35% 两位标注员都没标），必须先验证。
> - **要做的对比**：直接比较、「两窗必须同模型」规则、PPI（用 T5 金标）、Egami & Shin、桥接换算，在仿真、真实安慰剂、植入变化三种答案已知的检验上正面比较。
> - **可能的新发现**：我们的 4B 由 DeepSeek 蒸馏而来，两者错误高度相关（T5 双标 67 条上，4B 与 DeepSeek 的技能 Jaccard 0.52，而人与人、人与模型都约 0.24），正好违反 Egami & Shin 的前提；Said & Villaneau 是同类现象的旁证。蒸馏出的小模型替代 API 是常见做法，这一点有普遍意义。

---

## 汇总

| 小节 | 篇数 | 状态 |
|---|---:|---|
| 2.1 技能抽取与链接 | 11 | 10-29 补 SkillSpan（人工一致性的参照） |
| 2.2 测量效度 ⭐ | 11（+2 待核实） | 10-29 补 Nakamura 等、Zhang & Yang（都是先于我们的工作，要正面区分） |
| 2.3 劳动力市场变化 | 7 | 10-29 补了 3 篇（已核实）；写作时可再补 1–3 篇经济学文献 |
| 2.4 统计基础 | 7 | 足够 |
| 2.5 标注锚定 | 5 | 足够 |
| 2.6 蒸馏偏差 | 3 | 足够（佐证） |
| 2.7 实体消解 | 4 | 足够 |
| 2.8 可复现性 / 定义不足 / 中心趋势 | 7 | 10-29 补 2 篇；Palmer 等只核实了出处，正文待读 |
| 2.9 下游推断的误差修正（PPI、DSL、无金标准修正） | 7 | 🆕 10-29 补充，已逐篇核实；对 RQ5 是直接威胁 |
| **合计** | **62** | 超过 40–60 篇目标 |

> **两个需要人工补的缺口**：
> 1. 2.3 劳动力市场变化检测偏少，建议补经济学与计量方向的文献（如 Lightcast/Burning Glass 数据的研究）
> 2. 每一篇都要**真读摘要**再引；本文只保证链接真实存在、要点来自检索结果
