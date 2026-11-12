# paper/econ：经济学论文的工作目录

用 ARTIFEX 的招聘数据写一篇经济学论文：**同一批招聘、同一个工资，换一个读招聘的大模型，工资溢价的估计变多少**。
分支 `paper/econ` 从 CS 论文的分支 `paper/workspace` 分出，复用它的抽取结果、验证池和 T5 盲标。**不合并到 main。**

## 先看什么

| 文件 | 内容 |
|---|---|
| `docs/作者改写清单.md` | **接手改稿从这里开始**：要拍板的 🔶、要核实的、要执笔的、改完怎么核对；附短摘要 |
| `docs/一页纸摘要.md` | 给第一次看的人（老师、团队） |
| `docs/写作方案.md` | 这篇论文是什么、故事线、章节和图表、投稿、还差什么 |
| `outputs/results_summary.md` | 结果综述：登记的检验、次要分析、探索性分析、还不能说的 |
| `draft/draft_v0.md`、`draft_v0_en.md` | 论文初稿（中文、英文；另有同名 .docx）：数据、方法、结果三节已成文；引言、文献、讨论、结论是 AI 初稿，要作者改写；附录 A–F（中英文；Word 合订本 `appendices_zh.docx`、`appendices_en.docx`）和参考文献在同一目录 |
| `draft/self_review.md` | 自审意见：按审稿人的角度提的 35 条和处理情况（含文献转述的核对） |
| `docs/人工抽检说明.md` | 原文要求提取的人工抽检怎么做（表在本地 `data/`，不进库） |
| `plans/analysis_plan_v2.md` | 分析计划（2026-11-12 03:41 登记，之后才跑正式结果） |
| `registry/plan_sha256.txt` | 登记表：计划、脚本、数据、结果文件的 SHA-256 和时间，只追加 |

## 目录

| 目录 | 内容 | 进不进库 |
|---|---|---|
| `scripts/` | 分析脚本（见下） | 进 |
| `registry/` | 登记表 | 进 |
| `plans/`、`outputs/`、`draft/`、`docs/`、`figures/` | 计划、结果、稿子、方案、图 | 负责人审过再进（11-13 这一轮经用户授权自审后推送） |
| `data/` | 分析样本、多把尺子的面板（逐条招聘的工资和读数） | 不进 |

## 脚本

| 脚本 | 做什么 |
|---|---|
| `epaths.py`、`elib.py` | 路径；共用工具（设计矩阵、OLS 与影响函数、配对差、自助法、检验） |
| `e04_build_dataset.py`、`ewage.py` | 从原始输入建带工资的分析样本（工资换算、原文的学历和年限、T5 抽样设计的重建） |
| `e20_build_panel.py` | 建面板：每条带工资的招聘，带上各把尺子读出的等级和技能类别。不做工资分析 |
| `e21_pool_rulers.py` | 验证池：三把尺子的等级溢价、技能溢价、稳健性（登记的检验 A1、A2） |
| `e22_t5_blind.py` | 盲标样本：人工与十把尺子（登记的检验 B1） |
| `e23_dsl_frame.py` | T5 抽样框内用盲标校正 |
| `e24_rank_gradient.py`、`e25_ruler_dispersion.py` | 探索性：按排序换算的工资梯度；十把尺子之间的离散度 |
| `e26_cluster_by_firm.py`、`e27_bootstrap_check.py` | 稳健性：标准误按企业聚类；配对自助法核对解析的区间 |
| `e28_boundaries_by_years.py` | 原文写明同样年限的招聘，各把尺子判成什么等级（只看读数，不涉及工资） |
| `e29_summary.py`、`e30_figures.py` | 汇总（Holm 校正、盲标样本量）；画图（图 1–4，中英文） |
| `e31_appendix_tables.py`、`e32_skill_rules_table.py` | 从已登记的结果拼附录全表（`--lang en` 出英文版）；从 CS 论文的规则代码生成技能归类表 |
| `e33_check_draft_numbers.py` | 核对稿子里的数字是否和已登记的结果一致（改稿后都要跑一遍） |
| `e34_ruler_reliability.py` | 尺子本身的信度：盲标样本上各把尺子两两之间的等级一致率（不涉及工资） |
| `e35_skill_count.py` | 探索性：「要求几项技能」这一计数变量的系数随尺子变多少 |
| `e36_threshold_sim.py` | 机制的模拟（合成数据）：分界线移动时分档溢价和按排序换算的梯度怎么变 |
| `e37_export_docx.py` | 把稿子导出成 Word（pandoc：公式、表格、图、参考文献） |
| `e38_boundary_decomposition.py` | 探索性：把换尺子带来的溢价差拆到两条分界线上 |
| `e39_control_propagation.py` | 探索性：资历作控制变量时，换尺子会不会传导到学历、经验年限的系数 |
| `e40_spotcheck_texts.py` | 原文要求提取的 AI 预检的材料：抽检清单 100 条的原文和提取值（只写到本地 `data/`） |
| `eexp2.py` | 经验年限提取 v2（只改经验年限）；`python eexp2.py dev` 看开发集，`diff` 看全样本 v1 → v2 的变化 |
| `e41_fresh_sample.py` | 新样本 100 条上盲评 v1、v2（`texts` 写出待判的分句，`eval` 出结果） |
| `e41_years_robustness.py` | 稳健性：用 v2 重算用到经验年限的分析（读法 R1–R5 写在脚本开头） |
| `e42_edu_blind.py` | 学历门槛提取在同一批新样本上的盲评（`texts`、`eval`） |
| `e48_magnitude.py` | 描述：把「高级及以上」溢价折成每月多少元 |
| `e47_merge_intern.py` | 稳健性：把实习并入基准组初级，重算 A1、A2 的配对差 |
| `e46_leave_one_industry.py` | 稳健性：逐个去掉一个行业重算 A1、A2 的配对差 |
| `e45_descriptives.py` | 三个样本（全样本、验证池、盲标样本）的描述统计，生成附录 F（中英文） |
| `e44_data_checks.py` | 两项数据核对：验证池、盲标样本与蒸馏 4B 的训练集是否重叠，验证池有没有重复的广告（不涉及工资） |
| `e43_human_check.py` | 人工抽检的工具：`sheet` / `xlsx` 生成本地待填的表（CSV / Excel），`eval` 算 v1、v2、AI 盲评与人工的一致率，`pair` 算两位标注员之间的一致率（说明见 `docs/人工抽检说明.md`） |
| `mecorr.py` | 校正方法：DSL 式、PPI 式；`python mecorr.py` 做合成数据自检 |
| `ereg.py` | 往登记表追加一条 |
| `ereproduce.py` | 复现核对：在临时目录里按原方式重跑已登记的分析，比较结果文件与登记的校验值（不动 `outputs/`） |

