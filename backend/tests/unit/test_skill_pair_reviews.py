from __future__ import annotations

import asyncio
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from artifex.models import Base, SkillPairReviewRecord
from artifex.ontology.skill_resolver import SkillPairReview, SkillRelation
from artifex.storage.postgres.skill_pair_reviews import SkillPairReviewRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


class ScalarRows:
    def __init__(self, values: list[object]) -> None:
        self._values = values

    def all(self) -> list[object]:
        return self._values


def make_review(
    input_fingerprint: str,
    *,
    policy_fingerprint: str = "",
    relation: SkillRelation = SkillRelation.EXACT,
    reported_relation: SkillRelation | None = None,
) -> SkillPairReview:
    return SkillPairReview(
        left_skill_id="skill_excel",
        right_skill_id="skill_ms_excel",
        input_fingerprint=input_fingerprint,
        reported_relation=reported_relation or relation,
        relation=relation,
        confidence=0.97,
        reason_code="same_entity_alias",
        rationale="同一产品的规范名称与简称。",
        model_name="review-model",
        prompt_version="1.0.0",
        policy_fingerprint=policy_fingerprint,
    )


def make_record(
    input_fingerprint: str,
    *,
    policy_fingerprint: str,
    reported_relation: str = "EXACT",
    applied_relation: str = "EXACT",
) -> SimpleNamespace:
    return SimpleNamespace(
        input_fingerprint=input_fingerprint,
        policy_fingerprint=policy_fingerprint,
        left_skill_id="skill_excel",
        right_skill_id="skill_ms_excel",
        reported_relation=reported_relation,
        applied_relation=applied_relation,
        confidence=Decimal("0.9700"),
        reason_code="same_entity_alias",
        rationale="同一产品的规范名称与简称。",
        model_name="review-model",
        prompt_version="1.0.0",
    )


def test_skill_pair_review_table_is_registered_with_safe_constraints() -> None:
    table = Base.metadata.tables["skill_pair_reviews"]

    assert SkillPairReviewRecord.__table__ is table
    assert set(table.columns.keys()) == {
        "review_id",
        "input_fingerprint",
        "policy_fingerprint",
        "left_skill_id",
        "right_skill_id",
        "reported_relation",
        "applied_relation",
        "confidence",
        "reason_code",
        "rationale",
        "model_name",
        "prompt_version",
        "created_at",
        "workspace_id",
    }
    constraints = {constraint.name: constraint for constraint in table.constraints}
    unique = constraints["uq_skill_pair_reviews_input_policy_fingerprint"]
    assert tuple(column.name for column in unique.columns) == (
        "workspace_id",
        "input_fingerprint",
        "policy_fingerprint",
    )
    assert {
        "ck_skill_pair_reviews_reported_relation",
        "ck_skill_pair_reviews_applied_relation",
        "ck_skill_pair_reviews_confidence",
    } <= constraints.keys()
    assert table.c.confidence.type.precision == 5
    assert table.c.confidence.type.scale == 4


def test_repository_loads_only_requested_policy_and_rebuilds_domain_reviews() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    session.scalars = AsyncMock(
        return_value=ScalarRows(
            [
                make_record(
                    "input_a",
                    policy_fingerprint="policy_v1",
                    reported_relation="EXACT",
                    applied_relation="ABSTAIN",
                )
            ]
        )
    )

    reviews = asyncio.run(
        SkillPairReviewRepository(session).load(
            ["input_b", "input_a", "input_a"],
            policy_fingerprint="policy_v1",
        )
    )

    assert reviews == (
        make_review(
            "input_a",
            policy_fingerprint="policy_v1",
            relation=SkillRelation.ABSTAIN,
            reported_relation=SkillRelation.EXACT,
        ),
    )
    assert reviews[0].reported_relation == SkillRelation.EXACT
    statement = session.scalars.await_args.args[0]
    sql = " ".join(
        str(statement.compile(compile_kwargs={"literal_binds": True})).split()
    )
    assert "skill_pair_reviews.input_fingerprint IN ('input_a', 'input_b')" in sql
    assert "skill_pair_reviews.policy_fingerprint = 'policy_v1'" in sql
    assert "ORDER BY skill_pair_reviews.input_fingerprint" in sql
    session.commit.assert_not_called()


def test_repository_saves_all_review_fields_with_postgres_do_nothing_upsert() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    session.execute = AsyncMock()
    reviews = (
        make_review("input_b", policy_fingerprint="policy_v1"),
        make_review(
            "input_a",
            policy_fingerprint="policy_v1",
            relation=SkillRelation.RELATED,
        ),
    )

    asyncio.run(
        SkillPairReviewRepository(session).save(
            reviews,
            policy_fingerprint="policy_v1",
        )
    )

    statement = session.execute.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = " ".join(str(compiled).split())
    assert sql.startswith("INSERT INTO skill_pair_reviews")
    assert (
        "ON CONFLICT ON CONSTRAINT "
        "uq_skill_pair_reviews_input_policy_fingerprint DO NOTHING"
    ) in sql
    parameter_values = set(compiled.params.values())
    assert {"input_a", "input_b", "policy_v1"} <= parameter_values
    assert "ws_default" in parameter_values
    assert {"EXACT", "RELATED"} <= parameter_values
    assert Decimal("0.97") in parameter_values
    assert "same_entity_alias" in parameter_values
    assert "同一产品的规范名称与简称。" in parameter_values
    assert "review-model" in parameter_values
    assert "1.0.0" in parameter_values
    session.commit.assert_not_called()


def test_repository_rejects_review_from_another_policy_before_writing() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    session.execute = AsyncMock()

    with pytest.raises(ValueError, match="policy_fingerprint"):
        asyncio.run(
            SkillPairReviewRepository(session).save(
                [make_review("input_a", policy_fingerprint="policy_old")],
                policy_fingerprint="policy_new",
            )
        )

    session.execute.assert_not_awaited()


def test_repository_skips_database_for_empty_load_and_save() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    session.scalars = AsyncMock()
    session.execute = AsyncMock()
    repository = SkillPairReviewRepository(session)

    loaded = asyncio.run(repository.load([], policy_fingerprint="policy_v1"))
    asyncio.run(repository.save([], policy_fingerprint="policy_v1"))

    assert loaded == ()
    session.scalars.assert_not_awaited()
    session.execute.assert_not_awaited()


def test_repository_chunks_large_fingerprint_lookups() -> None:
    session = MagicMock()
    set_workspace_scope(session, "ws_default")
    session.scalars = AsyncMock(
        side_effect=(ScalarRows([]), ScalarRows([])),
    )
    fingerprints = [f"input_{index:04d}" for index in range(1001)]

    loaded = asyncio.run(
        SkillPairReviewRepository(session).load(
            fingerprints,
            policy_fingerprint="policy_v1",
        )
    )

    assert loaded == ()
    assert session.scalars.await_count == 2
    chunk_sizes = []
    for call in session.scalars.await_args_list:
        params = call.args[0].compile().params
        values = next(
            value
            for key, value in params.items()
            if key.startswith("input_fingerprint_")
        )
        chunk_sizes.append(len(values))
    assert chunk_sizes == [1000, 1]
