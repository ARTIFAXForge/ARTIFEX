UNWIND $field_codes AS requested_field_code
MATCH (field:Field {
    workspace_id: $workspace_id,
    code: requested_field_code
})<-[:BELONGS_TO_FIELD]-(job:Job {
    workspace_id: $workspace_id,
    status: 'published'
})
WITH DISTINCT job
WHERE (size($job_ids) = 0 OR job.job_id IN $job_ids)
  AND (size($levels) = 0 OR job.level IN $levels)
  AND (
        $name_query IS NULL
        OR job.normalized_name CONTAINS $name_query
      )
RETURN job.job_id AS job_id,
       job.job_version_id AS job_version_id,
       job.projection_revision AS projection_revision
ORDER BY CASE
             WHEN $name_query IS NULL THEN 0
             WHEN job.normalized_name = $name_query THEN 0
             WHEN job.normalized_name STARTS WITH $name_query THEN 1
             ELSE 2
         END,
         job.published_at DESC,
         job.job_id
LIMIT $candidate_limit
