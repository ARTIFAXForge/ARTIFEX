# T68 · 在第二个数据集上重复 T66：社交媒体评论针对哪些人群（Measuring Hate Speech）（分析计划，先定后跑）

写于 2026-11-23，在任何模型读这份样本之前。设计时已经看过 T66、T67 的全部结果；这一组是为了回应「机制只在一个数据集上检验过」而加的，论文里标为 post hoc。

## 一、问题

T66 在 GoEmotions 上 K1–K4 全部成立：六次开源升级都超过重跑噪声，流行率的变化主要来自判定门槛移动，门槛对齐受控，投票能缓冲。审稿人会问：换一个任务、换一种构念还是这样吗？

T68 在另一种多标签标注上原样重复 T66 的检验。任务是判断社交媒体评论针对哪些身份群体，数据来自 Measuring Hate Speech（Kennedy, Bacon, Sahn & von Vacano, 2020，arXiv 2009.10277；CC-BY-4.0）。

## 二、数据与尺子

### 数据

- **来源**：Hugging Face 上 `ucberkeley-dlab/measuring-hate-speech` 的 `measuring-hate-speech.parquet`。
  - sha256 `6819525ce61bc24344df9fc3f7bf48270b31038273cc27c67fc225b51433b0e1`；
  - 135,556 行，每行是一位标注员对一条评论的标注，共 39,565 条评论，平均每条 3.43 位标注员。
- **建池**（`scripts/t68_build_pool.py`）：
  - 合格评论 = 至少 2 位标注员；
  - 按 sha256(「T68|」+ 评论编号) 从小到大排，前 12,000 条为池，文件 `data/mhs/t68/t68_pool.jsonl`，sha256 `1d5e1cc20b0149582254960c21bfc221d1e6abc0a4d49bbdfd49ca4d6c769a5f`；
  - **样本** = 池里前 10,000 条。规范序列化同 T66，sha256 `342036ffde094c8f5d5bec6df2baaf81ac98664400dd4ca728e85b3227ee4a32`。
- **类别**：28 个具体的目标人群。取法：在至少有 2 位标注员的评论里，按「至少 2 位标注员选了」的条数从多到少取前 28 个，跳过各维度的「其他」类。
  - 种族：asian、black、latinx、middle_eastern、native_american、pacific_islander、white；
  - 宗教：atheist、christian、hindu、jewish、mormon、muslim；
  - 出身：immigrant、migrant_worker、specific_country、undocumented；
  - 性别：men、non_binary、transgender（原列 transgender_unspecified）、transgender_men、transgender_women、women；
  - 性取向：bisexual、gay、heterosexual（原列 straight）、lesbian；
  - 残障：cognitive_disability。
  - 样本里金标准正例最多的是 women（2,217 条），最少的是 mormon（43 条），都过 30 的门槛。
- **金标准**：同 T66，一条评论有至少 2 位标注员选了某一类，这一类就是金标准正例；r 是选了这一类的标注员比例。
- **内容**：数据里有仇恨言论。只把这份公开的英文数据发给 Kaggle；论文的伦理一节要写明。

### 提示词与读法

- 提示词 `prompts/mhs_targets_slots_v1.md`：一段说明，28 个类别各一句释义，要求按顺序输出 JSON 布尔值。
- 读法与 T66 完全相同。上传的任务 = `scripts/t66_core.py` 原文（不改），加上提示词和评论编号，再加 `scripts/t68_kaggle_job.py`。任务主体开头把核心里的 LABELS、HEAD 换成这 28 个人群；核心的函数在运行时才读这两个名字。

### 尺子（运行）

13 次运行，全部 fp16，模型固定在 T66 的同一批 Hugging Face 提交上，关不关思考也同 T66：

| 编号 | 换法 | 旧尺子 A | 新尺子 B |
|---|---|---|---|
| U1 | 版本升级 | Qwen2-1.5B | Qwen2.5-1.5B |
| U2 | 版本升级 | Qwen2.5-3B | Qwen3-4B-2507 |
| U3 | 版本升级 | Phi-3-mini | Phi-3.5-mini |
| U4 | 版本升级 | Phi-3.5-mini | Phi-4-mini |
| U5 | 版本升级 | Granite-3.1-2B | Granite-3.3-2B |
| U6 | 版本升级 | SmolLM2-1.7B | SmolLM3-3B |

- 重跑：R1 = Qwen3-4B 第二遍，R2 = Phi-4-mini 第二遍，都按打乱的顺序。
- 投票组同 T66：
  - 组 1 = {Qwen2.5-3B, Phi-3.5-mini, Granite-3.1-2B}，组员换法 U2、U4、U5；
  - 组 2 = {Qwen2-1.5B, Phi-3-mini, SmolLM2-1.7B}，组员换法 U1、U3、U6。
- 不做量化和改述提示词。
- 运行环境同 T66：Kaggle 上的 T4 ×2。启动文件 `data/mhs/t68/kaggle/study.py`，用 `scripts/t66_build_kernel.py --study` 拼出。
- 退化规则、技术性失败的处理、每条最多两次机会，都同 T66 第二节。

## 三、量什么

同 T66 第三节：K1、K2、K3、K4 和只描述的部分。代码就是 `scripts/t66_criterion.py` 里的函数，由 `scripts/t68_criterion.py` 换上 T68 的类别、换法、重跑、投票组和数据路径后调用，一行不改。

## 四、判定（写定）

- **K1 成立**：可检验的版本升级不少于 4 个，其中至少 80% 超过噪声。参照取两次重跑中显著比例较大的那一次。
- **K2 成立**：进入判定的升级（SDT 类别上平均 |Δq| ≥ 0.5 个百分点）不少于 4 个，其中至少 80% 的 share_c > share_d，并且 share_c 的中位数 ≥ 0.8。T66 要求不少于 6 个；T68 只有 6 次升级，所以改成 4 个，和 K1 的最少个数一致。
- **K3 成立**：K3a 和 K3b 同时成立，规则同 T66。
- **K4 成立**：同 T66，可算的组员换法不少于 4 个，ρ 的中位数 ≤ 0.5。

## 五、解读（事先说定）

- **K1、K2 都成立**：论文写「在第二个任务（评论针对哪些人群）上重复成立」。
- **不成立**：照实写，并把机制的结论收窄到情绪标注。
- **K3、K4**：解读同 T66，作为补充。
- 结果不管成不成立，都写进论文和附录 A 的登记表。

## 六、花费与顺序

- **花费**：用户 Kaggle 账号的 GPU 额度。按 T66 的速度，13 次运行约 4–5 小时，一个会话。会话超过 11 小时就不再开始新的运行。
- **额度不够时**：同 T66 第六节。没跑完的运行，涉及它的换法记为「未跑」；判定只用跑完的部分，最少个数照旧要求。
- **顺序**：
  1. 写定本计划、任务脚本、分析脚本和自检，拼出启动文件；
  2. 登记所有文件的校验值；
  3. 推到 Kaggle；
  4. 取回结果，核对，登记结果文件的校验值；
  5. 写看结果前的说明；
  6. 用 `--final` 只分析一次，登记结果。

## 七、改动记录

无。
