# ARTIFEX API and data-contract conventions

## Source-of-truth matrix

Use each artifact only for the responsibility it owns:

| Concern | Canonical artifact | Required companions |
| --- | --- | --- |
| External paths, methods, parameters, status codes, payloads, and shared API enums | `contracts/api/openapi.yaml` | Pydantic models, Router, Service, examples, tests |
| Mock responses for frontend and contract examples | `contracts/api/examples/*.json` | Matching OpenAPI response schema and contract tests |
| Pipeline/intermediate/shared data objects | `contracts/data/*.schema.json` | Fixtures, producers, consumers, validation tests |
| Registered runtime routes and generated OpenAPI | `backend/src/artifex/api/`, `backend/src/artifex/main.py` | `backend/tests/unit/test_main.py` and module tests |
| Persisted fields and constraints | SQLAlchemy models plus Alembic migrations | PostgreSQL design doc, repositories, API/data contracts |

Treat the static OpenAPI document as intended public behavior and the generated FastAPI document as implemented behavior. The static contract contains planned endpoints, so never infer that a Router, Service, or table exists merely because a path appears there.

## Prevent cross-session conflicts

Before changing a contract surface:

1. Search the field, enum, schema, path, error code, and ID prefix across `contracts/`, `backend/src/`, `backend/tests/`, `database/`, and `pipelines/`.
2. Inspect current Git status and diffs so another session's unfinished change is not overwritten.
3. Compare the static OpenAPI entry with registered Routers and the hard-coded generated-route expectations in `test_main.py`.
4. Compare JSON Schema definitions with fixtures and any mirrored OpenAPI component.
5. Compare persisted enums and checks with OpenAPI values and migration constraints.
6. Resolve all affected representations in one change. Do not create a second enum or nearly identical schema to avoid updating the original.

Never copy migration IDs, route inventories, or test counts from prose or an older session. Discover them from the current checkout.

## HTTP API conventions

### Versioning and routing

- Keep the public base at `/api/v1`.
- Keep `/api/v1` in `backend/src/artifex/api/router.py` through the global `APIRouter` prefix.
- Keep static OpenAPI paths relative to the server base: write `/health`, not `/api/v1/health`, because `servers[].url` already supplies `/api/v1`.
- Give each business Router only its local prefix, such as `/data-sources`; never repeat `/api/v1`.
- Set `route_class=DishkaRoute` on business Routers and inject dependencies with `FromDishka`.
- Register a new business Router in the global API Router and update route-inventory tests.

### Responses and errors

- Return the common `success`, `data`, `error`, and `meta` envelope through `api_success()` or `api_error()` from `artifex.api.responses`.
- Keep `meta.request_id` shaped as `req_<uuid hex>` and `meta.timestamp` as an aware UTC ISO timestamp.
- Declare response models and non-success responses on Router decorators so generated OpenAPI stays useful.
- Convert request validation failures to HTTP 400 `VALIDATION_ERROR`; do not reintroduce FastAPI's default 422 response or its generated validation schemas.
- Use 404 for a missing referenced resource, 409 for a state or uniqueness conflict, and the contract's explicit success status such as 201 or 202.
- Use stable machine-readable error codes and concise Chinese user-facing messages in the existing style.
- Keep transport validation in Pydantic, business invariants in the Service, persistence constraints in PostgreSQL, and HTTP mapping in the Router.

### API change synchronization

Apply the matching row for every change:

| Change | Synchronize |
| --- | --- |
| Add or alter endpoint | OpenAPI path, request/response/error components, Router registration, Pydantic models, Service/Repository behavior, `test_main.py`, focused tests |
| Change response field | OpenAPI component, example JSON, Pydantic response, producer, contract and endpoint tests |
| Change request field | OpenAPI request schema, example request when present, Pydantic request, Service command, negative tests |
| Change shared enum | OpenAPI enum, JSON Schemas that mirror it, Python enum, SQL `CHECK` constraints or a new migration, examples, tests |
| Change pagination | OpenAPI parameters and `Pagination`, Pydantic page model, Repository ordering/count query, examples, boundary tests |
| Add error path | OpenAPI response, Router mapping, Service domain error, response example when useful, tests |

