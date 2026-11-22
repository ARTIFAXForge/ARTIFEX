# 论文工作交接（2026-11-22 20:42 更新；上一版 11-04 17:37）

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
  - 已经看过的分析（到 T65 为止全部，含 `t48 --pair qwen35`）**不要再跑 `--final`**。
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

0. **T66**：写计划给用户审、核对能下的模型、准备第二个数据集、改出能读每个类别概率的运行脚本，在 Kaggle 上跑。预注册照旧：计划、脚本先登记再跑。

1. **和吕老师商量**：投稿赛道和时间。作者栏用户 11-04 定了：先写「保留」。11-04 时吕老师还没看过任何一版，用户准备把 `latex/main.pdf` 发给他。他的意见回来以后两版（v3 和会议版）一起改。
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
