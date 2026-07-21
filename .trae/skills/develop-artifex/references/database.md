# ARTIFEX database and migration conventions

## Authority and data ownership

- Treat PostgreSQL as the authoritative store for traceable business data, processing state, model runs, evidence, review state, audit records, and outbox events.
- Treat Neo4j as a rebuildable projection derived from reviewed PostgreSQL data.
- Do not synchronously dual-write PostgreSQL and Neo4j in one request. Persist the PostgreSQL change and an outbox event in one transaction, then update Neo4j asynchronously.
- Treat `database/postgres/README.md` as design intent. Confirm what exists now through SQLAlchemy models and the Alembic revision chain.
- Treat applied migrations as append-only history. Never edit a shared migration to introduce a new change; add a new revision.

## Persistence conventions

- Use `snake_case` table and column names.
- Use stable prefixed text IDs for main business entities, following existing families such as `src_*`, `task_*`, `raw_job_*`, `cleaned_job_*`, `job_*`, `jobv_*`, `skill_*`, and `ev_*`.
- Store time in timezone-aware columns (`timestamptz` / `DateTime(timezone=True)`) and use UTC internally.
- Add indexes for foreign keys and actual high-frequency filters. Use deterministic secondary ordering after the main sort key for stable pagination.
- Use named unique and `CHECK` constraints. Keep status checks and enum values exactly aligned with OpenAPI.
- Use `numeric(5,4)` with a 0-to-1 check for confidence, weight, and progress values that follow the existing design.
- Use database server defaults for generated timestamps when the value must be available after flush; follow existing model patterns for eager defaults when needed.
- Keep large source files outside PostgreSQL; persist object location, checksum, source reference, and parsing metadata.
- Keep published job versions immutable. Create a new version for a business revision.

Do not add fields or constraints only to satisfy an imagined future feature. Mark undefined design points as unresolved and wait for a contract or explicit requirement.

## Existing infrastructure boundary

Reuse:

- `artifex.models.Base` as the only SQLAlchemy declarative base;
- `create_postgres_engine()` and `create_postgres_session_factory()` from the PostgreSQL storage package;
- the request-scoped `AsyncSession` provided by `AppProvider`;
- `create_container()` and the existing Dishka scopes;
- the database URL assembled from `Settings`;
- the existing Alembic environment and `backend/alembic.ini`.

Do not initialize another Alembic environment or create parallel engine/session/container modules.

## Layer and transaction rules

### Repository

- Accept the injected `AsyncSession`.
- Build SQLAlchemy queries, add entities, flush when generated defaults or constraint detection is needed, and return persistence objects or explicit query results.
- Keep pagination count and page queries under identical filters.
- Never commit or close the session.

### Service

- Generate application-owned IDs, enforce business invariants and state transitions, coordinate repositories, and translate persistence errors into domain errors.
- Do not commit normal successful work; the request scope owns that action.
- If catching `IntegrityError` and raising a domain error that the Router catches, roll back the failed session before raising the translated error.
- Keep a multi-record operation atomic. A failed reference, state check, or constraint must roll back the whole business operation.

### Router

- Convert requests into commands, call a Service, convert results into response models, and map domain errors to HTTP responses.
- Never run SQL or call `commit()` or `rollback()`.

### Request scope

- Commit after a successful request scope.
- Roll back an exception that escapes the consumer.
- Always close the session.
- Preserve tests that prove commit, rollback, close, and engine disposal behavior.

## Model and migration workflow

Run Alembic commands from `backend/`.

1. Inspect the current chain:

   ```bash
   uv run alembic heads
   uv run alembic history
   uv run alembic current
   ```

   `current` needs a reachable configured database. Never guess the current revision when it cannot be checked.

2. Add or modify the SQLAlchemy model using the existing `Base`.

3. Import every new model through `artifex.models` so Alembic's `Base.metadata` can discover it. Verify the table before autogeneration:

   ```bash
   uv run python -c "from artifex.models import Base; print(sorted(Base.metadata.tables))"
   ```

4. Generate a new revision against the actual current head:

   ```bash
   uv run alembic revision --autogenerate -m "describe the change"
   ```

5. Inspect the generated file manually. Confirm `down_revision`, schema-qualified types, server defaults, foreign-key actions, unique/check constraints, indexes, data backfill, `upgrade()`, and `downgrade()`.

6. Search for multiple heads. Do not invent a merge revision or rebase another developer's migration without understanding the branch history.

7. Update the PostgreSQL design document when the persisted design changes, but do not claim planned tables are implemented until models, migrations, and runtime support exist.

## Migration validation safety

Never run destructive migration, downgrade, reset, truncation, or `clear_database.py` commands against an unknown, shared, or production-like database.

For a material migration, use an isolated database or an isolated clone and disposable database. If the only available target contains data:

1. identify the exact host, database, and revision;
2. create and verify a backup;
3. obtain authority for destructive validation;
4. upgrade to head;
5. insert minimal deterministic data and prove foreign-key, unique, and `CHECK` behavior;
6. downgrade through the new revision;
7. upgrade again;
8. restore the original database state and verify the restored revision/data.

Record exact commands and outcomes in the handoff or PR. A unit test passing is not a substitute for migration round-trip proof when a real schema change is in scope.

## Evidence, skills, and graph integrity

- Persist a validated cleaning result before extraction. Let extraction cite only its real `segment_id` values.
- Store reusable evidence facts separately from job-skill relationships.
- Validate referenced skill and evidence IDs before writing job-version relations; reject the whole operation if any reference is missing or invalid.
- Keep skill merge operations in one PostgreSQL transaction, including aliases, job-skill relationships, evidence links, archival state, audit data, and outbox records.
- Keep Neo4j node labels PascalCase, relationship types uppercase, IDs aligned with `graph.schema.json`, and extracted edges traceable through confidence and evidence IDs.
- Make Neo4j constraints, migrations, seeds, and loaders idempotent where practical.

## Focused database checks

Run focused unit checks from `backend/`:

```bash
uv run pytest tests/unit/test_postgres.py tests/unit/test_ioc.py
```

Add the domain Service/Repository tests and contract tests for the changed model. Also run the full backend suite before delivery.