Do not silently change runtime behavior to contradict the static contract. If the requested feature conflicts with the contract, update the contract explicitly and explain the compatibility impact.

## JSON Schema conventions

- Use JSON Schema Draft 2020-12, following the existing sibling files.
- Set explicit required fields and reject unexpected producer output with `additionalProperties: false` where existing contracts do.
- Keep `schema_version` on intermediate artifacts and change it deliberately when compatibility requires it.
- Preserve exact nullability and numeric/string bounds rather than relying only on Python annotations.
- Update a small deterministic fixture for every new or changed producer shape.
- Validate both the Schema itself and representative data with `jsonschema` in tests.

Use contract families correctly:

- `job-cleaning.schema.json` owns deterministic cleaner output, stable segments, content hash, duplicate-removal count, and warnings.
- `job-extraction.schema.json` owns model-supported intermediate conclusions. It must reference evidence segment IDs and must not contain downstream-generated `job_id` or `skill_id` values.
- `job.schema.json`, `skill.schema.json`, `resume.schema.json`, and `graph.schema.json` own normalized shared objects mirrored by API data.
- OpenAPI owns external request/response envelopes and shared API enum values.

## Evidence and ID invariants

- Generate stable business IDs in deterministic downstream application logic, not in LLM output.
- Let extraction reference only `segment_id` values that actually exist in the validated cleaning result; never invent evidence segments.
- Require evidence for model-derived responsibilities, skills, fields, levels, or similar conclusions when the Schema requires it.
- Keep evidence content separate from the relationship it proves. A skill dictionary item does not own job-specific evidence; the job-skill relation does.
- Keep `evidence_ids` non-empty and unique for each job-skill input where the API contract requires them.
- Keep a skill out of both `required_skills` and `preferred_skills` for the same job version.
- Preserve graph node IDs and evidence references across `graph.schema.json`, PostgreSQL source objects, and Neo4j projections.

Preserve these adopted high-risk decisions unless the user explicitly requests a contract revision:

- Keep `ReviewStatus` aligned everywhere with `draft`, `needs_review`, `published`, `archived`, `approved`, and `rejected`. Do not introduce parallel states such as `active`, `merged`, or `deprecated` only in the database.
- Keep `TaskStatus` aligned everywhere with `pending`, `running`, `succeeded`, `failed`, and `cancelled`.
- Let `CreateSkillRequest` require only `skill_name` and `category`; allow its defined optional metadata, but never attach job-relation `evidence_ids` to skill creation.
- Keep `Skill.merged_into_skill_id` present and nullable. Use it only to point an archived merged source skill to the retained target skill.
- Let each `JobSkillInput` require exactly `skill_id`, `weight`, `confidence`, and a non-empty unique `evidence_ids` array.
- Keep `CreateJobRequest` and `UpdateJobRequest` free of top-level `evidence_ids`, `required_skill_ids`, and `preferred_skill_ids`; carry evidence inside each required/preferred job-skill item.
- Treat job-detail top-level evidence as the deduplicated expansion of job-skill evidence relationships, not as a second evidence store.
- Require `MergeSkillsRequest.target_skill_id`, a non-empty unique `merged_skill_ids` list that excludes the target, and a non-empty reason. Perform the merge deterministically and atomically in PostgreSQL.

## Contract verification

From `backend/`, run at minimum for contract work:

```bash
uv run pytest tests/unit/test_contracts.py tests/unit/test_main.py
```

Also run the focused API module test and the full suite before delivery. When a fixture, enum, or Schema changes, inspect validation failures rather than loosening `required`, bounds, or `additionalProperties` merely to make a test pass.
