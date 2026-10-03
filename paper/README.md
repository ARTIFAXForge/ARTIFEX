# ARTIFEX 论文工作目录

> 分支 `paper/workspace` 专门放论文工作：实验脚本、分析产出、图、标注材料。
> **竞赛评审结束前，这个分支不合并到 main，也不开 PR。**
>
> 从仓库外的「论文工作区」迁入：2026-10-03

---

## 规则

1. **不合并到 main。** 评审结束后再决定哪些内容进主干。
2. **这些东西不进库**（`paper/.gitignore` 已拦住前四类）：
   - `local_paths.json`：本机路径，每人自建
   - 原始与大体量数据：`data/label_studio_export.json`、`data/assigned_records.jsonl`、`data/reclassified/`、`data/validated/`
   - 新标注的导出 `data/annotation_results/`（含标注员账号信息）
   - 按账号的标注明细：`annotation_provenance`、`annotation_time` 两份报告和 `audit_tables.json`（只在负责人本机）
   - 标注服务器归档（含明文密钥，见文末）
3. **只动 `paper/` 下的文件。** 跑后端自带的评测工具时，所有 `--*-output` 参数都指向 `paper/` 下
   （有的工具有多个输出参数，比如 `--json-output` 和 `--markdown-output`，漏掉一个就会写进后端目录）。

---

## 目录结构

```
paper/
├─ README.md               ← 本文件（总索引）
├─ local_paths.example.json  本机路径模板：复制为 local_paths.json 后填写
├─ docs/                   全队文档：论文工作方案、任务清单
├─ scripts/                产生 artifacts 的脚本
│  └─ paths.py               所有脚本共用的路径（仓库内自动推算，仓库外读 local_paths.json）
├─ artifacts/              分析产出：论文要引用的每个数字都在这里（.md 给人读，.json 给机器读）
├─ figures/                论文主图（矢量 PDF + 预览 PNG）与建议图注
├─ prompts/                T8 可选的「补定义」prompt 补充段（运行时传入，不改后端）
├─ data/
│  ├─ annotation_samples/    T5 / T6 盲标任务、Label Studio 配置、标注规程 ← 标注员从这里开始
│  ├─ t8/                    T8 的 JD 清单、运行说明（README.md）、运行结果（runs/）
│  ├─ t17_predictions/       各模型在 T5 那 300 条上的预测（老师模型的已从语料取出）
│  ├─ dev_gold_recovered.jsonl  人工技能对 gold（100 对）
│  ├─ reclassified/ · validated/ · label_studio_export.json · assigned_records.jsonl   只在本机，不进库
│  └─ annotation_results/   新标注的导出放这里，不进库
└─ recovered/              从 git 历史取回的、已从主干删除的代码（新兴岗位链）
```

---

## 产出索引（按论文章节）

### 第 3 章 · 系统与数据

| 产出 | 结论 | 脚本 |
|---|---|---|
| `annotation_provenance.md` ⭐（只在负责人本机） | 2,065 条标注中 **414 条经 API 批量提交**；去掉后审计结论不变，主口径改用界面 1,651 条；语料金融行业 95.1% 由另一模型补抽 | `s8_annotation_provenance.py` |
| `audit_tables.md` | 7 张审计表（全量口径，顶部有口径说明） | `build_audit_tables.py` |
| `annotation_time.md`（只在负责人本机） | 复核模式实测 33 秒/条；盲标 2.5–4.2 分钟/条 | `s7_annotation_time.py` |
| `rejoin_report.md` | 复核元数据回接：12,142 条零失配，恢复 1,518 条复核标记 | `s4_rejoin_review_metadata.py` |
| `annotation_samples.md` | T5 / T6 抽样，零泄漏；4B 现有测试集 44% 是机器标签 | `s6_prepare_annotation_samples.py` |

### 第 4 章 · 仪器有多不稳

| 产出 | 结论 | 脚本 |
|---|---|---|
| `matching_sensitivity.md` | 字符级匹配口径的敏感性 | `t8a_matching_sensitivity.py` |
| `semantic_matching.md` | bge-m3 在人工 gold 上校准：文献阈值下一致性 0.50 < 文献下界 0.53 | `s1_semantic_matching.py` |
| `attention_controlled.md` / `task_dichotomy.md` | 估计类 vs 归类类字段：2.88×，p = 2.2e-43（界面口径） | `t20c_*.py` / `t20d_*.py` |
| `level_definition.md` ⭐ | 「高估资历」要改写：62% 的降级在没写年限的记录上，证据弱时模型默认居中 | `s9_level_definition.py` |
| `category_agreement.md` | 技能分类人机一致 99.87%（上界） | `t20b_category_agreement.py` |
| `skill_omission.md` | 主要错误是漏抽不是误抽 | `t14b_omission.py` |
| `confidence_discriminability.md` | field / level 置信度校准好，技能层无区分度 | `t14_confidence_discriminability.py` |
| `power_analysis.md` | T8 样本量：建议 300 组；每组两次新抽取 | `s3_power_analysis.py` |
| `within_model_relabel.md` ⭐ | 同一模型同配置重跑（领域重标，temperature=0）一致 95.3%；只改批大小降到 91.0% | `s12_within_model_relabel.py` |
| `annotation_power.md` | T6 两臂可测出约 0.2 以上的 κ 差；T17 用 300 条能测出 8–10 个百分点的差距 | `s11_annotation_power.py` |

