CREATE CONSTRAINT artifex_job_job_id_unique IF NOT EXISTS
FOR (node:Job)
REQUIRE node.job_id IS UNIQUE;

CREATE CONSTRAINT artifex_skill_skill_id_unique IF NOT EXISTS
FOR (node:Skill)
REQUIRE node.skill_id IS UNIQUE;

CREATE CONSTRAINT artifex_field_name_unique IF NOT EXISTS
FOR (node:Field)
REQUIRE node.name IS UNIQUE;

CREATE CONSTRAINT artifex_source_source_id_unique IF NOT EXISTS
FOR (node:Source)
REQUIRE node.source_id IS UNIQUE;

CREATE CONSTRAINT artifex_evidence_evidence_id_unique IF NOT EXISTS
FOR (node:Evidence)
REQUIRE node.evidence_id IS UNIQUE;
