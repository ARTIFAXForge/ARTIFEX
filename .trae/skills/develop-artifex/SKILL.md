---
name: develop-artifex
description: Develop and maintain the ARTIFEX repository with repository-grounded, contract-first workflows across FastAPI, Dishka, SQLAlchemy, Alembic, PostgreSQL, Neo4j, OpenAPI, JSON Schema, fixtures, tests, and Git delivery. Use when Codex works on ARTIFEX features, bug fixes, API or schema changes, database models or migrations, ingestion/cleaning/extraction pipelines, tests, reviews, Chinese documentation, or branch and PR work where cross-session consistency and existing worktree safety matter.
---

# Develop ARTIFEX

## Objective

Deliver the requested ARTIFEX change against the current checkout while keeping the HTTP contract, data contracts, persistence model, runtime layers, tests, and documentation consistent. Treat every session as potentially stale until the repository proves otherwise.

## Ground the current checkout first

Run read-only discovery before planning or editing:

```bash
git rev-parse --show-toplevel
git status --short --branch
git diff --name-status
git diff --cached --name-status
git log -5 --oneline --decorate
rg --files -g 'AGENTS.md' -g '!**/.git/**'
```

Then follow these rules:

- Read every applicable `AGENTS.md` before acting.
- Preserve staged, unstaged, and untracked user work. Never reset, discard, overwrite, or silently reformat it.
- Inspect the current source, tests, contracts, migration heads, and database state instead of relying on another session's paths, revision IDs, test counts, or implementation status.
- Use `rg` to find existing names, enums, response models, route registrations, repositories, and tests before creating new ones.
- Distinguish implemented behavior from planned design. OpenAPI and design documents may describe endpoints or tables that runtime code has not implemented yet.
- If authoritative artifacts disagree, report the conflict and make the requested change resolve it explicitly; never choose one silently.

## Load the relevant conventions

- Read [project-structure.md](references/project-structure.md) completely whenever a task adds, moves, renames, or deletes files; introduces a package or module; changes frontend, backend, pipeline, contract, data, documentation, script, test, or deployment placement; or requires deciding which layer owns behavior. If the checked-out team `guidelines/project-structure.md` is available, read it as the current authority and use the bundled reference as the operational fallback. Report any disagreement instead of silently following a stale copy.
- Read [contracts.md](references/contracts.md) completely for any API, OpenAPI, JSON Schema, fixture, mock, enum, evidence, pipeline-output, or response-shape task.
- Read [database.md](references/database.md) completely for any SQLAlchemy model, repository, transaction, PostgreSQL, Neo4j, Alembic migration, seed, or database-validation task.
- Read [verification-and-git.md](references/verification-and-git.md) completely before final verification, review, commit, push, or PR work.

Read more than one reference when a change crosses boundaries. An API backed by a new table requires all three.

## Respect the repository boundaries

Use the existing ownership model:

| Area | Responsibility |
| --- | --- |
| `contracts/api/openapi.yaml` | Intended external HTTP contract under the `/api/v1` server base |
| `contracts/api/examples/` | Executable mock and response examples |
| `contracts/data/*.schema.json` | Draft 2020-12 pipeline and shared data-object contracts |
| `backend/src/artifex/api/` | FastAPI routers, request/response models, and response envelope |
| `backend/src/artifex/ingestion/` | Online or application-owned source import and provenance tracking |
| `backend/src/artifex/cleaning/` | Deterministic cleaning, normalization, segmentation, and deduplication |
| `backend/src/artifex/extraction/` | Information-extraction contracts, validation, and workflow orchestration |
| `backend/src/artifex/llm/` | Model clients, versioned Prompt templates, RAG, guards, and model-output evaluation |
| `backend/src/artifex/*_service.py` or domain package | Business orchestration and domain errors |
| `backend/src/artifex/storage/` | PostgreSQL repositories and Neo4j drivers |
| `backend/src/artifex/models/` | SQLAlchemy persistence models and shared enums |
| `backend/src/artifex/ioc/` | Dishka dependency lifetimes and transaction boundary |
| `database/postgres/migrations/` | Append-only PostgreSQL schema history |
| `database/*/README.md` | Design intent; verify implementation against models and migrations |
| `backend/tests/` | Unit, contract, integration, and fixture-backed behavior proof |

Do not create a second FastAPI app, SQLAlchemy `Base`, engine, session factory, Dishka container, or database URL path when the repository already provides one.

Keep executable Prompt text and its version under `backend/src/artifex/llm/prompts/`. Business modules may prepare validated payloads and invoke a prompt renderer, but must not embed system instructions or user-prompt wording. Put Prompt design rationale in `docs/research/`, not in the runtime template package.

## Execute a cross-layer change

### 1. Define the consistency surface

State the exact requested delta: paths, fields, enums, IDs, state transitions, status codes, constraints, and persistence effects. Classify every affected artifact before editing.

Do not invent missing business values or parameters. Search the current contract and implementation; if a material value remains genuinely undefined, surface that gap instead of guessing.

### 2. Reconcile the contract first

- If OpenAPI or a data Schema already defines the requested behavior, implement that existing shape rather than creating a parallel one.
- If the external behavior must change, update the canonical contract, examples or fixtures, and contract tests together.
- Preserve exact enum values, nullability, required fields, error status codes, evidence references, and ID ownership across all representations.
- Keep planned-but-unimplemented contract entries clearly separate from registered runtime routes.

### 3. Implement in dependency order

For a new persisted API, normally work in this order:

1. Contract and examples/fixtures.
2. SQLAlchemy model and Alembic migration.
3. Repository queries and writes.
4. Service commands, results, state transitions, and domain errors.
5. Pydantic request/response models and FastAPI Router.
6. Dishka provider registration and global Router registration.
7. Focused tests, then broader regression tests.
8. Chinese project documentation when behavior or setup changed.

Adapt the order for non-persisted tasks, but keep each layer within its responsibility. Avoid speculative infrastructure, endpoints, tables, or abstractions outside the request.

### 4. Preserve transaction ownership

- Let the request-scoped Dishka provider commit successful requests, roll back propagated failures, and close the session.
- Let repositories add, flush, and query; do not commit inside repositories.
- Let services orchestrate business behavior. Do not commit on normal success.
- Roll back explicitly before translating an `IntegrityError` into a domain error that the Router will catch and turn into a response; otherwise the request scope may try to commit a failed session.
- Keep Routers free of commit and rollback calls.

### 5. Prove the result

Run the smallest relevant tests during iteration, then the full applicable gate from [verification-and-git.md](references/verification-and-git.md). Validate behavior, contract alignment, negative paths, and migration reversibility in proportion to risk.

Review the final diff for unrelated files, stale docs, secrets, accidental generated artifacts, duplicated infrastructure, and contract/database drift.

## Handle Git safely

- Never commit directly to `main`.
- When starting a fresh task branch and the worktree permits it, fetch and prune `origin`, then branch from current `origin/main`.
- Use repository-style `feature/*`, `fix/*`, or `docs/*` branch names; do not use a `codex/*` prefix.
- Keep unrelated user files out of staging and use explicit paths instead of `git add .`.
- Use Conventional Commit-style messages with a concise Chinese description unless the user requests another language.
- Commit, push, open a PR, merge, or delete branches only when the user requests that delivery action.

## Finish with evidence

Report:

- the behavior and consistency boundaries changed;
- the important files changed;
- the exact checks run and their outcomes;
- any live-service or database validation not run and why;
- any remaining mismatch between planned contracts and implemented runtime behavior.
