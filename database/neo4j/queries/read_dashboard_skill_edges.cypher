MATCH (job:Job {workspace_id: $workspace_id})
WHERE job.job_id IN $job_ids
MATCH (job)-[relationship:REQUIRES|PREFERS]->
      (skill:Skill {workspace_id: $workspace_id})
WHERE $category IS NULL OR skill.category = $category
RETURN job.job_id AS job_id,
       type(relationship) AS relationship_type,
       properties(relationship) AS relationship,
       properties(skill) AS skill
ORDER BY job.job_id,
         type(relationship),
         coalesce(skill.normalized_name, skill.name, ''),
         skill.skill_id
LIMIT $skill_edge_fetch_limit
