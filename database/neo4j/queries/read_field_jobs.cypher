MATCH (job:Job)-[:BELONGS_TO_FIELD]->(field:Field {code: $field_code})
RETURN properties(job) AS job
ORDER BY job.normalized_name
