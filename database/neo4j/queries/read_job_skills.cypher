MATCH (job:Job {job_id: $job_id})-[rel:REQUIRES|PREFERS]->(skill:Skill)
RETURN properties(rel) AS relationship,
       properties(skill) AS skill,
       type(rel) AS rel_type
ORDER BY rel.edge_id
