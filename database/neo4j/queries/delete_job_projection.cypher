MATCH (job:Job {
    workspace_id: $workspace_id,
    job_id: $job_id,
    job_version_id: $job_version_id
})
DETACH DELETE job
