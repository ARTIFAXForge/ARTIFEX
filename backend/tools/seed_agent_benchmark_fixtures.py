"""Create the deterministic ARTIFEX Agent Benchmark live Fixture.

The script is intentionally additive and idempotent.  It copies two existing
published jobs from the default catalog into an isolated benchmark Workspace;
the Agent session/run/checkpoint are created later by the real control plane.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import selectors

import psycopg

from artifex.core.settings import Settings
from artifex.storage.postgres import create_postgres_conninfo


WORKSPACE = "workspace_jobs_v1"
ORG = "org_agent_benchmark_v1"
OWNER = "user_agent_benchmark_owner"
REVIEWER = "user_agent_benchmark_reviewer"
ANALYST = "user_agent_benchmark_analyst"
SOURCE = "src_benchmark_jobs_001"
RESUME = "resume_benchmark_ready_001"
RESUME_PARSE_RUN = "parse_benchmark_ready_001"
RESUME_SKILL = "resume_skill_benchmark_python"


async def seed(env_file: Path) -> None:
    settings = Settings(_env_file=env_file)
    conninfo = create_postgres_conninfo(settings)
    async with await psycopg.AsyncConnection.connect(conninfo) as conn:
        async with conn.transaction():
            await conn.execute(
                """INSERT INTO users (user_id,email,email_normalized,display_name,created_via,status)
                VALUES
                (%s,%s,%s,%s,'agent_benchmark_fixture','active'),
                (%s,%s,%s,%s,'agent_benchmark_fixture','active'),
                (%s,%s,%s,%s,'agent_benchmark_fixture','active')
                ON CONFLICT (user_id) DO UPDATE SET display_name=EXCLUDED.display_name,
                  status=EXCLUDED.status""",
                (
                    OWNER,
                    "benchmark-owner@artifex.local",
                    "benchmark-owner@artifex.local",
                    "基准测试负责人",
                    REVIEWER,
                    "benchmark-reviewer@artifex.local",
                    "benchmark-reviewer@artifex.local",
                    "基准测试审批人",
                    ANALYST,
                    "benchmark-analyst@artifex.local",
                    "benchmark-analyst@artifex.local",
                    "基准测试分析员",
                ),
            )
            await conn.execute(
                """INSERT INTO organizations (organization_id,name,slug,created_by_user_id)
                VALUES (%s,%s,%s,%s) ON CONFLICT (organization_id) DO NOTHING""",
                (ORG, "ARTIFEX Agent Benchmark V1", "org-agent-benchmark-v1", OWNER),
            )
            await conn.execute(
                """INSERT INTO organization_memberships (organization_id,user_id)
                VALUES (%s,%s),(%s,%s),(%s,%s)
                ON CONFLICT DO NOTHING""",
                (ORG, OWNER, ORG, REVIEWER, ORG, ANALYST),
            )
            await conn.execute(
                """INSERT INTO workspaces (workspace_id,organization_id,name,slug,reviewer_can_run_agent)
                VALUES (%s,%s,%s,%s,true)
                ON CONFLICT (workspace_id) DO UPDATE SET reviewer_can_run_agent=true""",
                (WORKSPACE, ORG, "ARTIFEX Agent Benchmark V1", "agent-benchmark-v1"),
            )
            await conn.execute(
                """INSERT INTO workspace_memberships (workspace_id,user_id,role)
                VALUES (%s,%s,'owner'),(%s,%s,'reviewer'),(%s,%s,'analyst')
                ON CONFLICT (workspace_id,user_id) DO UPDATE SET role=EXCLUDED.role""",
                (WORKSPACE, OWNER, WORKSPACE, REVIEWER, WORKSPACE, ANALYST),
            )
            await conn.execute(
                """INSERT INTO occupation_fields (workspace_id,code,display_name,description,status)
                VALUES
                (%s,'artificial_intelligence','人工智能','基准测试人工智能职业领域','published'),
                (%s,'data_analytics','数据分析','基准测试数据分析职业领域','published')
                ON CONFLICT (workspace_id,code) DO UPDATE SET
                  display_name=EXCLUDED.display_name,
                  description=EXCLUDED.description,
                  status='published'""",
                (WORKSPACE, WORKSPACE),
            )
            await conn.execute(
                """INSERT INTO data_sources
                (source_id,workspace_id,name,source_type,base_url,allowed_domains,crawl_enabled,
                 crawl_interval_seconds,license,trust_level,description,status,health_score,consecutive_failures)
                VALUES (%s,%s,%s,'manual',%s,'[]'::jsonb,false,3600,%s,'high',%s,'active',1,0)
                ON CONFLICT (source_id) DO UPDATE SET status='active', trust_level='high'""",
                (
                    SOURCE,
                    WORKSPACE,
                    "Benchmark Jobs Fixture",
                    "https://fixture.invalid/jobs",
                    "ARTIFEX-Benchmark-Fixture",
                    "仅用于 Agent Benchmark 的隔离职位数据源",
                ),
            )
            await conn.execute(
                """INSERT INTO skills (skill_id,workspace_id,name,normalized_name,category,description,status)
                VALUES
                ('skill_benchmark_python',%s,'Python','python','software_development','基准测试 Python 技能','published'),
                ('skill_benchmark_sql',%s,'SQL','sql','software_development','基准测试 SQL 技能','published')
                ON CONFLICT (skill_id) DO UPDATE SET status='published'""",
                (WORKSPACE, WORKSPACE),
            )
            await conn.execute(
                """INSERT INTO jobs
                (job_id,workspace_id,job_number,identity_type,normalized_name,field,level,status,current_version,published_version,note)
                VALUES
                ('job_benchmark_python',%s,'BENCHMARK-0001','concept','Python 后端工程师','artificial_intelligence','intermediate','published',1,1,'Fixture: Python tool selection'),
                ('job_benchmark_data',%s,'BENCHMARK-0002','concept','数据分析工程师','data_analytics','junior','published',1,1,'Fixture: SQL argument validation')
                ON CONFLICT (job_id) DO UPDATE SET status='published',current_version=1,published_version=1""",
                (WORKSPACE, WORKSPACE),
            )
            await conn.execute(
                """INSERT INTO job_versions
                (job_version_id,workspace_id,job_id,version,job_name,definition,confidence,review_status,change_reason,published_at)
                VALUES
                ('jobver_benchmark_python',%s,'job_benchmark_python',1,'Python 后端工程师','负责 Python 服务开发、接口维护和自动化测试。',0.99,'published','Agent Benchmark Fixture',now()),
                ('jobver_benchmark_data',%s,'job_benchmark_data',1,'数据分析工程师','负责 SQL 查询、数据质量检查和分析报告。',0.99,'published','Agent Benchmark Fixture',now())
                ON CONFLICT (job_version_id) DO UPDATE SET review_status='published'""",
                (WORKSPACE, WORKSPACE),
            )
            await conn.execute(
                """INSERT INTO job_version_skills
                (job_version_skill_id,workspace_id,job_version_id,skill_id,requirement_type,weight,confidence)
                VALUES
                ('jobverskill_benchmark_python',%s,'jobver_benchmark_python','skill_benchmark_python','required',1,0.99),
                ('jobverskill_benchmark_sql',%s,'jobver_benchmark_data','skill_benchmark_sql','required',1,0.99)
                ON CONFLICT (job_version_skill_id) DO NOTHING""",
                (WORKSPACE, WORKSPACE),
            )
            await conn.execute(
                """INSERT INTO resumes
                (resume_id,workspace_id,original_file_name,declared_content_type,
                 detected_content_type,file_size,file_sha256,object_key)
                VALUES (%s,%s,'benchmark-candidate.txt','text/plain','text/plain',
                        64,%s,'agent-benchmark/resume-ready-001.txt')
                ON CONFLICT (resume_id) DO UPDATE SET
                  workspace_id=EXCLUDED.workspace_id,
                  original_file_name=EXCLUDED.original_file_name,
                  declared_content_type=EXCLUDED.declared_content_type,
                  detected_content_type=EXCLUDED.detected_content_type,
                  file_size=EXCLUDED.file_size,
                  file_sha256=EXCLUDED.file_sha256,
                  deleted_at=NULL,purge_after=NULL""",
                (RESUME, WORKSPACE, "a" * 64),
            )
            await conn.execute(
                """INSERT INTO resume_skills
                (resume_skill_id,workspace_id,name,normalized_name,category,
                 description,source,is_active)
                VALUES (%s,%s,'Python','python_benchmark_resume',
                        'software_development','基准测试简历 Python 技能',
                        'agent_benchmark_fixture',true)
                ON CONFLICT (resume_skill_id) DO UPDATE SET
                  is_active=true,merged_into_skill_id=NULL""",
                (RESUME_SKILL, WORKSPACE),
            )
            await conn.execute(
                """INSERT INTO resume_parse_runs
                (parse_run_id,workspace_id,resume_id,run_no,status,attempt_count,
                 stage,progress,completed_stages,state_version,skill_review_mode,
                 source_object_key,source_file_name,source_content_type,
                 source_file_sha256,source_file_size,
                 cleaning_result,cleaned_content_hash,model_name,parser_version,
                 prompt_version,schema_version,extractor_version,
                 extraction_fingerprint,parsed_result,overall_confidence,finished_at)
                VALUES (%s,%s,%s,1,'succeeded',1,'completed',1,
                        '[\"queued\",\"completed\"]'::jsonb,1,'auto',
                        'agent-benchmark/resume-ready-001.txt',
                        'benchmark-candidate.txt','text/plain',%s,64,
                        '{\"segments\":[]}'::jsonb,%s,
                        'agent-benchmark-fixture','1','1','1','1',%s,
                        '{}'::jsonb,1,now())
                ON CONFLICT (parse_run_id) DO UPDATE SET
                  status='succeeded',stage='completed',progress=1,
                  completed_stages=EXCLUDED.completed_stages,
                  locked_by=NULL,locked_until=NULL,error_code=NULL,error_message=NULL,
                  source_object_key=EXCLUDED.source_object_key,
                  source_file_name=EXCLUDED.source_file_name,
                  source_content_type=EXCLUDED.source_content_type,
                  source_file_sha256=EXCLUDED.source_file_sha256,
                  source_file_size=EXCLUDED.source_file_size,
                  cleaning_result=EXCLUDED.cleaning_result,
                  cleaned_content_hash=EXCLUDED.cleaned_content_hash,
                  parsed_result=EXCLUDED.parsed_result,
                  extraction_fingerprint=EXCLUDED.extraction_fingerprint,
                  overall_confidence=1,finished_at=now()""",
                (
                    RESUME_PARSE_RUN,
                    WORKSPACE,
                    RESUME,
                    "a" * 64,
                    "b" * 64,
                    "c" * 64,
                ),
            )
            await conn.execute(
                """INSERT INTO resume_run_skills
                (resume_run_skill_id,workspace_id,parse_run_id,source_skill_index,
                 resume_skill_id,canonical_skill_id,extracted_name,normalized_name,
                 extracted_category,confidence,evidence_segment_ids,
                 resolution_status,resolution_method)
                VALUES ('runskill_benchmark_python',%s,%s,0,%s,
                        'skill_benchmark_python','Python','python',
                        'software_development',1,'[]'::jsonb,
                        'resolved','exact_name')
                ON CONFLICT (resume_run_skill_id) DO UPDATE SET
                  resume_skill_id=EXCLUDED.resume_skill_id,
                  canonical_skill_id=EXCLUDED.canonical_skill_id,
                  confidence=1,resolution_status='resolved',
                  resolution_method='exact_name'""",
                (WORKSPACE, RESUME_PARSE_RUN, RESUME_SKILL),
            )
        async with conn.cursor() as cur:
            await cur.execute(
                """SELECT %s AS workspace_id,
                (SELECT count(*) FROM users WHERE user_id IN (%s,%s,%s)) AS actors,
                (SELECT count(*) FROM data_sources WHERE source_id=%s) AS data_sources,
                (SELECT count(*) FROM jobs WHERE workspace_id=%s) AS jobs,
                (SELECT count(*) FROM job_versions WHERE workspace_id=%s) AS versions,
                (SELECT count(*) FROM resumes WHERE resume_id=%s) AS resumes,
                (SELECT count(*) FROM resume_parse_runs WHERE parse_run_id=%s
                  AND status='succeeded') AS parsed_resumes""",
                (
                    WORKSPACE,
                    OWNER,
                    REVIEWER,
                    ANALYST,
                    SOURCE,
                    WORKSPACE,
                    WORKSPACE,
                    RESUME,
                    RESUME_PARSE_RUN,
                ),
            )
            print(await cur.fetchone())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()
    asyncio.run(
        seed(args.env_file),
        loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
    )
