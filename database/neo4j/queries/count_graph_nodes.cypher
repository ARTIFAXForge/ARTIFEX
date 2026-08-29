MATCH (job:Job {workspace_id: $workspace_id})
OPTIONAL MATCH (job)-[:REQUIRES|PREFERS]->
               (skill:Skill {workspace_id: $workspace_id})
OPTIONAL MATCH (field:Field {workspace_id: $workspace_id})
OPTIONAL MATCH (evidence:Evidence {workspace_id: $workspace_id})
OPTIONAL MATCH (source:Source {workspace_id: $workspace_id})
RETURN count(DISTINCT job) AS job_count,
       count(DISTINCT skill) AS skill_count,
       count(DISTINCT field) AS field_count,
       count(DISTINCT evidence) AS evidence_count,
       count(DISTINCT source) AS source_count
