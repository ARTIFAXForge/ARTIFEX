MATCH (job:Job {workspace_id: $workspace_id, job_id: $job_id})
      -[rel:REQUIRES|PREFERS]->(skill:Skill {workspace_id: $workspace_id})
RETURN properties(rel) AS relationship,
       properties(skill) AS skill,
       type(rel) AS rel_type
ORDER BY rel.edge_id
