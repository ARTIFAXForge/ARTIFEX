# 论文工作交接（2026-11-03 16:20）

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
- **登记表**：最后两条是 T59–T61 的看结果前说明（16:07）和结果（16:08）。
- **初稿**：
  - `drafts/draft_v2_acl.md`：会议版初稿，按两份外部审稿意见重写。用户还没审。
  - 干净版 `drafts/draft_v2_acl_clean.{pdf,docx}`。
  - `drafts/draft_v1_reframed.md`：长版底稿，细节数字都在这里。
- **结果数据**：主运行文件和记录已推送（`data/t8`、`data/english/runs`、`data/goemotions`），原始回复日志只在用户本机。

## 待办（按顺序）

1. **等用户审 v2 初稿**，重点是题目、摘要、三条贡献和表 1。按意见改。
2. **核实新加的五条参考文献**：Benjamini & Hochberg 1995、Demszky 等 2020（GoEmotions）、Kwon 等 2023（vLLM）、Qwen2.5 技术报告（arXiv:2412.15115）、Qwen3 技术报告（arXiv:2505.09388）。只信原始页面。
3. **重画图 1**：用 `scripts/s5e_figure_category_shifts.py`，加上英文补定义臂（T60）的两行。数字在 `artifacts/t60_english_definition.json`。
4. **附录 A 的登记时间线表**：从 `data/t33/plan_sha256.txt` 整理每项的计划登记时间、运行时间和分析时间。
5. **换 ACL LaTeX 模板**：长文正文 8 页，Limitations 不计页。数页数；超了就把 §4.3 第二段或 §7 挪进附录。
6. **修导出脚本**：`scripts/export_draft_docx.py` 只认数字图号，附录的图 F1、F2 没嵌进去。
7. **要用户定的**：
   - 投稿赛道和时间：和吕老师商量后定。19 号文档建议计算社会科学或资源与评估方向；备选 TACL、IPM。
   - 作者栏：最后处理。
8. **可选**：
   - 魔搭 D：量化也算换尺子（Qwen3-8B bf16 → 4 位）。要先写计划、登记，再让用户跑。上传包在用户本机的 `论文与申请/魔搭上传/`，也可以用 `python scripts/t59_modelscope.py --make-bundle <目录>` 重新生成。
   - 开源小工具（桥接估计、该重抽多少）：等竞赛评审（T28）结束才能公开。

## 环境

- 在 `paper/` 下运行脚本。分析脚本要 numpy、scipy、pandas、pyarrow；画图要 matplotlib；导出 Word 要 python-docx。
- `--pdf` 导出用的是 Word，只能在用户的 Windows 机器上跑；云端只导出 docx，或者用 LibreOffice 转 PDF。
- 用户本机推送要绕开代理：`env -u HTTPS_PROXY -u HTTP_PROXY -u https_proxy -u http_proxy -u ALL_PROXY -u all_proxy git -c http.proxy= -c https.proxy= push origin paper/workspace`。云端直接 `git push origin paper/workspace`。
