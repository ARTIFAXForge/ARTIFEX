# 统一 LLM 配置

ARTIFEX 的 LLM 配置有且只有一个事实来源：git-ignore 的
`configs/llm.json`。它保存 provider、模型、字面量 `apiKey`、请求默认值和
人民币价格；`backend/.env` 只把业务场景映射到该文件中的 profile。

```bash
cp configs/llm.example.json configs/llm.json
cp backend/.env.example backend/.env
```

不要提交 `configs/llm.json`。部署时把同类 JSON 以只读 secret mount 注入，并将
`ARTIFEX_LLM_CONFIG_FILE` 写为容器内的绝对路径。

## JSON 格式

解析器兼容下列 OpenCode 结构，以及任务中给出的单 provider `baseUrl` /
`apiKey` / `api` / `models` 数组格式：

- 当前 OpenCode 根节点 `providers`；ARTIFEX 也兼容旧版 `provider`。
- OpenCode 的 `options.baseURL`、模型 `options` 和 `variants`；ARTIFEX 不接受
  OpenCode 的 `npm`/`package` adapter 字段，必须用显式 `api` 选择 HTTP 协议。
- `models` 对象或数组、模型 `id`/`modelID`、以及 `variants`。
- provider/model 的 `options` 和 variant 直接 option（例如
  `reasoningEffort`）。ARTIFEX 的 `settings`、`headers`、`body` 可在
  provider、model、variant、profile 四层覆盖，后者优先。

推理能力优先由目录声明；运行时只对已知 Provider/model 协议提供有限的兼容回退。与
OpenCode 一样，模型 `settings.reasoningEffort` 表示默认强度，`variants` 是模型可选
请求覆盖层。只要至少一个启用的 variant 声明了 `reasoningEffort`，这些值就构成该模型
的精确允许列表；`off` 没有被声明时，应用会在发请求前拒绝关闭推理。模型或 profile
的默认强度若不在该列表中，也会在启动时失败。

ARTIFEX 运行时只实现 OpenAI Chat Completions 兼容接口，因此 `api` 必须是
`openai-completions` 或 `openai-chat-completions`；其他 OpenCode provider
adapter 会在启动时被拒绝，而不会假装可用。

`npm`/`package` 是 OpenCode 的 Node/AI SDK adapter 加载指令，不是 HTTP 协议。
ARTIFEX 不动态安装或执行 JSON 中声明的 Node 包：这样会使启动行为、依赖版本和供应链
边界不可控。因此该字段已从 ARTIFEX 配置中删除；请以明确的 `api`、`baseUrl` 和
`headers`/`body` 描述可执行的 HTTP 接口。

`apiKey` 必须在 JSON 中以字面量填写。`${...}`、`$VAR` 和 `{env:...}` 形式的
环境变量引用会被拒绝。每个模型的 `cost.input`、`cost.output`、`cacheRead` 和
`cacheWrite` 的单位固定为人民币/百万 Token（`currency: "CNY"`，`RMB` 仅作为
输入别名并会规范化为 `CNY`）。未填价格不会被默认为 0。

`profiles` 是 ARTIFEX 的场景复用层，格式为 `provider/model` 或
`provider/model#variant`：

```json
{
  "providers": {
    "gateway": {
      "api": "openai-completions",
      "apiKey": "literal-local-key",
      "options": { "baseURL": "https://gateway.example/v1" },
      "models": {
        "code": {
          "id": "upstream-code",
          "cost": { "input": 1, "output": 4, "currency": "CNY" },
          "settings": { "reasoningEffort": "max" },
          "variants": [
            { "id": "fast", "settings": { "reasoningEffort": "low" } },
            { "id": "deep", "settings": { "reasoningEffort": "max" } }
          ]
        }
      }
    }
  },
  "profiles": {
    "extract": "gateway/code#fast"
  }
}
```

MiMo v2.5 使用 OpenAI Chat Completions 兼容端点，但推理开关的原生字段是
`thinking.type`，不是通用的 `reasoning_effort`。在模型 `variants` 中声明
`off`、`low`、`medium`、`high` 四个项目即可让 Agent 工作台显示四档；运行时把
`off` 映射为 `{"thinking":{"type":"disabled"}}`，其余三档映射为
`{"thinking":{"type":"enabled"}}`。MiMo 当前对后三档使用相同的思考行为，档位
仍保留在 Agent 契约中用于明确的用户选择和审计记录。

需要可重复推理的场景应在 profile 的 `settings` 中显式冻结生成参数。`seed` 必须是
`0..2147483647` 的整数；`requestMaxOutputTokens` 是本次请求的输出上限，与模型目录中的
能力上限 `maxOutputTokens` 分开；`routeConfigVersion` 是最长 100 字符的人工版本号，
每次修改模型、Endpoint 或生成参数时必须同步升级。不要同时设置 `temperature` 和
`topP` 来调节随机性。例如岗位抽取使用支持 seed 的 Qwen 路由时：

