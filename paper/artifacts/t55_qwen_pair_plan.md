# T55 · 开源权重升级：Qwen 新旧两代（预先登记）

写定：2026-10-31 13:20（台湾时间）。写定时还没有任何 Qwen 模型读过英文三份数据，魔搭 Notebook 还没开过机。已经看过的结果：GLM 一对在 SkillSpan 上的 E1、E2，在 NYC Jobs 上的 E2′、E3（10-30、10-31）。USAJOBS 的 GLM 一对还没跑完，也没分析。T43 第二节原本就写了「之后若有显卡，再加本地开源模型的版本对（如 Qwen2.5 → Qwen3），另写改动」，这份计划就是那个改动（T43 改动 8 指向这里）。设计照搬 GLM 英文一对的检验，不另选口径。

## 一、问什么

第三种换尺子：研究者自己下载的开源模型出了新一代，换了上去。权重固定，谁都能复现，不存在「接口背后悄悄变了」这种可能（对照 U2 同名漂移）。要回答三件事：

1. 同一批英文岗位上，换代造出的假变化是否超出同一个模型重跑的噪声。
2. 假变化是否集中在软技能（E-H8c）。
3. 桥接是否同样管用（E3）。

## 二、尺子

- **旧**：`Qwen/Qwen3-8B`（2025-04）。**新**：`Qwen/Qwen3.5-9B`（2026-03）。都从魔搭上 Qwen 官方的仓库下载，bf16 原版权重，不量化。每个文件的大小和 sha256 写在 `scripts/t55_qwen_pair.py` 里（10-31 13:15 取自魔搭接口），下载后逐个核对，对不上就停。
- **为什么是这一对**：一张 24 GB 的卡、不量化，能放下的同一家官方开源模型里，这是最近的一次换代。千问 3.6、3.8 两代的官方开源权重只有 27B 及以上（bf16 超过 50 GB，FP8 版也要 27 GB），放不下（10-31 在魔搭上核对过）。
- **备选的一对**：`Qwen/Qwen2.5-7B-Instruct`（2024-09）→ `Qwen/Qwen3-8B`，也就是 10-29 的原提议。事先定好，只在第三节的可行性检查不过时用。

## 三、怎么跑

- **平台**：魔搭 Notebook 的免费 GPU 实例（阿里云 PAI-DSW，24 GB 显存）。两个模型和重跑都在同一种卡、同一套软件上跑。第一次开机记下显卡型号和两个 Python 环境的全部包版本，以后每次开机都核对，不同就停。驱动版本不同只记下，不停。
- **推理框架**：vLLM 0.32.0（2026-10-18 的正式版），用它的 OpenAI 兼容接口，只在实例内部（127.0.0.1）访问。设置如下：
  - bf16，`--max-model-len 12288`，`--gpu-memory-utilization 0.90`，`--seed 0`。
  - `--generation-config vllm`：不用模型仓库里的采样默认值。这样温度 0 就是纯贪心，不加重复惩罚。
  - 这一版 vLLM 有开关时，关掉前缀缓存；Qwen3.5-9B 只加载语言模型（`--language-model-only`）。
  - 工具调用的解析器按各自模型卡：Qwen3-8B 和 Qwen2.5 用 `hermes`，Qwen3.5-9B 用 `qwen3_coder`。
  - 如果因为显存不够起不来，所有模型都改用 `--max-model-len 8192`。这一条在任何抽取之前决定，并记录下来。
- **请求**：与 GLM 英文各轮相同，直接用 `scripts/t43_english.py` 的 agent：
  - 英文提示 v1（sha256 0001ac0f…）；输出是技能名加原文证据，走工具 final_result，$defs 展开、不带 title、不加 strict、tool_choice auto；校验失败重试 2 次；温度 0；不设 max_tokens。
  - 只换三处：地址（实例内的 vLLM）、模型名、extra_body。extra_body 是 `{"chat_template_kwargs": {"enable_thinking": false}}`，即关思考，同 GLM-4.7。Qwen2.5 没有思考模式，它的模板不读这一项。
  - 自检逐字核对过：除这三处外，请求体与 GLM-4.7 的相同。客户端用与本机相同的 pydantic-ai 2.9.0、openai 2.45.0。
  - 同时发 16 条（只改同时发几条）。超时 1800 秒（只影响等多久）。
- **岗位**：英文三份，全部读：SkillSpan 263 份（b413deff…）、NYC Jobs 1,315 份（cbee83ff…）、USAJOBS 1,000 份（39915db4…）。只上传这三份公开数据和代码，中文语料和任何 key 都不上传。
- **运行**：
  - 新模型读三份：`{ss,nyc,uj}_qwen35_9b_r1`。旧模型读三份：`{ss,nyc,uj}_qwen3_8b_r1`。
  - 重跑参照：新模型把 NYC 再读一遍，`nyc_qwen35_9b_r2`。
  - 用备选的一对时，旧模型读 `{ss,nyc,uj}_qwen25_7b_r1`，重跑参照改为 `nyc_qwen3_8b_r2`。
