UNWIND $skill_ids AS requested_skill_id
MATCH (skill:Skill {
    workspace_id: $workspace_id,
    skill_id: requested_skill_id
})
MATCH (job:Job {
    workspace_id: $workspace_id,
    status: 'published'
})-[relation:REQUIRES|PREFERS]->(skill)
WHERE (
        $skill_requirement = 'any'
        OR ($skill_requirement = 'required' AND type(relation) = 'REQUIRES')
        OR ($skill_requirement = 'preferred' AND type(relation) = 'PREFERS')
      )
WITH job, count(DISTINCT requested_skill_id) AS matched_skill_count
WHERE ($skill_match = 'any' OR matched_skill_count = size($skill_ids))
  AND (size($job_ids) = 0 OR job.job_id IN $job_ids)
  AND (size($levels) = 0 OR job.level IN $levels)
  AND (
        $name_query IS NULL
        OR job.normalized_name CONTAINS $name_query
      )
  AND (
        size($field_codes) = 0
        OR EXISTS {
            MATCH (job)-[:BELONGS_TO_FIELD]->(field:Field {
                workspace_id: $workspace_id
            })
            WHERE field.code IN $field_codes
        }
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
