# 论文工作交接（2026-11-23 11:48 更新；上一版 11-23 11:03）

接手的会话（Claude 云端或换号）先读完这一页再动手。个人筹备文档（11 号事实、17 号蓝图、18 号状态、19 号审稿意见）只在用户本机，不进仓库；需要的规矩、状态和待办都抄在这里。总索引见 `README.md`。

## 怎么开始（给用户）

在 claude.ai/code 选仓库 `ARTIFAXForge/ARTIFEX`、分支 `paper/workspace`，第一句发：「先读 paper/HANDOFF.md，按里面的规矩接着做待办」。

## 规矩（用户定的，必须照做）

- **语言**：回复用简体中文；代码、命令、路径照原样。
- **署名**：提交信息、PR、任何交付物都不加 Co-Authored-By、Generated with 之类的署名。这是用户对所有项目的要求，优先于工具的默认设置。
- **分支**：只在 `paper/workspace` 上工作，绝不合并到 main。提交时只加明确的路径，不用 `git add -A`。
- **推送**：
  - 代码直接推。
  - 重要的文档（论文稿、要发给别人的材料）先给用户审，再推。其他文档（交接说明、计划、提示词、过程记录）直接推，推完在汇报里说一声。这是用户 11-23 定的，以前是所有新写或改过的文档都先审。
  - 永远不推：个人筹备文档、`docs/` 下的全队文档、标注细则和会前练习等标注文档、`deploy/`、`scripts/t5_progress_dashboard.py`、`artifacts/t17_annotator_speed.json`、原始回复日志（`_raw`）、语料、`model_runs`、t33 文档池数据。
- **先定后跑（预注册）**：
  - 每项检验先写计划，把计划、脚本、启动文件的 SHA-256 和一段说明追加到 `data/t33/plan_sha256.txt`（只追加，不改旧行），然后才跑。
  - 数据齐了先写「看结果前的说明」，再用 `--final` 只分析一次，最后登记结果文件的校验值。
  - 已经看过的分析（到 T67 为止全部，含 `t48 --pair qwen35`）**不要再跑 `--final`**。
- **每条最多两次机会**：分析只认前两次尝试里的成功。
- **时间**：写任何时间前先运行 `date`，不要估。
- **数据文件按字节存取**：`.gitattributes` 把 `data/t8/**`、`data/english/**`、`data/goemotions/**` 和登记表标成 `-text`，不要改。
- **密钥**：只让用户在终端或 getpass 提示里输入。聊天里贴的 key 不用、不存；不读 `.env` 和被忽略的模型配置文件。
- **其他**：
  - 停止或重启用户的任务前先问。
  - 不删用户的文件，不改系统设置。
  - 下载模型要用户同意。
  - 魔搭只传公开英文数据，中文语料绝不上传。
  - 只在任务完成或卡住时汇报，不定时报进度。

## 现在的状态

- **实验全部做完**，到 T65，结果都在 `artifacts/`，计划在同名的 `*_plan.md`。
- **11-03 的四项**：
  - T57 等级补定义：L1 ❌，L2 ✅，L3 ❌。
  - T58 流程升级：P1 ✅，20/44。
  - T59 GoEmotions：A1、A2、A3 都 ✅。
  - T60 英文补定义：D1 ✅，D2 ❌，D3 ✅。
- **11-04 魔搭第二批（每项只分析一次，结果校验值已登记）**：
  - T62 量化（Qwen3-8B bf16 → 官方 AWQ 4 位）：
    - Q1 ✅：GoEmotions 23/28，原版重跑 0/28；
    - Q2 ❌：NYC 0/158，但有 4 个类别显著，都往下；
    - Q3 ✅：直接比较 1,000 条时 42% 的分割报假变化，5,000 条起 100%；桥接 ≤ 5.5%。
  - T63 区分规则：E1 ✅（9 个目标类别的差距 0.83 → 0.66）、E2 ✅、E3 ❌（22/27 对 26/28）、E4 ✅（一致率 0.36 → 0.45）。
  - T64 要求引用原文：F1、F2、F3 都 ❌（相对差距 0.98 → 1.04），F4 ✅（准确率不降）。「要推断的分歧靠要求引用原文」这条补救被否定。
  - C2（T61 改动 1，Qwen3.5-9B，探索性）：
    - NYC 152/270，重跑 0/240（逐条相同只有 52%）；
    - SkillSpan 16/42、USAJOBS 62/129；三份数据上类别判据都不成立；
    - 安慰剂、桥接成立。
    - SkillSpan 的一致性阶梯（`t48 --pair qwen35`）：11-04 17:15 在本机跑完，只跑一次，校验值已登记，不要再跑。逐条 Jaccard，原样 → 包含 → 语义 0.70 → 类别：专家对 Qwen3.5-9B 0.105 → 0.286 → 0.469 → 0.720，专家对 Qwen3-8B 0.084 → 0.207 → 0.306 → 0.681，两个模型之间 0.130 → 0.263 → 0.398 → 0.747。每份岗位 23.8 对 12.4 个技能，专家 33.9 个片段。只描述，已写进两版的附录 G。
  - T65「换尺子轻重」图（`figures/fig_ladder.*`）：
    - 平均偏移（百分点）：重跑 0.03–0.10；量化 1.07（GoEmotions）、0.37（NYC）；改提示词 0.28–1.56；版本升级 1.16–4.43；换厂商 1.14–1.49。
    - 人工标注员两两比较的中位数是 4.29，是事后加的参照，样本小。
