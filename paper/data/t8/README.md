# T8 运行说明（同文多次抽取）

> 工具已备好并通过离线自检。真跑需要 API 预算，由负责 T8 的同学执行。
> **所有输出都在本目录（`paper/data/t8/`）。**

## 一、设计

T8 直接用 **T5 的 300 条 JD**（`T8_docs.jsonl`，清洗输入取自语料，已核实全部通过当前代码的清洗校验）。
同一批 JD 上会同时有：两个模型的抽取、同一模型的重跑、可选的补定义 prompt、以及 T5 的盲标人工答案——
分歧是谁漏抽、谁多抽，可以直接对到人工答案上，T29 的人工分类大部分可以省掉。

| 运行 | 模型 | prompt | 条数 | 用途 | token（估） |
|---|---|---|---:|---|---:|
| **A1** | 模型 A | 默认（1.3.3） | 300 | 基准 | 2.3 M |
| **B1** | 模型 B | 默认 | 300 | A1 vs B1 = **跨模型** | 2.3 M |
| **A2** | 模型 A | 默认 | 100（子集） | A1 vs A2 = **同模型重跑** | 0.8 M |
| A1op（可选） | 模型 A | 补定义 | 100（子集） | 换 prompt 的效果 | 0.8 M |
| B1op（可选） | 模型 B | 补定义 | 100（子集） | A1op vs B1op = **补定义能否降低跨模型分歧** | 0.8 M |

必做三次合计约 **5.3 M token**；加上两次可选约 6.9 M。单条按语料实测中位 7,623 token 估。

- 模型 A / B：沿用回放用过的 Qwen3.5-35B-A3B 与 stealth/ox-alpha；若其中之一已不可用，换**同一量级**的模型并在论文里写明。**不要用 0.8B。**
- 补定义 prompt = 仓库默认 prompt + `prompts/operationalized_addendum.md`（等级的年限规则、技能粒度规则，与 T5 标注规程一致）。
  注意文献发现「补定义未必有效」（`artifacts/literature_review.md` §2.8），所以这是检验，不预设结果。

## 二、步骤

在 `paper/` 目录下运行（Python 用后端的虚拟环境；用 git worktree 检出本分支时，指向主检出里的那份）：

```bash
PY=../backend/.venv/Scripts/python.exe
```

**1. 离线自检**（不调用 API，几秒钟）

```bash
PYTHONIOENCODING=utf-8 $PY scripts/t8_run_extraction.py --self-test
```

**2. 预演**：确认模型名、temperature=0、prompt 版本 1.3.3（不调用 API）

```bash
PYTHONIOENCODING=utf-8 $PY scripts/t8_run_extraction.py --dry-run --label A1 --profile <模型A的配置名>
```

`--profile` 是本机 LLM 配置（后端 `.env` 指向的那份 git-ignored JSON）里的配置名。脚本不读取、不打印任何密钥。
后端 `.env` 的位置默认取 `paper/local_paths.json` 的 `backend_env`，没填则用 `<仓库>/backend/.env`；也可以用 `--env-file` 指定。

**3. 先跑 3 条看结果**

```bash
PYTHONIOENCODING=utf-8 $PY scripts/t8_run_extraction.py --label A1 --profile <模型A> --limit 3
```

检查 `runs/A1.jsonl` 三条都成功、内容正常，再继续（同一个 label 会自动续跑，不会重复花钱）。

**4. 正式运行**

```bash
PYTHONIOENCODING=utf-8 $PY scripts/t8_run_extraction.py --label A1 --profile <模型A>
PYTHONIOENCODING=utf-8 $PY scripts/t8_run_extraction.py --label B1 --profile <模型B>
PYTHONIOENCODING=utf-8 $PY scripts/t8_run_extraction.py --label A2 --profile <模型A> --subset within
# 可选：
PYTHONIOENCODING=utf-8 $PY scripts/t8_run_extraction.py --label A1op --profile <模型A> --subset within --prompt-variant operationalized
PYTHONIOENCODING=utf-8 $PY scripts/t8_run_extraction.py --label B1op --profile <模型B> --subset within --prompt-variant operationalized
```

中断了直接重跑同一条命令即可续跑。失败的条目会记为 `failed`，重跑时会再试。

**5. 分析**

```bash
PYTHONIOENCODING=utf-8 <装了 torch 的 Python> scripts/t8_analyze.py --semantic
```

`--semantic`（bge-m3 语义匹配）需要 torch 和 transformers，后端虚拟环境里没有，要用另一个装了这些包的 Python；
模型位置读 `local_paths.json` 的 `bge_m3_hub`。不加 `--semantic` 时用 `$PY` 即可。

产出 `artifacts/t8_results.{md,json}`：跨模型 / 同模型 / 补定义三组 Jaccard、等级与领域一致率、等级分歧按年限分档、按行业分层、
「跨模型 − 同模型」的配对差、反推的漏抽率不对称度（对照第 6 章的临界阈值）。

## 三、自动把关

- **同一个 label 配置变了会拒绝续跑**（模型、prompt、temperature、JD 清单任一不同），防止把两种配置混进一个文件
- **分析时检查成对运行的一致性**：跨模型只允许模型不同；换 prompt 只允许 prompt 不同；同模型重跑什么都不许不同。
  不一致直接报错退出——配置不一致的比较没有意义
- 每次运行的完整配置指纹写在 `runs/<label>.meta.json`（模型、端点、temperature、prompt 版本与哈希、schema 与抽取器版本、JD 清单哈希）

## 四、T5 标完之后

各次运行的结果可以直接拿去和 T5 的盲标答案比（`scripts/t17_eval_t5.py`），得到每个模型的漏抽率、多抽率，
以及「两个模型的分歧里，谁对谁错」。
