MATCH (job:Job {workspace_id: $workspace_id})-[:BELONGS_TO_FIELD]->
      (field:Field {workspace_id: $workspace_id, code: $field_code})
RETURN properties(job) AS job
ORDER BY job.normalized_name