- **登记表**：最后几条依次是：
  - 11-04 14:03、14:07：T65 的计划和画图脚本；
  - 15:30：看结果前的说明；
  - 15:33：结果校验值和判定；
  - 15:56–15:59：图 2（fig7）脚本改动、一次崩溃的修复（类别表只在本机，中文重跑参照沿用 11-01 登记的数）、输出校验值和新看到的 Qwen3.5-9B 重跑参照行；
  - 16:12–16:13：换尺子轻重图的双栏版（`--compact`，只读已有数据、不重算）和输出校验值。
  - 11-04 17:15：`t48 --pair qwen35` 的看结果前说明和结果校验值；
  - 11-04 17:30：换行说明。逐个核对登记过的校验值：83 个文件逐字节一致；41 个在用户 Windows 本机生成的结果文件（含 17:15 的两个 t48 文件）登记的是 CRLF 换行下的值，git 把 `artifacts/` 存成 LF，把仓库里的文件按字节换成 CRLF 就等于登记值，内容没变；`t43_english.py` 的差别 11-03 16:07 已说明；36 个本来就不进库。`.gitattributes` 没改。以后核对本机生成的结果文件，先把 LF 换成 CRLF 再算。
- **图**：
  - 图 2（`figures/fig7_category_shifts.*`）已重画：加了 T60 补定义三行、T62 量化（NYC）一行、C2 三行（探索性）和 Qwen3.5-9B 重跑参照一行，共 23 行。
  - 图 1 的双栏版 `figures/fig_ladder_compact.*`：给 LaTeX 用，原来的 `fig_ladder.*` 不动。
- **初稿**：
  - `drafts/draft_v3.md`：长版，用户 11-04 审完。11-04 下午又改了：图 2 图说；表 1 补上漏列的检验（E3b、U2c、U1b/U2b 的 H8a/H8b、H4 分两对、T54 D2/D3、T57 L3、T60 D3），图注改成「每一项有事先判定规则的检验」；附录 A 加了登记时间线表 A1；附录 I 补回 Said & Villaneau (2026)。干净版 `drafts/draft_v3_clean.{pdf,docx,md}` 已按这一版重新导出（PDF 21 页，LibreOffice 转的）；11-04 17:00 改完文献后又导出一次，干净版里只变了文献的 † 和 Xie 等那一条。
  - `latex/main.tex`：会议版，用户 11-04 审完。ACL 官方模板（`acl.sty`、`acl_natbib.bst` 原样从 acl-org/acl-style-files 取来，没改），用 `[preprint]` 选项：作者栏照用户的意思写「保留」（`CJKutf8` 排中文），不出「Anonymous ACL submission」，有页码、没有行号；真投稿时改回 `[review]`。`references.bib` 照抄 v3 的文献表；新加的 10 条都已核实，记录在文件开头的注释里。正文 8 页（局限性从第 9 页开始），全文 17 页，17:00 改完文献后重编过，页数没变。比长版删了重复、细节挪进附录；正文的检验表只列主要主张（LaTeX 按出现顺序编号，所以是表 3），次要检验放附录表 5；新加附录 L 放挪出来的细节。在 `latex/` 下编译：`pdflatex main && bibtex main && pdflatex main && pdflatex main`，图从 `../figures/` 读。
  - 11-04 17:23：`main.tex` 和 `references.bib` 加了 t48、文献和第三份外部意见的几处（本机没有 TeX，当时没重编）。
  - 11-04 17:34 云端重编：加了那几处以后正文超了 11 行，在正文里删了和别处重复的几句压回 8 页（局限性从第 9 页开始，全文 17 页，没有超宽的行），第三份意见要的几处都没动。删的是：第 5 节联邦职位的例子（挪进第 6 节「真实月份」）、量化段末和引言新句重复的 1.1 对 4.4、相关工作里一个分句、讨论里重复第 5 节结论的半句、第 3 节「同名后继」一句和「验证池」一句、§4.2 开头「各类换法差别不如想象的大」半句（和引言新加的轻重那句有点打架）、预注册一段里「脚本拒绝不完整数据」半句、「规模与成本」一个分句改了措辞。「验证池按固定随机顺序」和「脚本拒绝不完整数据」两句补进了附录 A。会议版里的数字仍然都能在 v3 里找到。v3 本身没动；干净版和 v3 一致（只有日期写法不同），不用重导。
  - `drafts/draft_v2.md`：上一版，原样保留。
  - `drafts/draft_v1_reframed.md`：长版底稿，细节数字都在这里。
  - 思路记录：`drafts/ideas_2026-11-03.md`。
