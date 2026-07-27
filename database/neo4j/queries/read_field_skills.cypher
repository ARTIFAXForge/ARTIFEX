MATCH (job:Job)-[:BELONGS_TO_FIELD]->(field:Field {code: $field_code})
MATCH (job)-[rel:REQUIRES|PREFERS]->(skill:Skill)
RETURN properties(rel) AS relationship,
       properties(skill) AS skill,
       type(rel) AS rel_type,
       job.job_id AS job_id
ORDER BY job.normalized_name, rel.edge_id