## 环境（11-13 复现核对时）

| 用途 | 版本 |
|---|---|
| 分析（e04–e46、elib、mecorr） | Python 3.12.13，numpy 2.5.1（不需要 scipy、pandas 以外的统计包；卡方尾概率、Fisher 检验都在代码里） |
| 画图、导出 Word（e30、e37） | Python 3.13.1，matplotlib 3.10.8，pypandoc 1.17（带 pandoc 3.9），python-docx 1.2.0 |

运行时间（同一台笔记本，`ereproduce.py` 记录）：e38 约 37 秒、e21 约 29 秒、e27 约 17 秒，其余都在 10 秒以内；全部复现核对约 2 分钟。

## 怎么跑

1. 复制 `local_paths.example.json` 为 `local_paths.json`，把 `cs_paper_root` 指到存有 CS 论文数据的 `paper/` 目录。
2. 用后端的 Python，在 `paper/econ/scripts` 下运行。画图要 matplotlib。
3. 每支分析脚本有两种模式：
   - `--dry`：工资在样本内随机打乱，只用来检查代码；
   - `--final`：真实工资。结果文件已存在就拒绝重跑。

## 从原始数据复现（按顺序）

| 步骤 | 命令（在 `paper/econ/scripts` 下） | 产出 | 说明 |
|---|---|---|---|
| 1 | `python e04_build_dataset.py` | `data/analysis_dataset.jsonl` | 要原始输入、语料快照、标注库导出、4B 切分文件（`paper/local_paths.json`） |
| 2 | `python e20_build_panel.py` | `data/panel.jsonl` | 要 CS 论文的运行结果和 T5 导出（`cs_paper_root`） |
| 3 | `python e21_pool_rulers.py --dry` 等；复现正式结果用 `python ereproduce.py` | `outputs/_dry/`；`outputs/reproduce_check.md` | 正式结果已经跑过，`--final` 会拒绝重跑；`ereproduce.py` 在临时目录里重跑并比对校验值（11-13 核对：30 个文件全部一致） |
| 4 | `python e29_summary.py`、`e31_appendix_tables.py`、`e32_skill_rules_table.py`、`e34_ruler_reliability.py`、`e36_threshold_sim.py` | 汇总、附录表、信度、模拟 | 只读已有结果，或不涉及工资 |
| 5 | `python e30_figures.py --lang zh`、`--lang en` | `figures/` | 要 matplotlib |
| 6 | `python e33_check_draft_numbers.py <稿子>` | 打印核对结果 | 改稿后都要跑 |
| 7 | `python e37_export_docx.py ../draft/draft_v0.md --lang zh`；附录合订本 `python e37_export_docx.py --appendices --lang zh` | `draft/*.docx` | 要 pypandoc（带 pandoc）和 python-docx；英文用 `--lang en` |
| 8 | `python e41_fresh_sample.py eval`、`e42_edu_blind.py eval`、`e41_years_robustness.py --dry` | 提取质量的盲评、用 v2 重算 | 盲评要本地的逐条判断（`data/e41_fresh_judgments.json`、`data/e42_edu_judgments.json`，校验值在登记表里） |
| 9 | `python e43_human_check.py sheet`，填表后 `eval` | 人工抽检 | 说明见 `docs/人工抽检说明.md` |

第 1、2 步重建的两个数据文件，校验值应当与登记表里 11-12 03:41 的一致（11-12 08:31 核对过）。

## 规矩

- **先登记，再看结果**：新增或修改分析，先用 `ereg.py` 登记脚本并推送，再跑 `--final`；每项只跑一次。
- 已经跑过的 `--final`（e21–e27、e35、e38、e39、e41_years_robustness、e46、e47）不要重跑；复现核对用 `ereproduce.py`（在临时目录里跑）。
- 数据、逐条招聘的内容、按账号的标注信息不进库。
