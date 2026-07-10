# Contract Schema Alignment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the four canonical data schemas match the OpenAPI business objects and enforce that alignment in the existing backend test gate.

**Architecture:** Keep `contracts/api/openapi.yaml` and its examples as the source of truth. Mirror their business-object fields and enums in Draft 2020-12 data schemas, then validate representative Mock payloads and shared enums from Pytest.

**Tech Stack:** Python 3.12, Pytest, jsonschema, PyYAML, OpenAPI 3.1, JSON Schema Draft 2020-12, uv

---

### Task 1: Add contract-test dependencies

**Files:**
- Modify: `backend/pyproject.toml`
- Modify: `backend/uv.lock`

- [ ] **Step 1: Add JSON Schema and YAML test dependencies**

Run:

```bash
cd backend
uv add --dev 'jsonschema>=4.26.0' 'pyyaml>=6.0.3'
```

Expected: `pyproject.toml` and `uv.lock` contain both development dependencies.

- [ ] **Step 2: Verify the locked environment installs**

Run:

```bash
uv sync --frozen
```

Expected: exit code 0.

### Task 2: Add failing cross-contract tests

**Files:**
- Create: `backend/tests/unit/test_contracts.py`

- [ ] **Step 1: Write parameterized Mock and enum consistency tests**

The test file must:

```python
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / "contracts"


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_openapi() -> dict[str, Any]:
    return yaml.safe_load((CONTRACTS / "api" / "openapi.yaml").read_text(encoding="utf-8"))
```

Parameterize the business-object examples as follows:

- `job.schema.json` with `job-detail.json:data`
- `skill.schema.json` with every item in `skill-list.json:data.items`
- `resume.schema.json` with `resume-parse.json:data`
- `graph.schema.json` with `job-graph.json:data`
- `graph.schema.json` with `field-graph.json:data`

Compare these shared enums exactly:

- Job field ↔ `Field`
- Job level ↔ `JobLevel`
- Job status ↔ `ReviewStatus`
- Skill category ↔ `SkillCategory`
- Skill status ↔ `ReviewStatus`
- Resume parse status ↔ `TaskStatus`
- Graph node type ↔ `GraphNode.node_type`
- Graph edge type ↔ `GraphEdge.edge_type`

- [ ] **Step 2: Run the new tests and verify RED**

Run:

```bash
uv run pytest tests/unit/test_contracts.py -v
```

Expected: failures caused by existing data-schema fields, required properties, and enum values disagreeing with the API examples/OpenAPI.

### Task 3: Align all four data schemas

**Files:**
- Modify: `contracts/data/job.schema.json`
- Modify: `contracts/data/skill.schema.json`
- Modify: `contracts/data/resume.schema.json`
- Modify: `contracts/data/graph.schema.json`

- [ ] **Step 1: Align the job schema**

Mirror the combined OpenAPI `JobSummary` and `JobDetail` requirements, including `JobSkill` and `Evidence`. Use the OpenAPI values for `Field`, `JobLevel`, and `ReviewStatus`.

- [ ] **Step 2: Align the skill schema**

Mirror OpenAPI `Skill`; require only `skill_id`, `skill_name`, `normalized_name`, `category`, and `status`. Use `SkillCategory` and `ReviewStatus` values.

- [ ] **Step 3: Align the resume schema**

Mirror the `data` object in `ResumeParseResponse` and `CandidateProfile`. Use `TaskStatus` for `parse_status`.

- [ ] **Step 4: Align the graph schema**

Mirror `Graph`, `GraphNode`, and `GraphEdge`, including both job and field graph properties. Use OpenAPI node and edge enums.

- [ ] **Step 5: Run focused tests and verify GREEN**

Run:

```bash
uv run pytest tests/unit/test_contracts.py -v
```

Expected: all parameterized contract tests pass.

### Task 4: Document the source of truth and verify the repository

**Files:**
- Modify: `pipelines/README.md`

- [ ] **Step 1: Document contract precedence**

State that OpenAPI and API examples define external business-object fields/enums, while `contracts/data` mirrors the `data` payload for pipeline validation.

- [ ] **Step 2: Run complete verification**

Run:

```bash
uv sync --project backend --frozen
uv run --project backend pytest
python3 -m unittest discover -s .github/tests -v
uvx ruff check backend/src backend/tests .github/scripts .github/tests
uvx --from openapi-spec-validator openapi-spec-validator contracts/api/openapi.yaml
uvx check-jsonschema --check-metaschema contracts/data/*.json
actionlint
git diff --check
```

Expected: every command exits 0 with no test, lint, schema, or workflow errors.

### Task 5: Publish the fix

**Files:**
- Commit all intended files only.

- [ ] **Step 1: Review the final diff**

Run:

```bash
git status --short
git diff --stat
git diff --check
```

Expected: only design/plan docs, four schemas, contract tests, dependency files, and the pipeline README are changed.

- [ ] **Step 2: Commit, push, and open a pull request**

Run:

```bash
git add backend/pyproject.toml backend/uv.lock backend/tests/unit/test_contracts.py contracts/data/job.schema.json contracts/data/skill.schema.json contracts/data/resume.schema.json contracts/data/graph.schema.json pipelines/README.md docs/superpowers/plans/2026-07-10-contract-schema-alignment.md
git commit -m "fix: 对齐 API 与数据契约"
git push -u origin fix/align-contract-schemas
gh pr create --repo ARTIFAXForge/ARTIFEX --base main --head fix/align-contract-schemas --title "fix: 对齐 API 与数据契约" --body $'## 修改内容\n\n- 以 OpenAPI 和 API Mock 为规范源对齐四个数据 Schema\n- 新增 Mock 与共享枚举的跨契约回归测试\n- 在流水线文档中明确契约优先级\n\n## 测试情况\n\n- 后端 Pytest\n- GitHub 脚本 Unittest\n- Ruff、Actionlint、OpenAPI 和 JSON Schema 校验'
```

Expected: branch is pushed and a PR URL is returned.