### 第 5 章 · 归一与融合能回收多少

| 产出 | 结论 | 脚本 |
|---|---|---|
| `instability_taxonomy.md` | 38.8% 分歧机械可解释，61.2% 需人工判定 | `a2_instability_taxonomy.py` |
| `openfuse_on_gold.md` | OpenFuse 误合并恒为 0；gold 正例 84% 跨语言（🔶 代表性待定） | `t13_openfuse_on_gold.py`、`t13b_openfuse_semantic_path.py` |

### 第 6–7 章 · 变化检测门禁

| 产出 | 结论 | 脚本 |
|---|---|---|
| `job_evolution_report.md` / `job_evolution_performance.md` | 九场景复现，数字与仓库记录完全一致 | 后端 `tools/evaluate_job_evolution.py`、`benchmark_job_evolution.py` |
| `evolution_bootstrap_ci.md` | 配对聚类 bootstrap：误报率差值 −0.131 [−0.169, −0.099]；`thirty_posting_power` 显著变差（权衡） | `s2_bootstrap_ci.py` |
| `fdr_under_noise.md` / `fdr_threshold.md` | 差异性错分破坏 FDR，样本越大越糟；n=1000 临界不对称度 0.08 | `a3_fdr_under_noise.py`、`a3b_threshold.py` |
| `jaccard_to_epsilon.md` | 实测 Jaccard 反推不对称度约 0.060 | `a3c_bridge.py` |
| `real_data_placebo.md` ⭐ | 真实数据安慰剂：同一模型抽取时，22 个领域各随机二分 200 次，只有 0.02% 报出假变化 | `s13_real_data_placebo.py` |

### 第 8 章 · Lessons Learned

| 产出 | 结论 | 脚本 |
|---|---|---|
| `conversion_failures.md` | **顶部有 10-02 更正**：界面修改失败 37.2%；改证据片段的失败 86.6%（转换器要求逐字符对齐完整片段） | `t21_conversion_failures.py` + `s8` |

### 第 2 章 · 相关工作

| 产出 | 内容 |
|---|---|
| `literature_review.md` | 47 篇，八个小节；§2.8 的 5 篇逐篇核实，其中 **Messing (2026) 必须在第 6 章引用并区分** |

### 图

| 文件 | 内容 |
|---|---|
| `figures/fig1_agreement_vs_matching.pdf` | 一致性 vs 匹配口径 |
| `figures/fig2_fdr_vs_asymmetry.pdf` | 假发现比例 vs 漏抽率不对称度 × 样本量 |
| `figures/README.md` | 建议图注（英文）与配色验证结果 |

由 `scripts/s5_figures.py` 生成。

---

## 标注员从这里开始：`data/annotation_samples/`

| 文件 | 用途 |
|---|---|
| **`标注规程.md`** | 先读这个：领域表、等级规则、技能写法、建项目步骤、试标、导出 |
| `T5_test_set_300_blind.json` + `T5_blind_label_config.xml` | T5 独立测试集（盲标） |
| `T6_armB_blind.json` + `T6B_blind_label_config.xml` | T6 B 臂（盲标） |
| `T6_armA_{gold,hard}_tasks_with_predictions.json` + `T6_armA_{gold,hard}_label_config.xml` | T6 A 臂（带原预测，原配置） |
| `T5_test_set_300_index.jsonl` / `T6_iaa_200_index.jsonl` | 抽样索引（行业、切分、所在臂、第一位标注员） |

由 `s6_prepare_annotation_samples.py`（抽样）和 `s10_build_annotation_kit.py`（配置与规程）生成。
**一律新建 Label Studio 项目，不改原来 6 个复核项目的设置。**

---

## 待跑实验的工具（已通过离线自检，等人工或预算）

| 工具 | 用途 | 说明 |
|---|---|---|
| `scripts/t8_run_extraction.py` | T8：用生产抽取器在 T5 的 300 条 JD 上跑一次（一个模型、一种 prompt） | `--self-test` 离线自检；`--dry-run` 只看配置；可断点续跑 |
| `scripts/t8_analyze.py` | T8：跨模型 / 同模型 / 补定义三组对比，自动拒绝配置不一致的比较 | 输出 `artifacts/t8_results.*` |
| `scripts/t17_eval_t5.py` | T17：T5 导出后，各模型的领域、等级、技能指标与两两比较；双标 κ；试标速度 | `--build-teacher` 已执行 |
| `scripts/t6_kappa.py` | T6：两臂 κ 与锚定效应 | 输出 `artifacts/t6_results.*` |