```json
{
  "profiles": {
    "job-extraction": {
      "model": "dashscope/qwen38-27b",
      "settings": {
        "temperature": 0,
        "seed": 42,
        "requestMaxOutputTokens": 16384,
        "routeConfigVersion": "job-extraction-qwen3.8-27b-seed42-v1",
        "thinkingEnabled": false
      }
    }
  }
}
```

运行时把最终实际发送的 `temperature`、`seed`、输出上限、推理开关和结构化输出模式写入
`raw_response.request_settings`，同时记录 `configured_model`、Provider 返回的
`actual_model`、`request_id` 与 `route_config_version`。记录中不包含 API Key、请求正文或
任意自定义 header。Provider 可能只提供尽力而为的 seed 稳定性，因此这些记录用于复现与
定位漂移，不代表服务端保证逐 Token 相同。

## `.env` 场景路由

以下键都必须存在，并分别指向有效 profile 或显式 `provider/model` 引用：

- `ARTIFEX_LLM_JOB_EXTRACTION_PROFILE`
- `ARTIFEX_LLM_JOB_FIELD_RELABEL_PROFILE`
- `ARTIFEX_LLM_JOB_QUALITY_PROFILE`
- `ARTIFEX_LLM_RESUME_EXTRACTION_PROFILE`
- `ARTIFEX_LLM_SKILL_PAIR_REVIEW_PROFILE`
- `ARTIFEX_LLM_AGENT_PLANNER_PROFILE`
- `ARTIFEX_LLM_SOURCE_PROFILE_PROFILE`
- `ARTIFEX_LLM_JOB_STATUS_PROFILE`
- `ARTIFEX_LLM_EVOLUTION_CONTEXT_PROFILE`
- `ARTIFEX_LLM_AGENT_EVAL_JUDGE_PROFILE`
- `ARTIFEX_LLM_OFFLINE_SKILL_EVALUATION_PROFILE`
- `ARTIFEX_LLM_OFFLINE_TRAINING_RELABEL_PROFILE`

另有两个可选键给评测页的真实验收管线单独路由：`ARTIFEX_LLM_ACCEPTANCE_JD_PROFILE`
（JD 解析）与 `ARTIFEX_LLM_ACCEPTANCE_RESUME_PROFILE`（简历解析与人岗匹配共用）。留空时
分别沿用 `JOB_EXTRACTION` / `RESUME_EXTRACTION` 的路由；要让评测用另一家模型（例如小米
MiMo v2.5）就在 `llm.json` 里加 provider 与 profile 后填到这里。界面上每次运行只能在该
profile 同一 provider 的已启用模型里再选，换不了凭据和端点。

评测数据集也支持阶段级路由：设置 `ARTIFEX_EVALUATION_ACCEPTANCE_RESUME_DATASET_DIR` 后，只有
“简历解析”阶段读取该目录（例如 `data/acceptance/resume-smoke-v2`）；JD 解析和人岗匹配仍读取
`ARTIFEX_EVALUATION_ACCEPTANCE_DATASET_DIR` 指向的竞赛冻结集。运行记录会保存实际阶段数据集的
ID、版本和 taxonomy 哈希，避免把不同数据包的成绩混在一起。

`ARTIFEX_*_LLM_BASE_URL`、`ARTIFEX_*_LLM_API_KEY` 和
`ARTIFEX_*_LLM_MODEL` 已彻底删除，不再有旧值或默认 profile 回退。

## 从旧 `.env` 一次性迁移

在新 worktree 的 `backend` 目录执行。脚本读取原工作区的本地 `.env`，将已存在的
LLM endpoint/模型/字面量密钥去重写入新 `configs/llm.json`，并重写目标 `.env`
为上述场景路由。它不会输出密钥，生成文件权限为 0600。

旧 `.env` 和旧 `agent_prices.yaml` 无法证明当前 provider 的人民币账单价格，迁移器不会
猜测汇率或制造 `cost`。在启用成本报表前，请按实际供应商账单为每个已迁移模型补充
`cost` 的 CNY/百万 Token 数值；未补充时会明确显示为未定价。

```bash
cd backend
PYTHONPATH=src uv run python tools/migrate_llm_configuration.py \
  --source-env /absolute/path/to/old-worktree/backend/.env \
  --target-env .env \
  --target-config ../configs/llm.json
```

应用创建 `Settings` 时立即读取 JSON 并解析全部场景，因此缺文件、空/环境引用
密钥、重复 JSON 键或模型 ID、已禁用模型/variant、以及 profile 指向不存在模型
都会使进程启动失败。

启动健康检查按规范化后的 `baseURL + apiKey` 去重：同一认证地址只发送一次真实
completion，再把结果映射给使用该地址的所有业务 profile。不同密钥仍分别检查，避免
一把有效密钥掩盖另一把失效密钥。

## Web Search

Agent Web Search 不再使用 OpenRouter 的 server tool。`.env` 通过
`ARTIFEX_AGENT_WEBSEARCH_PROVIDER=duckduckgo` 使用 DuckDuckGo；需要完全离线
时显式设为 `offline`。
