# ARR 2027 年 1 月投稿：表单与清单草稿

截稿：2027-01-04（AoE）。投稿用的匿名 PDF 由 `latex/submission.tex` 编译得到（`latex/submission.pdf`）。它和 `main.tex` 是同一份源文件，开了审稿模式：有行号，不显示作者。

## 一、投稿表

- **Title**：LLM Annotator Switches Shift the Decision Criterion: Diagnosing and Bridging Spurious Change
- **Paper type**：Long paper
- **Research area**：Computational Social Science and Cultural Analytics（备选：Resources and Evaluation）
- **Keywords**：LLM annotation; annotator drift; measurement error; signal detection theory; prediction-powered inference; pre-registration
- **TL;DR**：When the LLM annotator changes between time windows, it moves the decision criterion and manufactures spurious change; a gold-free audit, diagnosis and bridge detect and remove it.
- **Preprint status**：选有约束力的"评审结束前不发署名预印本"（吕老师已同意）
- **Service contributor**：Shuai Lü（`~Shuai_Lü1`）
- **Authors**（截稿后不能再改；顺序待吕老师确认）：
  1. Hanwen Tao\*（`~Hanwen_Tao3`）
  2. Zhiyi Wang\*（`~Zhiyi_Wang15`）
  3. 和 4. Bolai Yang（`~BolaiYang1`）、Taicheng Liao（`~Taicheng_Liao1`），先后待定
  5. Shuai Lü（`~Shuai_Lü1`，通讯作者）
  \* 同等贡献。注意：`~BolaiYang1` 的名字中间没有空格，投稿前请他在 OpenReview 资料里加上 "Bolai Yang" 并设为首选名
- **Abstract**（直接粘贴）：

Large language models (LLMs) are used as annotators whose labels are compared across time windows, yet the annotator often changes between windows. We formalize such annotator switches and show that they bias prevalence comparisons in ways that per-text agreement, accuracy and the area under the receiver operating characteristic curve (AUC) cannot reveal. We propose a three-step gold-free method: a switch audit tests per-label shifts on shared texts against rerun noise; a signal-detection decomposition attributes each shift to the decision criterion or to discrimination; and a bridge re-annotates a random sample of the old window with the new annotator, to compare windows by a regression estimator or to match its per-label thresholds to the old annotator. In pre-registered experiments, each analyzed once, on Chinese and English job postings, GoEmotions and a hate-speech corpus, reruns of one model never shift a label, whereas switches shift many: 173 of 200 skills for a vendor change and 82–100% of emotion categories for each of six open-weight upgrades. Moving only the criterion reproduces a median 96% of the squared shifts. Naive comparisons report false change in nearly every placebo split once windows reach a few thousand texts; both bridges keep it at or below 7%.

## 二、Responsible NLP 清单草稿

标 [确认] 的要你提供信息；其余按论文现有内容回答。

| 项 | 回答 | 位置 / 说明 |
|---|---|---|
| A1 局限 | Yes | Limitations 一节 |
| A2 风险 | Yes | Ethical Considerations（被误读为"LLM 指标都不可信"的风险） |
| B1 引用数据和模型的创建者 | Yes | §4；附录 B 开头的 Sources of models and data 一段（全部模型、量化方法、LoRA，以及 NYC Jobs、USAJOBS 的来源） |
| B2 许可 | Yes（概括） | Ethical Considerations；USAJOBS 档案为 MIT（附录 B 已写明）。已查到 Qwen3.5、Granite、SmolLM3 为 Apache-2.0，其余数据集的具体许可可补 [确认] |
| B3 与预期用途一致 | Yes | Ethical Considerations |
| B4 个人信息与冒犯内容 | Yes | Ethical Considerations 写了冒犯内容；中文招聘帖不公开发布，分析只用抽取出的技能，帖子里的联系方式既不使用也不发表 |
| B5 数据文档 | Yes | §4、附录 B |
| B6 数据统计 | Yes | §4、附录 B |
| C1 参数量、算力 | Yes | 模型名标了规模；附录 A.3、B.2 写了算力和硬件 |
| C2 实验设置与超参 | Yes | §4、附录 B；分析预注册、不调参。蒸馏 4B 的 LoRA 超参是否写全 [确认] |
| C3 描述统计 | Yes | 置信区间、中位数与范围、安慰剂比例；每项确认性分析只跑一次 |
| C4 现成工具包 | Yes | vLLM、bitsandbytes、固定的 Hugging Face 版本 |
| D1 标注说明全文 | No | 正文只概述了标注细则。按规矩细则不进仓库，是否放进附录由你定 [确认] |
| D2 招募与报酬 | Yes | §4、Ethical Considerations：中文测试集由作者本人标注，没有招募或付费的标注者 |
| D3 知情同意 | N/A | 标注者即作者本人；GoEmotions、Measuring Hate Speech 用的是公开发布的数据 |
| D4 伦理审查 | No | 理由：标注由作者完成，数据是公开招聘广告和公开数据集，不涉及受试者或个人数据 |
| D5 标注者人口特征 | N/A | 标注者为作者本人（以中文为母语的本科生），无单独招募的标注人群 |
| E1 AI 使用 | Yes | Ethical Considerations 末尾：研究问题、检验设计和结果解释是作者的；AI（Claude）写和调试分析代码、跑预注册分析，并协助作者查核文献、起草和修改文字；作者主导并核查，对全文负责（已确认属实） |

## 三、还需要你提供的信息

1. ~~OpenReview ID~~（五位作者已收齐）；吕老师对通讯作者和作者顺序的确认
2. ~~中文测试集标注者~~（已答：作者本人标注）
3. ~~个人信息筛查~~（已答：不公开中文招聘帖，联系方式不使用不发表）
4. ~~AI 用在哪些环节~~（已答：想法是作者的，AI 负责执行；请确认 Ethical Considerations 里的那段话）
5. 标注细则要不要放进附录
