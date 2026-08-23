MATCH (job:Job {
    workspace_id: $workspace_id,
    status: 'published'
})
WHERE job.normalized_name CONTAINS $name_query
  AND (size($levels) = 0 OR job.level IN $levels)
RETURN job.job_id AS job_id,
       job.job_version_id AS job_version_id,
       job.projection_revision AS projection_revision
ORDER BY CASE
             WHEN job.normalized_name = $name_query THEN 0
             WHEN job.normalized_name STARTS WITH $name_query THEN 1
             ELSE 2
         END,
         job.published_at DESC,
         job.job_id
LIMIT $candidate_limit
