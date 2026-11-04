# 论文工作交接（2026-11-04 17:05 更新；上一版 11-04 16:48）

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
    - SkillSpan 的一致性阶梯（`t48 --pair qwen35`）还没跑：要 bge-m3，11-04 17:00 的云端会话也下不了（见待办 0、1）。
  - T65「换尺子轻重」图（`figures/fig_ladder.*`）：
    - 平均偏移（百分点）：重跑 0.03–0.10；量化 1.07（GoEmotions）、0.37（NYC）；改提示词 0.28–1.56；版本升级 1.16–4.43；换厂商 1.14–1.49。
    - 人工标注员两两比较的中位数是 4.29，是事后加的参照，样本小。
- **登记表**：最后几条依次是：
  - 11-04 14:03、14:07：T65 的计划和画图脚本；
  - 15:30：看结果前的说明；
  - 15:33：结果校验值和判定；
  - 15:56–15:59：图 2（fig7）脚本改动、一次崩溃的修复（类别表只在本机，中文重跑参照沿用 11-01 登记的数）、输出校验值和新看到的 Qwen3.5-9B 重跑参照行；
  - 16:12–16:13：换尺子轻重图的双栏版（`--compact`，只读已有数据、不重算）和输出校验值。
- **图**：
  - 图 2（`figures/fig7_category_shifts.*`）已重画：加了 T60 补定义三行、T62 量化（NYC）一行、C2 三行（探索性）和 Qwen3.5-9B 重跑参照一行，共 23 行。
  - 图 1 的双栏版 `figures/fig_ladder_compact.*`：给 LaTeX 用，原来的 `fig_ladder.*` 不动。
- **初稿**：
  - `drafts/draft_v3.md`：长版，用户 11-04 审完。11-04 下午又改了：图 2 图说；表 1 补上漏列的检验（E3b、U2c、U1b/U2b 的 H8a/H8b、H4 分两对、T54 D2/D3、T57 L3、T60 D3），图注改成「每一项有事先判定规则的检验」；附录 A 加了登记时间线表 A1；附录 I 补回 Said & Villaneau (2026)。干净版 `drafts/draft_v3_clean.{pdf,docx,md}` 已按这一版重新导出（PDF 21 页，LibreOffice 转的）；11-04 17:00 改完文献后又导出一次，干净版里只变了文献的 † 和 Xie 等那一条。
  - `latex/main.tex`：会议版，用户 11-04 审完。ACL 官方模板（`acl.sty`、`acl_natbib.bst` 原样从 acl-org/acl-style-files 取来，没改），用 `[preprint]` 选项：作者栏照用户的意思写「保留」（`CJKutf8` 排中文），不出「Anonymous ACL submission」，有页码、没有行号；真投稿时改回 `[review]`。`references.bib` 照抄 v3 的文献表；11-04 17:00 核实了 6 条，还有 4 条标 unverified（见待办 1）。正文 8 页（局限性从第 9 页开始），全文 17 页，17:00 改完文献后重编过，页数没变。比长版删了重复、细节挪进附录；正文的检验表只列主要主张（LaTeX 按出现顺序编号，所以是表 3），次要检验放附录表 5；新加附录 L 放挪出来的细节。在 `latex/` 下编译：`pdflatex main && bibtex main && pdflatex main && pdflatex main`，图从 `../figures/` 读。
  - `drafts/draft_v2.md`：上一版，原样保留。
  - `drafts/draft_v1_reframed.md`：长版底稿，细节数字都在这里。
  - 思路记录：`drafts/ideas_2026-11-03.md`。
- **结果数据**：
  - 主运行文件和记录已推送：`data/t8`、`data/english/runs`、`data/goemotions`，含第二批的 `_t61_C2`、`_t62_D`、`_t62_E`、`_t64_F`。
  - 原始回复日志不进库。
  - 例外：用户在 2bfe7db 把四个结果 zip 直接放到了仓库根目录，zip 里带着 `_raw`。
    - 用户让我自己决定。11-04 已在 331360c 用普通提交把它们从分支上移掉，历史里保留，没有改写历史。
    - 扫过：里面没有密钥，命中的只是公开的 USAJOBS 公告编号。
    - 以后若要公开仓库、想彻底清掉，再用 git filter-repo 加强制推送，先问用户。

## 待办（按顺序）

