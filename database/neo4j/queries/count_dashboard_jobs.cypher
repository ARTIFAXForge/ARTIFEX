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
RETURN count(job) AS job_count