- **参考文献**：v2、v3 新加的 10 条全部对过原始页面。11-04 17:00 六条；17:23 四条：Benjamini & Hochberg 对 OUP 页面，Forman 和 Esuli 等对 Springer 页面和 doi.org，Yan 等对 CVF 页面。记录在 `references.bib` 开头和 v3 文献表上面。
- **第三份外部意见**（11-04，审的是会议版）采纳了四处：
  - 相关工作写明和 Zhang & Yang（2026）的区别；
  - 引言加一句各类换法的轻重（用 T65 的数，它给的排序没有对应的数据，没用）；
  - 量化在两个任务上结果不同，写两种读法，都标明没检验；
  - 会议版第 5 节「软技能」一段压短，第 4.3 节去掉一句附录里有的内容。
  它给的录用概率无从核实，不作依据。
- **结果数据**：
  - 主运行文件和记录已推送：`data/t8`、`data/english/runs`、`data/goemotions`，含第二批的 `_t61_C2`、`_t62_D`、`_t62_E`、`_t64_F`。
  - 原始回复日志不进库。
  - 例外：用户在 2bfe7db 把四个结果 zip 直接放到了仓库根目录，zip 里带着 `_raw`。
    - 用户让我自己决定。11-04 已在 331360c 用普通提交把它们从分支上移掉，历史里保留，没有改写历史。
    - 扫过：里面没有密钥，命中的只是公开的 USAJOBS 公告编号。
    - 以后若要公开仓库、想彻底清掉，再用 git filter-repo 加强制推送，先问用户。

- **11-22 探索与新方向**（用户想冲 ACL 主会，要新角度、新实验）：用现有运行做了三组探索性分析（`scripts/x02`–`x04`，只打印，已登记，不是检验）。最强的发现是：换尺子挪的是判定门槛，不是辨别力。GoEmotions 上只换门槛能复现流行率变化的 0.94–0.99，SkillSpan 类别层 0.89–0.98；升级是各类别各挪各的（平均几乎不变，标准差 0.49）。另外，三个模型投票能把换掉一个成员的影响压到约三分之一。全部判断、文献线索和建议的新实验 T66（机制确认 + 补实例、门槛对齐、示例锚定、三模型轮换）见 `drafts/ideas_2026-11-22.md`。文献只看了搜索摘要，没读原文。用户 11-22 让在 Kaggle 上跑 T66。

## 待办（按顺序）