T8 的完整步骤见 `data/t8/README.md`。

---

## 第一次使用

**1. 配本机路径。** 复制 `local_paths.example.json` 为 `local_paths.json`，填写用得到的几项：

| 键 | 内容 | 哪些脚本要用 |
|---|---|---|
| `corpus` | 语料快照 `classified_records.jsonl` | 大部分审计与抽样脚本 |
| `label_studio_db` | 标注服务器的数据库导出目录 | 审计、标注来源、T6 |
| `server_files` | 标注服务器的文件归档（⚠️ 含明文密钥，见文末） | s4、s8、s12、s13、t21 |
| `split_4b_dir` | 4B 模型训练数据的上级目录 | s6 |
| `bge_m3_hub` | bge-m3 的 HuggingFace 缓存目录 | s1、`t8_analyze.py --semantic` |
| `backend_env` | 后端 `.env`（只在 T8 真跑时用） | t8_run_extraction |

离线自检（`--self-test`）不需要这里的任何一项；T8 的两个自检会用到分支里的 `data/t8/T8_docs.jsonl` 和 `prompts/operationalized_addendum.md`。

**2. Python。** 用后端的虚拟环境（用 git worktree 检出本分支时，指向主检出里的那份）：

```bash
cd paper
PY=../backend/.venv/Scripts/python.exe
PYTHONIOENCODING=utf-8 $PY scripts/<脚本>.py
```

`s1_semantic_matching.py`、`s5_figures.py` 和 `t8_analyze.py --semantic` 还需要 torch、transformers、matplotlib，
后端虚拟环境里没有，用另一个装了这些包的 Python 运行。

## 复现

`scripts/` 下的脚本都不带参数，直接运行即可重新生成对应的 `artifacts/`。2026-10-03 迁入本分支后全部复跑核对过，
数字与迁移前一致。唯一的变化：`s2` 的分场景区间原来用 Python 的随机化 hash 当种子、每次运行都不同，现已改成固定种子，
有两处区间下界在第 4 位小数上变动（结论不变）；`t14b`、`s8` 并列项的排列顺序也改成了固定的。换 hash 种子复跑，全部产出逐字节相同（PDF 里内嵌的生成时间除外）。

> ⚠️ **下面几份报告在脚本生成后手工补写过解读，直接复跑会把补写的部分冲掉**：
> `conversion_failures.md`（及 `.json`）、`evolution_bootstrap_ci.md`、`instability_taxonomy.md`、`matching_sensitivity.md`、
> `openfuse_on_gold.md`、`power_analysis.md`、`semantic_matching.md`。
> 复跑后用 `git diff` 检查，补写的段落被冲掉就用 `git checkout -- <文件>` 恢复。

后端自带的两个评测工具要重定向**全部**输出：

```bash
cd backend
.venv/Scripts/python.exe tools/evaluate_job_evolution.py \
  --dataset tests/fixtures/job_evolution_golden.json \
  --json-output ../paper/artifacts/job_evolution_report.json \
  --markdown-output ../paper/artifacts/job_evolution_report.md
.venv/Scripts/python.exe tools/benchmark_job_evolution.py \
  --repeats 7 --warmups 2 \
  --json-output ../paper/artifacts/job_evolution_performance.json \
  --markdown-output ../paper/artifacts/job_evolution_performance.md
```

## 已知的口径更正（写论文时注意）

- 审计统计以**界面提交的 1,651 条**为主口径（`annotation_provenance.md`）
- 「模型系统性高估资历」改为「证据弱时默认居中」（`level_definition.md`）
- 转换失败率：界面修改 37.2%，不是 27.3%（`conversion_failures.md` 顶部）
- 技能新增 / 删除是 107 / 41（全量）或 107 / 24（界面），不是 402 / 95
- 技能分类是 **21 类**，不是 20 类
- 等级偏差写成「向中间压缩（中心趋势）」，不写「高估」（`level_definition.md`）
- 「样本越大越糟」要引用 Messing (2026)，我们的新意在两窗比较 + 多重检验（`literature_review.md` §2.8）

## 评审结束后要做的

1. 决定本分支哪些内容合并进主干（论文复现材料包、有长期价值的分析脚本挪进 `backend/tools/`）
2. `recovered/emerging-chain/` 放进论文复现材料包（**不要恢复到主干**，那条链已下线）
3. 修转换器或标注界面，使证据片段在提交时就做往返校验（`conversion_failures.md` 的建议）

---

> ⚠️ 标注服务器归档（`local_paths.json` 里的 `server_files`）含明文密钥与初始凭据。
> **不要进 git、不要打包外发、不要放进论文附录。**
