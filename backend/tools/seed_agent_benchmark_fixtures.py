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
                (OWNER,"benchmark-owner@artifex.local","benchmark-owner@artifex.local","基准测试负责人",
                 REVIEWER,"benchmark-reviewer@artifex.local","benchmark-reviewer@artifex.local","基准测试审批人",
                 ANALYST,"benchmark-analyst@artifex.local","benchmark-analyst@artifex.local","基准测试分析员"),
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
                SELECT %s,code,display_name,description,status FROM occupation_fields
                WHERE workspace_id='ws_default' AND code IN ('artificial_intelligence','data_analytics')
                ON CONFLICT (workspace_id,code) DO NOTHING""",
                (WORKSPACE,),
            )
            await conn.execute(
                """INSERT INTO data_sources
                (source_id,workspace_id,name,source_type,base_url,allowed_domains,crawl_enabled,
                 crawl_interval_seconds,license,trust_level,description,status,health_score,consecutive_failures)
                VALUES (%s,%s,%s,'manual',%s,'[]'::jsonb,false,3600,%s,'high',%s,'active',1,0)
                ON CONFLICT (source_id) DO UPDATE SET status='active', trust_level='high'""",
                (SOURCE, WORKSPACE, "Benchmark Jobs Fixture", "https://fixture.invalid/jobs",
                 "ARTIFEX-Benchmark-Fixture", "仅用于 Agent Benchmark 的隔离职位数据源"),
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
        async with conn.cursor() as cur:
            await cur.execute(
                """SELECT %s AS workspace_id,
                (SELECT count(*) FROM users WHERE user_id IN (%s,%s,%s)) AS actors,
                (SELECT count(*) FROM data_sources WHERE source_id=%s) AS data_sources,
                (SELECT count(*) FROM jobs WHERE workspace_id=%s) AS jobs,
                (SELECT count(*) FROM job_versions WHERE workspace_id=%s) AS versions""",
                (WORKSPACE, OWNER, REVIEWER, ANALYST, SOURCE, WORKSPACE, WORKSPACE),
            )
            print(await cur.fetchone())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()
    asyncio.run(seed(args.env_file), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))