0. **T66**（11-22 晚开始，在用户的 Kaggle 上跑）：
   - **已推送的代码**（18d765d）：
     - `scripts/t66_core.py`：逐类读 true/false 分数的打分核心。答案强制成固定顺序的 JSON，每个值的位置读 d = logit(true) − logit(false)，在 fp32 下由最后一层隐藏状态算；共享开头用 KV 缓存。
     - `scripts/t66_selftest.py`：CPU 自检，用小随机模型加真分词器。
     - `scripts/t66_build_kernel.py`：把任务拼成 Kaggle 启动脚本。
     - `scripts/t66_env_check2.py`：第二次环境检查。
     - `scripts/t66_kaggle_job.py`：正式任务主体。从 GoEmotions 官方地址下载 CSV，按内嵌的编号重建样本并核对哈希。
     - `scripts/t66_criterion.py`：K1–K4 分析，带 `--self-test`。
     - 两次环境检查的启动脚本原件在 `data/goemotions/t66/kaggle/`，哈希已登记。
   - **11-22 22:53 登记**（980423d 已推）：计划、两份提示词、全部脚本、正式任务启动脚本 `data/goemotions/t66/kaggle/study.py` 的校验值都在登记表里。22:54 把启动脚本推到 Kaggle（`artifex-t66-study`），排队等 GPU。
   - **11-23 用户同意后已推**：
     - `artifacts/t66_criterion_plan.md`（计划，已写定、已登记）；
     - `prompts/goemotions_slots_v1.md`、`prompts/goemotions_slots_para_v1.md`；
     - `data/goemotions/t66/kaggle/study.py`（里面嵌着两份提示词）；
     - 本页。
     注意：18d765d 推上去的 `kaggle/check2.py` 里嵌着 v1 提示词的原文（和 T59 只差最后一句）。
   - **第二次环境检查**（`artifex-t66-check2`）：排队约 4.5 小时没启动；接口取消返回 403，11-23 01:59 删除（删除接口可以用）。登记表 be73dbb 记了这段。
   - **Kaggle 排队**：11-22 13:27 以后提交的 GPU 任务都拿不到 T4；只用 CPU 的小任务能马上跑。正式任务 `artifex-t66-study` 从 22:54 起一直在排队。轮询别太勤：每 2 分钟查两个任务时遇到过 429。
   - **11-23 03:54 的排查**（登记表 b85cd42、1912d99、c865505）：
     - 猜测：会话要等自己的时限放得进剩下的额度才启动。第一次检查启动时额度是满的（21600 秒），之后提交的任务都没设时限。
     - 于是推了一个只打印显卡的探针 `artifex-gpu-probe`，时限 21000 秒（剩余额度 21386 秒），6 分钟后仍在排队，猜测没得到支持。
     - 第二个探针（时限 600 秒）被拒：每个账号最多 2 个批量 GPU 会话，排队的也算。
     - 04:01 删掉 21000 秒探针、推了 600 秒探针 `artifex-gpu-probe2`。探针马上跑完，正式任务也在同一时刻开始运行（04:01:58，排队约 5 小时）。为什么那一刻队列动了不清楚。登记表 5573b7f。
   - **正式任务跑完了**（11-23 04:01:58 开始，最后一个运行 10:05:57 跑完，10:10 查到 COMPLETE；按登记的版本，没有改动）：
     - 19 个运行第一次就全部成功：没有技术失败，不用重跑，也没有「未跑」。Kaggle 实际跑的任务源码和登记的启动脚本里嵌的逐字节一致。
     - 额度：10:10 时接口显示已用 22,203.9 秒，超过它报的 21,600 秒，会话没有被停，所以那个 6 小时不是正在跑的会话的硬上限。
     - 缓存核对（前 8 条评论，计划不设门槛，照记）：18 个 fp16、nf4 运行三种算法最多差 0.249，标签一个没变；int8 运行最多差 10.54，224 个标签里翻了 2 个。这个运行正常跑完，不算技术失败。
     - 运行文件在 `data/goemotions/t66/runs/`，校验值和看结果前的说明已登记、已推（8b58e76）。
   - **一次性分析**（11-23 10:15–10:21，`--final` 只跑了这一次）：K1、K2、K3、K4 全部成立。结果在 `artifacts/t66_criterion.{md,json}`，校验值已登记、已推（93505e7）。
     - K1：6 次版本升级都超过重跑噪声，量化和改述提示词也都超过（照报，不进判定）。
     - K2：进入判定的 11 个换法里有 10 个 share_c > share_d，share_c 中位数 0.957。例外是 U6（SmolLM2-1.7B → SmolLM3-3B），主要变的是辨别力。
     - K3：安慰剂下 11 个都受控（0.026–0.048，门槛 0.0808）。植入变化时，门槛对齐的相对误差 11 个都低于按比例换算，但有几个只低一点；版本升级的相对误差多数在 1 以上，检出率也不比回归桥接高。
     - K4：ρ 的中位数 0.426。
     - Q1 用的是 int8 运行，要带上面那条缓存核对的说明。
   - **改稿**（11-23 用户同意先做）：按计划第五节改了 `latex/main.tex` 和 `latex/references.bib`，**等用户审，没推**。
     - 题目改成 *When the Ruler Changes: LLM Annotator Switches Move the Decision Criterion and Manufacture Spurious Change*。
     - 摘要和引言改成四条贡献；方法一节加了「判定门槛与辨别力」和「门槛对齐」两段；新的第 5 节「Switches move the decision criterion」放 T66 的 K1、K2 和表 2；桥接一节加了门槛对齐（K3）、投票（K4）和 T67 的一句话；相关工作加了 2026 年的版本漂移和信号检测论文献（13 条新文献，元数据对过 arXiv 或 DOI）；局限性加了「机制检验比换尺子的证据窄」一段。
     - 附录新增：同文本换尺子的大表（原表 2 挪过来）、审计算法（挪到检查清单那一节）、命题与证明、T66 运行细节、T67。
     - 为了压回 8 页，第 4、6 节、数据、相关工作和讨论都精简过。正文正好 8 页，局限性从第 9 页开始，全文 21 页。
   - **T67**（11-23，按旧尺子的不确定程度抽桥接样本，只用 T66 的运行，CPU）：计划 `artifacts/t67_band_bridge_plan.md`、脚本 `scripts/t67_band_bridge.py` 11:31 登记（d3842f6），`--final` 只跑了一次（11:31–11:39），结果 `artifacts/t67_band_bridge.{md,json}` 已登记（bd79def）。
     - L1 成立：两种估计在安慰剂里都受控。
     - L2 不成立：同样预算下桥接误差只降了约 6%（中位数比值 0.938，登记的门槛是 0.8）。
     - L3 不成立：band 抽 10% 的误差是均匀抽 30% 的 1.6–2.0 倍。
     - 原因：两把尺子不一致的地方只有 24–50% 落在旧尺子最拿不准的那五分之一评论里。按计划写进附录。
   - **T68**（11-23，在第二个数据集上重复 T66）：Measuring Hate Speech（Hugging Face，CC-BY-4.0），28 个目标人群，样本 1 万条，6 次升级 + 2 次重跑，共 13 次运行，在 Kaggle 上跑。计划 `artifacts/t68_mhs_plan.md`，登记 b4a25f3。12:18 推到 Kaggle（`artifex-t68-study`），12:21 开始运行，预计 4–5 小时。
     - 跑完后：取回 `t68/*.npz`、`*.json`、`manifest.json`，用 scratchpad 里的 `ingest_t66.py` 核对（把 T66 换成 T68 的路径），放进 `data/mhs/t68/runs/`，登记；写看结果前的说明；`python scripts/t68_criterion.py --final` 只跑一次。
   - **T69**（11-23，托管模型 GLM-4.7-Flash → GLM-5.3-Flash 读 GoEmotions）：T66 样本的前 5,000 条，三个运行，在云端会话里调智谱接口。用户的智谱密钥存成环境的网络密钥，由代理带上。计划 `artifacts/t69_glm_plan.md`，登记 19afa87。12:28 开始跑。
     - 脚本可以中断后接着跑：`python scripts/t69_glm_runner.py --label <运行> --model <模型>`。
     - 免费的 GLM-4.7 高峰期限流严重，可能要跑很久。
     - 跑完后：登记运行文件 `data/goemotions/t69/runs/ge69_*.jsonl`（`_raw/` 不进库）；写看结果前的说明；`python scripts/t69_glm.py --final` 只跑一次。
   - **Kaggle 额度**：接口报的 6 小时不卡新会话。11-23 用量已到 22,204 秒，T68 照样马上启动，用户账号页面上的 30 小时才是准的。
   - **调研**：11-23 读了 2026 年相近工作的原文摘要，记录在 `drafts/research_2026-11-23.md`（已推）。ACL 2027 的 ARR 截稿是 2027-01-04（搜索结果转述官网，本环境打不开 aclweb.org）。
   - 以后在 Kaggle 上重跑、额度又紧时：可以让任务到点就不再开新运行、把没跑完的停掉、照常写 manifest（先登记再推）。
   - **Kaggle 访问**：用 kagglesdk，网络代理替请求加上用户的令牌（环境 ARTIFEX 里的网络密钥）。辅助脚本在会话的 scratchpad 里（`kaggle_tool.py`：push、status、output、quota），会话结束就没了，需要时照 kagglesdk 重写。配额接口报 GPU 每周 6 小时，用户账号页面显示 30 小时，以页面为准。Kaggle 把脚本包成笔记本执行，拿不到 `__file__`，所以用启动脚本那两层。
   - **模型下载**：本机走 Hugging Face 会被转到 `us.aws.cdn.hf.co` 和 `cas-server.xethub.hf.co`，这两个不在允许列表里；Kaggle 上直接下。

