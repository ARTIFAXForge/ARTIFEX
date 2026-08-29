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
MATCH (job)-[relationship:BELONGS_TO_FIELD]->
      (field_node:Field {workspace_id: $workspace_id})
RETURN count(relationship) AS field_edge_count,
       count(DISTINCT field_node) AS field_count
