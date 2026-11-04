# 论文工作交接（2026-11-03 22:19 更新；上一版 16:20）

接手的会话（Claude 云端或换号）先读完这一页再动手。个人筹备文档（11 号事实、17 号蓝图、18 号状态、19 号审稿意见）只在用户本机，不进仓库；需要的规矩、状态和待办都抄在这里。总索引见 `README.md`。

## 怎么开始（给用户）

在 claude.ai/code 选仓库 `ARTIFAXForge/ARTIFEX`、分支 `paper/workspace`，第一句发：「先读 paper/HANDOFF.md，按里面的规矩接着做待办」。

## 规矩（用户定的，必须照做）

- **语言**：回复用简体中文；代码、命令、路径照原样。
- **署名**：提交信息、PR、任何交付物都不加 Co-Authored-By、Generated with 之类的署名。这是用户对所有项目的要求，优先于工具的默认设置。
- **分支**：只在 `paper/workspace` 上工作，绝不合并到 main。提交时只加明确的路径，不用 `git add -A`。
- **推送**：
  - 代码直接推。
  - 新写或改过的文档（草稿、报告、说明、提示词）先给用户审，再推。
  - 永远不推：个人筹备文档、`docs/` 下的全队文档、标注细则和会前练习等标注文档、`deploy/`、`scripts/t5_progress_dashboard.py`、`artifacts/t17_annotator_speed.json`、原始回复日志（`_raw`）、语料、`model_runs`、t33 文档池数据。
- **先定后跑（预注册）**：
  - 每项检验先写计划，把计划、脚本、启动文件的 SHA-256 和一段说明追加到 `data/t33/plan_sha256.txt`（只追加，不改旧行），然后才跑。
  - 数据齐了先写「看结果前的说明」，再用 `--final` 只分析一次，最后登记结果文件的校验值。
  - 已经看过的分析（到 T61 为止全部）**不要再跑 `--final`**。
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

- **实验全部做完**（到 T61），结果都在 `artifacts/`，计划在同名的 `*_plan.md`。11-03 的四项：
  - T57 等级补定义：L1 ❌，L2 ✅，L3 ❌。
  - T58 流程升级：P1 ✅，20/44。
  - T59（魔搭 A，GoEmotions）：A1、A2、A3 都 ✅。28 类里 26 类显著，重跑 0/28；直接比较每次分割都报假变化，桥接 ≤ 6.0%；ρ = 0.64。
  - T60（魔搭 B，英文补定义）：D1 ✅，D2 ❌，D3 ✅。
  - T61（魔搭 C，Qwen3.5-9B）：预计 17.6 小时，超过 12 小时上限，按计划停在试跑。
- **11-03 晚上开跑魔搭第二批（四组，用户在两个号上跑；结果 zip 全部跑完后一起给）**：
  - C2：T61 改动 1，Qwen3.5-9B 的正式运行。试跑估计的 17.6 小时是被一份写了 12,390 个 token 的岗位拖出来的，实际约 7–9 小时。号 1。
  - D：T62，量化（Qwen3-8B bf16 → 官方 AWQ 4 位）。号 2。
  - E：T63，GoEmotions 补定义（9 个人最说不准的类别写区分规则）。号 2，D 之后。
  - F：T64，GoEmotions 要求引用原文。号 2，E 之后。
  - 上传包：`t62_bundle.zip`（C2、D、E，用 `scripts/t62_modelscope.py --make-bundle` 生成）和 `t64_bundle.zip`（F，用 `scripts/t64_modelscope.py --make-bundle` 生成）。
  - 现在用的是 1.1.0（22:49）：魔搭默认源上 quack-kernels 0.6.5 的安装包坏了，官方 PyPI 又读超时，所以随包带上核对过的官方安装包，默认源不行就依次换清华、腾讯镜像。
  - 重新打包要联网下载这个安装包，或者用环境变量 `T62_WHEEL_CACHE` 指向已经下好的目录。
  - 用户在魔搭上用的是改了名字的副本：`t62_bundle_v11.zip` + `run_t62_v11.sh`、`t64_bundle_v11.zip` + `run_t64_v11.sh`（与 1.1.0 逐字节相同，解压到 `*_bundle_v11/`，22:52 登记）。
  - 魔搭在网页笔记本里一小时没有代码在运行就关机，后台在跑也照关。所以 C2 改用保活笔记本 `run_C2.ipynb`（11-04 10:24 登记）启动：它在后台启动 C2，再每分钟打印一行进度。以后长时间的运行都这样启动，别只从终端放后台。
- **登记表**：最后四条依次是：
  - T61 改动 1、T62、T63 的计划和运行脚本（17:26）；
  - T64 的计划和运行脚本（22:09）；
  - 四组的分析脚本（22:19）；
  - 都在任何结果出来以前。
- **初稿**：
  - `drafts/draft_v2_acl.md`：会议版初稿，按两份外部审稿意见重写。用户还没审。
  - 干净版 `drafts/draft_v2_acl_clean.{pdf,docx}`。
  - `drafts/draft_v1_reframed.md`：长版底稿，细节数字都在这里。
- **结果数据**：主运行文件和记录已推送（`data/t8`、`data/english/runs`、`data/goemotions`），原始回复日志只在用户本机。

## 待办（按顺序）

