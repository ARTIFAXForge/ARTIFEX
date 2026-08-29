MATCH (job:Job {workspace_id: $workspace_id})-[:BELONGS_TO_FIELD]->
      (field:Field {workspace_id: $workspace_id, code: $field_code})
MATCH (job)-[rel:REQUIRES|PREFERS]->(skill:Skill {workspace_id: $workspace_id})
RETURN properties(rel) AS relationship,
       properties(skill) AS skill,
       type(rel) AS rel_type,
       job.job_id AS job_id
ORDER BY job.normalized_name, rel.edge_id
