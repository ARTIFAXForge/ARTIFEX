MATCH (job:Job {workspace_id: $workspace_id, job_id: $job_id})
OPTIONAL MATCH (job)-[:BELONGS_TO_FIELD]->
               (field:Field {workspace_id: $workspace_id})
RETURN properties(job) AS job,
       properties(field) AS field