- **顺序**：先新模型（试跑、三份和重跑的第一遍、失败的第二次机会），再旧模型。
- **试跑与可行性**：每个模型在正式运行前试跑一次，把 NYC 前 32 份读两遍（`pilot_<模型>_a`、`_b`）。
  - 可行的条件：第一遍至少 29/32 份通过格式检查，并且按试跑的速度，这个模型的全部运行预计不超过 12 小时。vLLM 起不来也算不可行，但只限两种原因：显存不够（8192 也不行），或这一版不支持这个模型。别的原因起不来算环境问题，修好再跑。
  - Qwen3.5-9B 不可行，就改用备选的一对；Qwen3-8B 不可行，Qwen 这一对就不做，如实记下。
  - 试跑只看成功份数、速度、两遍逐字相同的份数。不算、不看任何技能，也不比较两个模型。试跑结果不进任何分析。
- **失败**：每条最多两次机会（同 T33 改动 10）。出错时的处理照 t43：
  - 格式一直不对：记为这一条失败。
  - 连不上、超时：等一会儿再试，等够了就停下，不记失败。
  - 超出上下文长度（输出太长，重试时放不下）：记为这一条失败（这一条是本机 vLLM 另加的）。
  - 服务还在、只有这一条一直报 5xx（重试 8 次）：记为这一条失败（这一条是本机 vLLM 另加的）。
  - 其余 4xx 是设置问题：整批停下。
  - 两次都失败的不进配对，结果里报条数。
- **中断**：每次开机最长 10 小时，闲置 1 小时也会关机。结果写在持久化的 /mnt/workspace，重新运行就接着跑：已成功的跳过，已试过两次的不再跑。
- **额度**：免费 GPU 36 小时。粗估全部要 5–8 小时（没实测，以试跑为准）。跑完打包，下载回本机 `data/english/runs/`（不进 git）。

## 四、预先登记的检验（只看一次）

分析脚本另写：`t47`、`t49` 加 `--pair qwen`，E1 用 `t48`。用合成数据自检，跑之前把校验值记进 `data/t33/plan_sha256.txt`，等 Qwen 的全部运行（含第二次机会）完成后加 `--final` 只跑一次。技能名和类别同 T43 第三节（英文规范化、`category_en()`）。

- **Q1（主要）：换代造出的假变化超出重跑噪声。** NYC 上 Qwen3-8B 对 Qwen3.5-9B r1，逐技能配对 McNemar 精确检验（任一把尺子出现 ≥ 10 次，BH q = 0.05）。成立的条件：显著比例高于 Qwen3.5-9B r1 对 r2 的显著比例（同一口径，单侧 Fisher 精确检验，p < 0.05）。
- **Q2（主要）：选择性。** 三份数据各做 E2/E2′ 和 E-H8c，规则同 T43 第四节：social、character 都显著，并且两者里较小的差（绝对值）大于 computer、software 里较大的那个。
- **Q3（次要）：桥接。** NYC、USAJOBS 上做 E3a、E3b，规则同 T43 第六节和改动 5。旧 = Qwen3-8B，新 = Qwen3.5-9B（桥接用新模型重抽）。
- **只描述**：SkillSpan 上与专家标注的一致性阶梯（E1，t48 的口径）；各运行的失败条数、格式第一次就通过的比例和 token 数；NYC r1 对 r2 逐字相同的比例；试跑结果。

## 五、怎么解读（事先说定）

- Q2 在至少 2 份数据上成立：写成「开源权重换代也造出集中在软技能的假变化」。只有 1 份成立：写成部分支持。都不成立：如实写这一对没看到。
- Q1 成立：换代造成的差别超出重跑噪声。不成立：如实报告。
- Q3：报告桥接在这一对上是否同样受控、是否更接近参照。
- 这一对是附加的复现。它不改 T43 第四节关于选择性的判定规则（U1b 和 GLM 一对的 E-H8c），也不替换、不重算任何已登记的结果。

## 六、不变的

主研究、T33、T43、T54 都不变。

---
T55 Qwen open-weights upgrade plan (Q1 primary: Qwen3-8B vs Qwen3.5-9B on NYC exceeds the r1-vs-r2 rerun share of BH-significant skills, one-sided Fisher; Q2 primary: E-H8c on SkillSpan, NYC, USAJOBS, ≥ 2 of 3 = supported; Q3 secondary: E3a/E3b on NYC and USAJOBS; fallback pair Qwen2.5-7B-Instruct → Qwen3-8B only if the pre-set feasibility check fails), written 2026-10-31 13:20 +0800 before any Qwen model read any English posting; runner scripts/t55_qwen_pair.py (vLLM 0.32.0, bf16, greedy, thinking off, request identical to the GLM-4.7 English runs except base URL, model name and extra_body).
