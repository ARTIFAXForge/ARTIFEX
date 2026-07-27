MATCH (job:Job {job_id: $job_id})
OPTIONAL MATCH (job)-[:BELONGS_TO_FIELD]->(field:Field)
RETURN properties(job) AS job,
       properties(field) AS field
