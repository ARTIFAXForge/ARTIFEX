# Qwen3.5-0.8B LoRA Docker 部署

本方案使用 vLLM 的 OpenAI 兼容服务加载 Qwen3.5-0.8B LoRA
checkpoint-1600，并把 ARTIFEX 的 `job-extraction` 场景路由到模型名
`artifex-jd-extraction`。其他 LLM 场景继续使用
`configs/llm.local-lora.example.json` 中配置的远程 Provider。

## 1. 运行边界

- 目标环境为 Linux + NVIDIA GPU + NVIDIA Container Toolkit；建议至少 8 GiB 显存。
- Docker Compose 需支持 GPU device reservation。
- 模型权重不进入 Git；宿主机必须另行准备 checkpoint-1600 adapter。
- 基座权重会在首次启动时下载到 Docker 命名卷。
- 基座固定为 `Qwen/Qwen3.5-0.8B` revision
  `2fc06364715b967f1860aea9cf38778875588b17`。
- vLLM 镜像固定为 `v0.22.0` 的多架构 manifest digest。
- Apple Silicon 上的 Docker Desktop 不能把宿主机 Metal GPU 作为 NVIDIA CUDA GPU
  交给该容器；可做配置检查，不能据此完成推理验收。

## 2. 准备 adapter

把另行交付的模型包放在部署机上。默认示例路径为：

```text
/opt/artifex-models/Qwen3.5-0.8B-LoRA-checkpoint-1600/
├── manifest.json
└── adapter/
    ├── adapter_config.json
    └── adapter_model.safetensors
```

对应冻结文件应满足：

| 文件 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `adapter_config.json` | 1,285 | `b760d2b8f96a2277a3c6d14aa33526c424d5b105f642f08b2aefa210d59e6a85` |
| `adapter_model.safetensors` | 43,340,856 | `69603f46406aa19face4777e2182353b69dbd510edd92056621f6d7bbddfd220` |

如果实际目录不同，在 `deployments/docker/.env` 中把
`ARTIFEX_LORA_ADAPTER_PATH` 改为 adapter 目录的宿主机绝对路径。Compose 会把它只读
挂载为 `/models/adapter`。不要把权重复制进 Git 工作区。

## 3. 准备配置

从仓库根目录执行：

```bash
cp deployments/docker/.env.example deployments/docker/.env
cp configs/llm.local-lora.example.json configs/llm.json
chmod 600 deployments/docker/.env configs/llm.json
openssl rand -hex 32
```

把生成的同一个随机值分别写入：

- `deployments/docker/.env` 的 `ARTIFEX_LORA_API_KEY`；
- `configs/llm.json` 中 `local-vllm.apiKey`。

同时替换 PostgreSQL、Neo4j 密码。其余 LLM 场景仍需远程 Provider 时，还要填写
`configs/llm.json` 中对应的真实 API Key。`configs/llm.json` 必须保留在本地，不能
提交到 Git。

Linux 主机上 Backend 以 UID 10001 读取该 Secret：

```bash
sudo chown 10001:10001 configs/llm.json
sudo chmod 600 configs/llm.json
```

## 4. GPU 与 Compose 预检

```bash
nvidia-smi
docker compose \
  -f compose.yaml \
  -f deployments/docker/compose.lora.yaml \
  --env-file deployments/docker/.env \
  config --quiet
```

`config --quiet` 无输出表示 Compose 可以解析。它不会验证 GPU 驱动、镜像下载、
基座权重或 adapter 是否能被实际加载。

## 5. 启动模型服务

先单独启动并观察模型服务：

```bash
docker compose \
  -f compose.yaml \
  -f deployments/docker/compose.lora.yaml \
  --env-file deployments/docker/.env \
  up -d lora-model
docker compose \
  -f compose.yaml \
  -f deployments/docker/compose.lora.yaml \
  --env-file deployments/docker/.env \
  logs -f lora-model
```

首次启动需要下载约 1.75 GB 的基座权重并建立编译缓存。日志出现服务就绪后检查：

```bash
curl --fail --silent --show-error \
  -H 'Authorization: Bearer <ARTIFEX_LORA_API_KEY的实际值>' \
  http://127.0.0.1:8000/v1/models
```

返回结果必须包含模型 ID `artifex-jd-extraction`。Compose 健康检查也会验证这个
模型 ID，而不只检查 HTTP 端口是否打开。

再通过该模型名发起一次最小推理请求：

```bash
curl --fail --silent --show-error \
  -H 'Authorization: Bearer <ARTIFEX_LORA_API_KEY的实际值>' \
  -H 'Content-Type: application/json' \
  http://127.0.0.1:8000/v1/chat/completions \
  -d '{"model":"artifex-jd-extraction","messages":[{"role":"user","content":"Return a JSON object with ok set to true."}],"max_tokens":32,"temperature":0}'
```

## 6. 启动 ARTIFEX

```bash
docker compose \
  -f compose.yaml \
  -f deployments/docker/compose.lora.yaml \
  --env-file deployments/docker/.env \
  up -d
docker compose \
  -f compose.yaml \
  -f deployments/docker/compose.lora.yaml \
  --env-file deployments/docker/.env \
  ps

curl --fail http://127.0.0.1:8080/api/v1/health
curl --fail http://127.0.0.1:8080/api/v1/health/dependencies
```

叠加文件为 Backend 增加了 `lora-model: service_healthy` 依赖；adapter 未注册成功时，
Backend 不会被当作完整模型模式启动。

## 7. 配置含义

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `ARTIFEX_LORA_ADAPTER_PATH` | `/opt/artifex-models/.../adapter` | 宿主机 adapter 目录 |
| `ARTIFEX_LORA_BASE_MODEL` | `Qwen/Qwen3.5-0.8B` | 基座仓库或容器可见路径 |
| `ARTIFEX_LORA_BASE_MODEL_REVISION` | 固定 commit | 防止基座漂移 |
| `ARTIFEX_LORA_MAX_MODEL_LEN` | `16384` | prompt 与输出的总上下文上限 |
| `ARTIFEX_LORA_MAX_NUM_SEQS` | `4` | 最大并行序列数 |
| `ARTIFEX_LORA_GPU_MEMORY_UTILIZATION` | `0.85` | vLLM 可使用的显存比例 |
| `ARTIFEX_LORA_DTYPE` | `bfloat16` | RTX 30/40 系列等支持 BF16 的 GPU |
| `ARTIFEX_LORA_BIND` | `127.0.0.1` | 宿主机模型端口绑定地址 |

显存不足时先把 `ARTIFEX_LORA_MAX_NUM_SEQS` 降为 `1`，再下调
`ARTIFEX_LORA_MAX_MODEL_LEN`。不支持 BF16 的 GPU 可改为 `float16`。改变上下文上限
后，应同步检查 `configs/llm.json` 中的 `contextWindow` 和
`requestMaxOutputTokens`，避免客户端声明超过服务能力。

## 8. 停止与日志

```bash
docker compose \
  -f compose.yaml \
  -f deployments/docker/compose.lora.yaml \
  --env-file deployments/docker/.env \
  logs --tail 200 lora-model backend
docker compose \
  -f compose.yaml \
  -f deployments/docker/compose.lora.yaml \
  --env-file deployments/docker/.env \
  down
```

不要使用 `down -v`，否则会删除数据库、上传文件以及模型和编译缓存。运行时动态 LoRA
加载已明确关闭；更换 adapter 应停止服务、替换经过核验的冻结目录，再重新创建模型容器。
