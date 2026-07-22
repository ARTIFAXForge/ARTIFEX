MATCH (job:Job {job_id: $job_id})
DETACH DELETE job