0. **用户先改网络设置**：11-04 17:00 新开的云端会话仍是默认网络策略（只放行软件包源、GitHub、Google Cloud 存储），`huggingface.co`、`cdn-lfs.huggingface.co`、`cas-bridge.xethub.hf.co`、`download.pytorch.org`、`arxiv.org`、`doi.org`、`link.springer.com`、`openaccess.thecvf.com` 都被挡。之前「放开全部域名」的设置大概没存上，或者改的不是这个会话用的环境。做法：会话标题栏的云端环境菜单 → Edit → Network access 改成 Full，再新开会话。网络策略在会话开始时定，已开的会话改了也不生效。新会话先跑 `local_run_t48_qwen35.md` 第 3 节开头那条 curl，打印 200 再往下做。
1. **补跑 `t48_english_e1.py --pair qwen35`**：探索性，只跑一次，用户 11-04 已同意在云端下载 bge-m3。
   - 做法见 `local_run_t48_qwen35.md`。第 3 节是云端的做法，11-04 17:00 按实际环境重写过：装 CPU 版 torch、只下 bge-m3 的 PyTorch 权重、记下模型版本号、用云端专用的看结果前说明；本机跑照第 1、2 节。
   - 11-04 17:00 的会话只做了不出结果的准备：`--self-test` 通过；`--strings --pair qwen35` 写出 10,413 个字符串（`data/t48/` 不进 git，会话结束就没了，新会话要重写）。没写看结果前的说明，没跑 `--final`，两次机会一次都没用。
   - 结果出来以后写进 v3 和会议版的附录 G，删掉两版局限性里「Its SkillSpan agreement ladder has not been computed yet」那句，再删掉 v3 顶部中文说明里「还没跑」那条；重编 PDF、重导干净版。
2. **核实剩下 4 条参考文献**（标 †，`latex/references.bib` 里是 unverified）：
   - Benjamini & Hochberg 1995：JRSS B 57(1) 289–300，查 doi.org 或出版社页（Wiley/OUP）。线索：doi 可能是 10.1111/j.2517-6161.1995.tb02031.x。
   - Forman 2008：Data Mining and Knowledge Discovery 17(2) 164–206，查 Springer。
   - Esuli 等 2023：Learning to Quantify，Springer 的 The Information Retrieval Series，查 Springer。
   - Yan 等 2021：题目、作者已对 arXiv 2011.09161 原件，只差 CVPR 2021 这个出处，查 CVF 开放论文集。
   只信原始页面（出版社页、doi.org、ACL Anthology、arXiv、OpenReview、CVF）。核实一条，就去掉 v3 正文和文献表里的 †、`latex/references.bib` 里的 unverified 和文件开头注释里的名字，不对就照原始页面改，两版一起改，再重编 PDF、重导干净版。
   - 11-04 17:00 已核实的 6 条：Demszky 等 2020、Kwon 等 2023、Qwen2.5 和 Qwen3 技术报告、Gao 等 2025、Xie 等 2021。核实记录写在 v3 文献表上面的中文说明和 `references.bib` 开头的注释里。
     - arXiv 的四条：网站连不上，读的是 arXiv 自己的 PDF 原件。来源是 arXiv 放在 Google Cloud 上的批量存储（`https://storage.googleapis.com/arxiv-dataset/arxiv/arxiv/pdf/<yymm>/<编号>v<版本>.pdf`，云端能连），PDF 上有 arXiv 的版本戳。Kwon 等的 SOSP '23 看的是第一页的 ACM 版权栏，Gao 等的 ICLR 2025 看的是 v2 的页眉。
     - ACL Anthology 的两条：对的是网站的源数据 `acl-org/acl-anthology` 的 `data/xml/2020.acl.xml`、`2021.acl.xml`（raw.githubusercontent.com 能连）。
     - 改动只有 Xie 等一条：补了「Volume 1: Long Papers」和页码 6589–6602，Lai 的名改成 Y.-A.。其余 5 条的题目、作者、年份、出处都和原件一致。
     - 记号也改了：† 的意思从「v3 新加」改成「还没对原件核实」，所以 Benjamini & Hochberg 也加了 †。
3. **和吕老师商量**：投稿赛道和时间。作者栏用户 11-04 定了：先写「保留」。
4. **可选**：
   - 附录里三张图（fig7、fig5、fig6）缩到双栏整页宽以后字只有 5pt 左右，可以像图 1 一样加双栏版（只改排版，改脚本先登记）。
   - 多模型大研究（8–10 个开源家族，加「小组里每次只换一个成员」的设计）：留给期刊版。
   - 开源小工具（桥接估计、该重抽多少）：等竞赛评审（T28）结束才能公开。

## 环境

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
