#!/usr/bin/env python3
"""Validate the capability profile transaction in a disposable PostgreSQL DB."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import os
from uuid import uuid4

from sqlalchemy import func, select

from artifex.evolution.capability_engine import analyze_role_capabilities
from artifex.evolution.capability_schema import CapabilityEvolutionConfig
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.data_source import DataSource
from artifex.models.evolution import RoleCapabilityProfileVersion
from artifex.models.extraction import Evidence, ExtractionRun
from artifex.models.import_task import CleanedJobPosting
from artifex.models.job import Job, JobSkillEvidence, JobVersion, JobVersionSkill
from artifex.models.occupation_field import OccupationField
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.skill import Skill
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.role_capability import RoleCapabilityRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope
from audit_postgres_migration_state import (
    _create_temporary_database,
    _drop_temporary_database,
    _run_alembic,
    _settings,
    local_migration_history,
)


ROLE_ID = "job_capability_e2e"
SKILL_ID = "skill_capability_e2e_python"


async def _exercise(database_name: str) -> dict[str, object]:
    settings = _settings().model_copy(update={"postgres_db": database_name})
    engine = create_postgres_engine(settings)
    factory = create_postgres_session_factory(
        engine,
        workspace_id=DEFAULT_WORKSPACE_ID,
    )
    try:
        async with factory() as session:
            set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
            session.add_all(
                [
                    OccupationField(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        code="platform_engineering",
                        display_name="平台工程",
                        status="published",
                    ),
                    DataSource(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        source_id="source_capability_a",
                        name="Capability Source A",
                        source_type="job_board",
                        trust_level="high",
                        status="active",
                    ),
                    DataSource(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        source_id="source_capability_b",
                        name="Capability Source B",
                        source_type="company_site",
                        trust_level="high",
                        status="active",
                    ),
                    Skill(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        skill_id=SKILL_ID,
                        name="Python",
                        normalized_name="python-capability-e2e",
                        category="software_development",
                        status="published",
                    ),
                ]
            )
            await session.commit()

        current_end = datetime(2026, 8, 1, 23, 59, 59, tzinfo=UTC)
        async with factory() as session:
            set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
            session.add(
                Job(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    job_id=ROLE_ID,
                    job_number="CAP-E2E-001",
                    identity_type="concept",
                    normalized_name="平台工程师 E2E",
                    field="platform_engineering",
                    level="intermediate",
                    status="published",
                    current_version=180,
                    published_version=180,
                )
            )
            await session.commit()

        async with factory() as session:
            set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
            for index in range(180):
                posting_id = f"raw_capability_{index:03d}"
                published_at = current_end - timedelta(days=179 - index)
                content_hash = sha256(posting_id.encode()).hexdigest()
                source_id = f"source_capability_{'a' if index % 2 == 0 else 'b'}"
                session.add(
                    RawJobPosting(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        raw_posting_id=posting_id,
                        source_id=source_id,
                        external_id=f"external-{index:03d}",
                        title="平台工程师",
                        company=f"company_{index % 30:02d}",
                        raw_text="负责 Python 平台开发。",
                        content_hash=content_hash,
                        published_at=published_at,
                        collected_at=published_at,
                        processing_status="completed",
                    )
                )
            await session.commit()

        async with factory() as session:
            set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
            for index in range(180):
                posting_id = f"raw_capability_{index:03d}"
                cleaned_id = f"cleaned_capability_{index:03d}"
                version_id = f"job_version_capability_{index:03d}"
                published_at = current_end - timedelta(days=179 - index)
                content_hash = sha256(posting_id.encode()).hexdigest()
                session.add_all(
                    [
                        CleanedJobPosting(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            cleaned_posting_id=cleaned_id,
                            raw_posting_id=posting_id,
                            content_hash=content_hash,
                            canonical_raw_posting_id=None,
                            dedup_status="canonical",
                            cleaning_result={"text": "负责 Python 平台开发。"},
                        ),
                        JobVersion(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            job_version_id=version_id,
                            job_id=ROLE_ID,
                            version=index + 1,
                            job_name="平台工程师 E2E",
                            definition="负责平台工程。",
                            confidence=0.95,
                            review_status="published",
                            published_at=published_at,
                        ),
                    ]
                )
            await session.commit()

        async with factory() as session:
            set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
            for index in range(180):
                posting_id = f"raw_capability_{index:03d}"
                cleaned_id = f"cleaned_capability_{index:03d}"
                version_id = f"job_version_capability_{index:03d}"
                extraction_id = f"extraction_capability_{index:03d}"
                session.add(
                    ExtractionRun(
                        workspace_id=DEFAULT_WORKSPACE_ID,
                        extraction_id=extraction_id,
                        raw_posting_id=posting_id,
                        cleaned_posting_id=cleaned_id,
                        job_version_id=version_id,
                        model_name="stealth/ox-alpha",
                        prompt_version="job-extraction/fixture",
                        schema_version="1.3.0",
                        extraction_fingerprint=sha256(
                            extraction_id.encode()
                        ).hexdigest(),
                        normalizer_version="skill-normalizer/fixture",
                        status="succeeded",
                        parsed_result={"schema_version": "1.3.0"},
                    )
                )
            await session.commit()

        async with factory() as session:
            set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
            # Last 20 postings intentionally have no Skill relation.  They must
            # remain in the denominator and reduce current prevalence.
            for index in range(160):
                posting_id = f"raw_capability_{index:03d}"
                cleaned_id = f"cleaned_capability_{index:03d}"
                version_id = f"job_version_capability_{index:03d}"
                extraction_id = f"extraction_capability_{index:03d}"
                version_skill_id = f"jvs_capability_{index:03d}"
                evidence_id = f"evidence_capability_{index:03d}"
                session.add_all(
                    [
                        JobVersionSkill(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            job_version_skill_id=version_skill_id,
                            job_version_id=version_id,
                            skill_id=SKILL_ID,
                            requirement_type="required",
                            weight=0.9,
                            confidence=0.95,
                        ),
                        Evidence(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            evidence_id=evidence_id,
                            extraction_id=extraction_id,
                            raw_posting_id=posting_id,
                            cleaned_posting_id=cleaned_id,
                            segment_id=f"segment_{index:03d}",
                            text_span="使用 Python 开发平台服务。",
                            source_text="使用 Python 开发平台服务。",
                            source_order=0,
                            confidence=0.95,
                            extractor_version="fixture",
                        ),
                        JobSkillEvidence(
                            workspace_id=DEFAULT_WORKSPACE_ID,
                            job_version_skill_id=version_skill_id,
                            evidence_id=evidence_id,
                        ),
                    ]
                )
            await session.commit()

        baseline_start = current_end - timedelta(days=179)
        baseline_end = current_end - timedelta(days=90)
        current_start = current_end - timedelta(days=89)
        async with factory() as session:
            set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
            repository = RoleCapabilityRepository(session)
            source = await repository.load_analysis_input(
                job_id=ROLE_ID,
                baseline_start=baseline_start,
                current_end=current_end,
                source_ids=None,
            )
            assert source is not None
            assert len(source.observations) == 180
            assert sum(not item.skills for item in source.observations) == 20
            config = CapabilityEvolutionConfig()
            analysis = analyze_role_capabilities(
                source.observations,
                role_id=ROLE_ID,
                role_name=source.job_name,
                baseline_start=baseline_start,
                baseline_end=baseline_end,
                current_start=current_start,
                current_end=current_end,
                policies=source.policies,
                previous_items=source.previous_items,
                config=config,
            )
            assert analysis.diagnostics.ready
            candidate = next(
                item for item in analysis.items if item.item_id == SKILL_ID
            )
            assert candidate.publishable
            await repository.save_analysis(
                evolution_id="evol_capability_postgres_e2e",
                workspace_id=DEFAULT_WORKSPACE_ID,
                source_ids=(),
                base_job_version=1,
                min_confidence=0.75,
                analysis=analysis,
                config=config,
            )
            await session.commit()

        async with factory() as session:
            set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
            repository = RoleCapabilityRepository(session)
            run = await repository.get_latest_run(ROLE_ID)
            assert run is not None
            approved_id = next(
                item.candidate_id for item in run.candidates if item.item_id == SKILL_ID
            )
            versions_before = await session.scalar(
                select(func.count()).select_from(JobVersion)
            )
            skills_before = await session.scalar(
                select(func.count()).select_from(JobVersionSkill)
            )
            profile = await repository.publish_profile(
                job_id=ROLE_ID,
                evolution_id=run.evolution_id,
                reviewer="postgres-e2e",
                approved_candidate_ids=(approved_id,),
                rejected_candidate_ids=(),
                review_note="validate separate profile publication",
            )
            assert profile is not None and profile.version == 1
            await session.commit()

        async with factory() as session:
            set_workspace_scope(session, DEFAULT_WORKSPACE_ID)
            repository = RoleCapabilityRepository(session)
            run = await repository.get_latest_run(ROLE_ID)
            assert run is not None
            approved_id = next(
                item.candidate_id for item in run.candidates if item.item_id == SKILL_ID
            )
            repeated = await repository.publish_profile(
                job_id=ROLE_ID,
                evolution_id=run.evolution_id,
                reviewer="postgres-e2e",
                approved_candidate_ids=(approved_id,),
                rejected_candidate_ids=(),
                review_note="idempotency replay",
            )
            assert repeated is not None and repeated.version == 1
            versions_after = await session.scalar(
                select(func.count()).select_from(JobVersion)
            )
            skills_after = await session.scalar(
                select(func.count()).select_from(JobVersionSkill)
            )
            profile_count = await session.scalar(
                select(func.count()).select_from(RoleCapabilityProfileVersion)
            )
            latest_profile = await repository.get_latest_profile(ROLE_ID)
            assert versions_before == versions_after == 180
            assert skills_before == skills_after == 160
            assert profile_count == 1
            assert latest_profile is not None and len(latest_profile.items) == 1
            return {
                "passed": True,
                "observations": len(source.observations),
                "zero_skill_denominator_postings": 20,
                "analysis_ready": analysis.diagnostics.ready,
                "candidate_prevalence": candidate.current.prevalence,
                "job_versions_before": versions_before,
                "job_versions_after": versions_after,
                "job_version_skills_before": skills_before,
                "job_version_skills_after": skills_after,
                "profile_versions": profile_count,
                "profile_items": len(latest_profile.items),
                "idempotent_replay_version": repeated.version,
            }
    finally:
        await engine.dispose()


def main() -> None:
    settings = _settings()
    database_name = f"artifex_migration_audit_{uuid4().hex[:12]}"
    _create_temporary_database(settings, database_name)
    try:
        _run_alembic(database_name, "upgrade", "head")
        report = asyncio.run(_exercise(database_name))
        report["temporary_database"] = "created_and_dropped"
        heads, _, _ = local_migration_history()
        report["migration_head"] = ",".join(heads)
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    finally:
        _drop_temporary_database(settings, database_name)


if __name__ == "__main__":
    os.environ.setdefault("ARTIFEX_LOG_FILE_ENABLED", "false")
    main()
