// artifex: require-default-workspace-only
// Restoring global uniqueness is safe only before non-default tenant data exists.
DROP CONSTRAINT artifex_evidence_workspace_evidence_id_unique IF EXISTS;

DROP CONSTRAINT artifex_source_workspace_source_id_unique IF EXISTS;

DROP CONSTRAINT artifex_field_workspace_code_unique IF EXISTS;

DROP CONSTRAINT artifex_skill_workspace_skill_id_unique IF EXISTS;

DROP CONSTRAINT artifex_job_workspace_job_id_unique IF EXISTS;

CREATE CONSTRAINT artifex_job_job_id_unique IF NOT EXISTS
FOR (node:Job)
REQUIRE node.job_id IS UNIQUE;

CREATE CONSTRAINT artifex_skill_skill_id_unique IF NOT EXISTS
FOR (node:Skill)
REQUIRE node.skill_id IS UNIQUE;

CREATE CONSTRAINT artifex_field_code_unique IF NOT EXISTS
FOR (node:Field)
REQUIRE node.code IS UNIQUE;

CREATE CONSTRAINT artifex_source_source_id_unique IF NOT EXISTS
FOR (node:Source)
REQUIRE node.source_id IS UNIQUE;

CREATE CONSTRAINT artifex_evidence_evidence_id_unique IF NOT EXISTS
FOR (node:Evidence)
REQUIRE node.evidence_id IS UNIQUE;