1. **和吕老师商量**：投稿赛道和时间。ACL 2027 的 ARR 截稿 2027-01-04（官网核对过）。2026 年 10 月起的新规：投稿要有一位合格的「服务贡献者」担保并审 5 篇稿，才保证送审；所有作者要有带 ORCID 的 OpenReview 账号（详见 `drafts/research_2026-11-23.md` 第五节）。要尽早定谁当贡献者。作者栏用户 11-04 定了：先写「保留」。11-04 时吕老师还没看过任何一版，用户准备把 `latex/main.pdf` 发给他。他的意见回来以后两版（v3 和会议版）一起改。
2. **定了会议以后、投稿前**：
   - `latex/main.tex` 的 `[preprint]` 换回 `[review]`：匿名、加行号，作者栏自动去掉；
   - 照那个会当期的征稿要求核对页数（现在正文 8 页）、摘要字数（现在 200 词）、局限性和伦理两节、ARR 的 Responsible NLP checklist；
   - 定作者名单；要不要附匿名的代码和数据链接，跟吕老师商量。
3. **可选**：
   - 附录里三张图（fig7、fig5、fig6）缩到双栏整页宽以后字只有 5pt 左右，可以像图 1 一样加双栏版（只改排版，改脚本先登记）。
   - 多模型大研究（8–10 个开源家族，加「小组里每次只换一个成员」的设计）：留给期刊版。
   - 开源小工具（桥接估计、该重抽多少）：等竞赛评审（T28）结束才能公开。

