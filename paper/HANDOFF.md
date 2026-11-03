# 论文工作交接（2026-11-03 09:20）

换号或换机器接着做时先看这一页。总索引见 `README.md`；个人筹备文档（11 号事实、17 号蓝图、18 号状态、19 号审稿意见）在本机 `桌面/论文与申请/论文筹备/`，不进仓库。

## 规矩

- **先定后跑**：每项检验先写计划，把计划、脚本、启动文件的 SHA-256 和说明追加到 `data/t33/plan_sha256.txt`（只追加不改），然后才跑；数据齐了先写「看结果前的说明」，再用 `--final` 只分析一次，最后登记结果的校验值。时间先看钟再写，不要估。
- **每条最多两次机会**：分析脚本只认前两次尝试里的成功。
- **推送**：
  - 代码直接推（`paper/workspace` 分支，绝不合并到 main）。
  - 文档等用户看过再推；11-03 用户要求把之后要用的计划、结果、图、草稿和数据都推上来。
  - 提交信息不加任何协作者或生成工具的署名。
- **密钥**：只在运行时粘贴进终端，不写盘、不进聊天。

## 正在等的：魔搭三组（用户自己操作）

- **上传文件**：在本机 `桌面/论文与申请/魔搭上传/T59-T61/`，含操作说明；也可以用 `python scripts/t59_modelscope.py --make-bundle <目录>` 重新生成。
- **三组**：
  - A（T59）：GoEmotions 英文情绪多标签，Qwen2.5-7B → Qwen3-8B。
  - B（T60）：英文补定义臂。
  - C（T61）：Qwen3.5-9B 探索组，只进附录。
- **结果包**：用户下载到 `data/modelscope_inbox/`。之后：
  1. `python scripts/t59_modelscope.py --import-results data/modelscope_inbox/t59_<组>_results.zip`
  2. 写看结果前的说明（核对脚本校验值没变），只看一次：
     - A：`python scripts/t59_goemotions.py --final`
     - B：`python scripts/t60_english_definition.py --final`
     - C：`python scripts/t47_english_pairs.py --pair qwen35 --data all --final`；`python scripts/t49_english_e3.py --pair qwen35 --data nyc --final`（uj 同理）；E1 用 `t48 --pair qwen35`（`--strings`，再用装了 torch 的 Python 跑 `--embed`，最后 `--final`）
  3. 登记结果的校验值，按各计划第五节事先说定的读法写进文档和草稿。
- 后端 Python：`桌面/ARTIFEX/backend/.venv/Scripts/python.exe`（在 `paper/` 下跑）。

## 之后的大事

- **ACL 会议版重写**（压 8 页、方法前置、登记结果总表分主次、建议改成讨论、换尺子审计流程、题目去掉技能绑定）：清单在 19 号文档第三节。等魔搭 A、B 的结果出来后一次写完。
- **魔搭 D**（量化也算换尺子：Qwen3-8B bf16 → 4 位）：之后再做，要先写计划。
- **作者栏**：最后处理（用户定）。
- **干净版初稿**：`python scripts/export_draft_docx.py drafts/draft_v1_reframed.md drafts/<名字>.docx --date "<日期>" --pdf`，要用装了 python-docx 和 pywin32 的 Python（本机是 `D:/interview-assistant/.venv`）。

## 11-03 完成的

- **T57 等级补定义臂**：L1 ❌（等级分布差距 0.275 → 0.215，不显著），L2 ✅（κ 0.42 → 0.54），L3 ❌（只有 GLM-5.3 照规则判）。
- **T58 流程升级臂**：P1 ✅，模型不变、流程换成现行版，44 个技能里 20 个显著，重跑 0/30。
- **结果**：都在 `artifacts/`；草稿 `drafts/draft_v1_reframed.md`，干净版 `drafts/draft_v1_clean_v2.pdf`。
