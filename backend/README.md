# ARTIFEX Backend

ARTIFEX 后端服务，使用 FastAPI 构建，使用 `uv` 管理 Python 环境和依赖。

## 技术选型

- Python: `>=3.12,<3.15`
- 包管理: `uv`
- Web 框架: FastAPI
- ASGI 服务: Uvicorn
- 测试: Pytest

推荐使用 Python 3.12 作为开发和部署基线。它对当前 FastAPI 生态支持稳定，也便于后续配置 CI、Docker 和生产环境。

## 初始化环境

```bash
cd backend
uv sync
```

## 配置 LLM

复制环境变量示例文件，并填写所使用的 OpenAI 兼容服务：

```bash
cp .env.example .env
```

必须配置以下变量：

- `ARTIFEX_LLM_BASE_URL`：兼容服务的 API 基础地址。
- `ARTIFEX_LLM_API_KEY`：服务 API Key。
- `ARTIFEX_LLM_MODEL`：调用的模型名称。

超时、重试次数和温度可分别通过 `ARTIFEX_LLM_TIMEOUT_SECONDS`、
`ARTIFEX_LLM_MAX_RETRIES` 和 `ARTIFEX_LLM_TEMPERATURE` 调整。真实 `.env`
文件已被 Git 忽略，不要提交 API Key。

## 本地启动

```bash
uv run uvicorn artifex.main:app --reload
```

启动后访问：

```text
http://127.0.0.1:8000/health
```

## 运行测试

```bash
uv run pytest
```

## 目录结构

```text
backend/
├── README.md
├── Dockerfile
├── pyproject.toml
├── src/
│   └── artifex/
│       ├── __init__.py
│       ├── main.py
│       ├── api/
│       ├── core/
│       ├── models/
│       ├── ingestion/
│       ├── cleaning/
│       ├── extraction/
│       ├── ontology/
│       ├── graph/
│       ├── evolution/
│       ├── matching/
│       ├── recommendation/
│       ├── llm/
│       ├── storage/
│       └── evaluation/
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/
└── tools/
    ├── import_jd.py
    ├── build_graph.py
    └── evaluate.py
```