## 环境

- 用户本机（Windows）：后端 Python 是 `C:/Users/asd/Desktop/ARTIFEX/backend/.venv/Scripts/python.exe`（worktree 里没有 `../backend/.venv`），带 torch 的是 `D:/interview-assistant/.venv/Scripts/python.exe`；没有 TeX。
- 在 `paper/` 下运行脚本。分析脚本要 numpy、scipy、pandas、pyarrow；画图要 matplotlib；导出 Word 要 python-docx。
- 云端没有后端的虚拟环境。11-03 在 scratchpad 建了一个，会话结束就没了，重建要装两组包：
  - 运行脚本自检用的（版本同 T55）：`pydantic-ai-slim[openai]==2.9.0 openai==2.45.0 pydantic==2.13.4 httpx==0.28.1`；
  - 分析用的：`numpy scipy pandas pyarrow matplotlib python-docx scikit-learn pyyaml markitdown==0.1.6 pypdfium2 pydantic-settings langgraph loguru sqlalchemy`（后面几个只是让后端模块能导入）。
- 云端会话连不上 modelscope.cn；魔搭上的运行都由用户操作。
- 11-04 17:00 的云端会话：网络是默认策略（见待办 0）。系统自带的 `python3`（3.13）有 numpy 和 python-docx，没有 scipy；`soffice` 有；TeX 照下面那条 apt 重装了一次，约 5 分钟。
- 云端连不到用户的 Windows 电脑：Remote Control 列表里的文件夹不对云端开放，可能要更新 Claude 应用。
- `--pdf` 导出用的是 Word，只能在用户的 Windows 机器上跑；云端只导出 docx，再用 LibreOffice 转 PDF（`soffice --headless --convert-to pdf`）。
- 云端没有 TeX，11-04 用 apt 装过（会话结束就没了，约 5 分钟）：`texlive-latex-base texlive-latex-recommended texlive-latex-extra texlive-fonts-recommended texlive-bibtex-extra latexmk lmodern`，作者栏的中文还要 `latex-cjk-chinese latex-cjk-chinese-arphic-gbsn00lp`。没装 `texlive-fonts-extra`，所以模板里的 inconsolata 字体会跳过（`main.tex` 里有判断），对页数几乎没有影响；Overleaf 上有这个字体。
- 用户本机推送要绕开代理：`env -u HTTPS_PROXY -u HTTP_PROXY -u https_proxy -u http_proxy -u ALL_PROXY -u all_proxy git -c http.proxy= -c https.proxy= push origin paper/workspace`。云端直接 `git push origin paper/workspace`。
