MATCH (job:Job {workspace_id: $workspace_id})
WHERE ($field IS NULL OR job.field = $field)
  AND ($level IS NULL OR job.level = $level)
  AND (
    $category IS NULL OR EXISTS {
      MATCH (job)-[:REQUIRES|PREFERS]->(category_skill:Skill {
        workspace_id: $workspace_id,
        category: $category
      })
    }
  )
OPTIONAL MATCH (job)-[field_relationship:BELONGS_TO_FIELD]->
               (field_node:Field {workspace_id: $workspace_id})
RETURN properties(job) AS job,
       properties(field_node) AS field,
       properties(field_relationship) AS relationship
ORDER BY coalesce(job.field, ''),
         coalesce(job.normalized_name, job.name, ''),
         job.job_id
SKIP $job_offset
LIMIT $job_fetch_limit
