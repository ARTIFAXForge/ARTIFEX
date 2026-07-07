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
