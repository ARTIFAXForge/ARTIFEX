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
MATCH (job)-[relationship:REQUIRES|PREFERS]->
      (skill:Skill {workspace_id: $workspace_id})
WHERE $category IS NULL OR skill.category = $category
RETURN count(DISTINCT skill) AS skill_count,
       count(relationship) AS skill_edge_count,
       count(CASE WHEN type(relationship) = 'REQUIRES' THEN 1 END)
           AS required_edge_count,
       count(CASE WHEN type(relationship) = 'PREFERS' THEN 1 END)
           AS preferred_edge_count