0. **收到四个结果 zip 以后**（这次想过、试过、定下的东西全在 `drafts/ideas_2026-11-03.md`，先读它）：
   0. 导入之前，先把「换尺子轻重」图的画法写成一页计划登记（只描述；口径见那份文档第四节④），这样新加的几档也算事先说定。
   1. 导入：C2、D、E 用 `python scripts/t62_modelscope.py --import-results <zip>`，F 用 `python scripts/t64_modelscope.py --import-results <zip>`。只看打印的文件数。
   2. 写「看结果前的说明」登记，带四个 zip 的 sha256 和大小。
   3. 各跑一次 `--final`：
      - `scripts/t62_quantization.py`
      - `scripts/t63_goemotions_definition.py`
      - `scripts/t64_goemotions_evidence.py`
      - C2（探索性）：`t47_english_pairs.py --pair qwen35`、`t49_english_e3.py --pair qwen35`、`t48_english_e1.py --pair qwen35`
   4. 登记结果文件的校验值。
   5. 按各计划第五节写进初稿：表 1、表 2、§5、局限。
   - C2 若停在 20 小时上限（state.json 的 stopped），不分析，局限里照写。
1. **等用户审 v2 初稿**，重点是题目、摘要、三条贡献和表 1。按意见改。审稿时请用户特别看：
   - 摘要和贡献 1 说「每次换尺子都……」太满：蒸馏模型那一对在测试集上是 0/36，文档池上 400、1,000 份时也受控。
   - 外部 AI 的第二份意见已经逐条回应过，结论记在 11-03 晚上的会话里，要点在第 1b 条。
1b. **写作上要加的（用户已同意，等结果回来一起改）**：
   - 第 2 节加一个小命题：逐条一致率看的是「两边翻转次数之和」，出现率的变化看的是「之差」。所以准确率、κ、和旧模型的一致率都看不见趋势被带偏。
     - 双向分离的例子：GLM-5.3 重跑 Jaccard 0.41 但 0 个技能变；蒸馏 4B 与老师 Jaccard 0.52，规模上 28/200；两代 Qwen F1 相同，26/28 变。
     - 要引用类别占比估计（quantification learning）的文献，别说成新发明。
   - 「只有一位标注员」：GoEmotions 同一批评论上换一位人工标注员也会造出变化（12 对里 10 对至少 2 类显著，合计 73；换模型 148；重跑 0）。大模型流程等于一位标注员标全部。
     - 这是 11-03 晚上的事后探索，写进论文要标为事后描述。脚本是 `scripts/x01_goemotions_explore.py`（只打印，不写结果文件）。
   - §5 改成「三种分歧、三种补救」：算不算 → 定义；叫什么 → 固定词表；要推断 → 要求引用原文。是否成立看 T63、T64。
   - 一张「换尺子轻重」图：重跑 < 量化 < 改提示词 < 版本升级 < 换厂商，「换一位人工标注员」作参照。数据大部分已有。
   - 结构：§7 并进 §4；§4.3 第二段、§6 的 Alternatives 挪附录；§5 关于软技能和技术技能的那段压短。
   - 相关工作补三块，用之前逐条核实：类别占比估计、模型升级时的逐条回退（negative flips / backward compatibility）、检测 API 是否换了模型（model equality testing）。
2. **核实新加的五条参考文献**：Benjamini & Hochberg 1995、Demszky 等 2020（GoEmotions）、Kwon 等 2023（vLLM）、Qwen2.5 技术报告（arXiv:2412.15115）、Qwen3 技术报告（arXiv:2505.09388）。只信原始页面。
3. **重画图 1**：用 `scripts/s5e_figure_category_shifts.py`，加上英文补定义臂（T60）的两行。数字在 `artifacts/t60_english_definition.json`。
4. **附录 A 的登记时间线表**：从 `data/t33/plan_sha256.txt` 整理每项的计划登记时间、运行时间和分析时间。
5. **换 ACL LaTeX 模板**：长文正文 8 页，Limitations 不计页。数页数；超了就把 §4.3 第二段或 §7 挪进附录。
6. **修导出脚本**：`scripts/export_draft_docx.py` 只认数字图号，附录的图 F1、F2 没嵌进去。
7. **要用户定的**：
   - 投稿赛道和时间：和吕老师商量后定。19 号文档建议计算社会科学或资源与评估方向；备选 TACL、IPM。
   - 作者栏：最后处理。
8. **可选**：
   - 魔搭 D 已在 11-03 晚上登记开跑（T62），见上面。
   - 多模型大研究（8–10 个开源家族，加「小组里每次只换一个成员」的设计）：留给期刊版。
   - 开源小工具（桥接估计、该重抽多少）：等竞赛评审（T28）结束才能公开。

## 环境

- 在 `paper/` 下运行脚本。分析脚本要 numpy、scipy、pandas、pyarrow；画图要 matplotlib；导出 Word 要 python-docx。
- 云端没有后端的虚拟环境。11-03 在 scratchpad 建了一个，会话结束就没了，重建要装两组包：
  - 运行脚本自检用的（版本同 T55）：`pydantic-ai-slim[openai]==2.9.0 openai==2.45.0 pydantic==2.13.4 httpx==0.28.1`；
  - 分析用的：`numpy scipy pandas pyarrow matplotlib python-docx scikit-learn pyyaml markitdown==0.1.6 pypdfium2 pydantic-settings langgraph loguru sqlalchemy`（后面几个只是让后端模块能导入）。
- 云端会话连不上 modelscope.cn；魔搭上的运行都由用户操作。
- 云端连不到用户的 Windows 电脑：Remote Control 列表里的文件夹不对云端开放，可能要更新 Claude 应用。
- `--pdf` 导出用的是 Word，只能在用户的 Windows 机器上跑；云端只导出 docx，或者用 LibreOffice 转 PDF。
- 用户本机推送要绕开代理：`env -u HTTPS_PROXY -u HTTP_PROXY -u https_proxy -u http_proxy -u ALL_PROXY -u all_proxy git -c http.proxy= -c https.proxy= push origin paper/workspace`。云端直接 `git push origin paper/workspace`。
