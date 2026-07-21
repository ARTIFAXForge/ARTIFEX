# ARTIFEX verification and Git delivery

## Choose checks by the changed surface

Run commands from `backend/` unless noted otherwise.

| Changed surface | Focused checks |
| --- | --- |
| OpenAPI, JSON Schema, examples, shared enums | `uv run pytest tests/unit/test_contracts.py tests/unit/test_main.py` |
| FastAPI response envelope or route registration | `uv run pytest tests/unit/test_main.py` plus the module test |
| Data sources | `uv run pytest tests/unit/test_data_sources.py` |
| Imports and ingestion | `uv run pytest tests/unit/test_imports.py` |
| Cleaner or document conversion | `uv run pytest tests/unit/test_cleaning.py tests/unit/test_cleaning_showcase.py tests/unit/test_document_cleaning.py` |
| Dishka or PostgreSQL lifecycle | `uv run pytest tests/unit/test_ioc.py tests/unit/test_postgres.py` |
| Settings | `uv run pytest tests/unit/test_config.py` |
| GitHub Python automation | From repository root: `python3 -m unittest discover -s .github/tests -p 'test_*.py'` |

Add or update tests for the requested behavior instead of relying only on existing regression tests. Cover successful behavior, validation boundaries, missing references, uniqueness/state conflicts, and transaction failure when applicable.

## Standard backend gate

On a new environment or after dependency changes:

```bash
cd backend
uv sync --dev
```

During iteration, run focused tests. Before delivery, run:

```bash
cd backend
uv run pytest
cd ..
git diff --check
git status --short --branch
git diff --name-status
git diff --cached --name-status
```

Do not claim a formatter, linter, or type checker passed unless it is configured in the current checkout and was actually run. Do not hard-code a passing test count in the Skill or reuse a count from another session.

For dependency changes, confirm both `backend/pyproject.toml` and `backend/uv.lock` changed intentionally. The current TestClient dependency is `httpx2`; follow the checked-in dependency set and actual warnings instead of replacing it with a more familiar package by assumption.

## Contract and runtime review

Before declaring an API change complete:

- compare static OpenAPI paths and schemas with the specific implemented Router;
- generate or inspect FastAPI OpenAPI through tests;
- confirm `/api/v1` appears exactly once at runtime and not in relative static paths;
- confirm declared success and error responses match actual status codes and envelopes;
- validate changed examples and fixtures against their schemas;
- search shared enum values across OpenAPI, JSON Schema, Python, SQL checks, and docs;
- update any hard-coded route inventory test.

Before declaring a database change complete:

- verify the new model is present in `Base.metadata`;
- verify the actual Alembic heads and the new `down_revision`;
- inspect both upgrade and downgrade paths;
- run focused lifecycle/domain tests;
- report whether an isolated migration round trip was run;
- never imply a design-doc-only table exists in the database.

## Diff hygiene

Inspect both staged and unstaged changes. Preserve all unrelated user work and never fold it into the task merely because it is already present.

Use:

```bash
git diff --check
git diff --stat
git diff --name-status
git diff --cached --stat
git diff --cached --name-status
```

Review changed source and tests directly. Check for:

- unrelated files or formatting churn;
- secrets, `.env`, credentials, production URLs, or private data;
- duplicate models, enums, schemas, engines, sessions, or containers;
- generated caches and editor files;
- modified historical migrations;
- contract fields without runtime/data persistence support;
- persisted fields without migrations and contract synchronization;
- stale documentation that labels planned behavior as implemented.

## Branch workflow

Never commit directly to `main`. When beginning a fresh branch and the worktree is safe:

```bash
git fetch --prune origin
git switch -c feature/short-kebab-name origin/main
```

Use `fix/*` for defects and `docs/*` for documentation-only work. Use lowercase English kebab-case branch names and never prefix ARTIFEX branches with `codex/`.

If the current task branch already contains the intended work, continue there. If the worktree contains unrelated or partially staged changes, do not switch branches, stash, or reset them without explicit authority. Work around them or ask only when they make a safe implementation impossible.

## Commit and PR workflow

Stage only the reviewed task files:

```bash
git add path/to/file another/path
git diff --cached --name-status
git diff --cached
```

Use one of `feat`, `fix`, `docs`, `style`, `refactor`, `test`, or `chore`, followed by a concise Chinese description, for example:

```text
feat: 添加岗位版本接口
fix: 对齐技能证据契约
docs: 补充数据库迁移说明
```

Before push or PR creation:

1. rerun the applicable checks;
2. confirm no unrelated or sensitive files are staged;
3. confirm the branch tracks its same-name remote branch;
4. use a PR title consistent with the commit scope;
5. describe modifications and exact test/migration results in Chinese;
6. use a draft PR unless the user asks for a ready PR or the repository workflow clearly requires ready state.

Do not commit, push, create a PR, merge, or delete branches unless the user's request includes that delivery action.

## Definition of done

Finish only when:

- the requested behavior exists in the current checkout;
- all affected contracts, Schemas, examples, models, migrations, and docs agree;
- focused tests and the full applicable suite pass;
- migration safety is proven or explicitly reported as not exercised;
- the final diff contains only intended files;
- the handoff states exact checks and any remaining planned-versus-implemented gap.
