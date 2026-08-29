// 每个岗位先在子查询里取自己最重要的若干条技能边（per-job floor），再叠加全局上限。
// 只有全局 LIMIT 时，排序靠后的岗位会一条技能边都拿不到，前端就会画出
// 「这些岗位没有硬技能要求」的假图。
MATCH (job:Job {workspace_id: $workspace_id})
WHERE job.job_id IN $job_ids
CALL (job) {
    MATCH (job)-[relationship:REQUIRES|PREFERS]->
          (skill:Skill {workspace_id: $workspace_id})
    WHERE $category IS NULL OR skill.category = $category
    RETURN relationship, skill
    ORDER BY CASE type(relationship) WHEN 'REQUIRES' THEN 0 ELSE 1 END,
             coalesce(relationship.weight, 0.0) DESC,
             coalesce(relationship.confidence, 0.0) DESC,
             coalesce(skill.normalized_name, skill.name, ''),
             skill.skill_id
    LIMIT $per_job_edge_fetch_limit
}
WITH job,
     relationship,
     skill,
     count {
       (job)-[:REQUIRES|PREFERS]->(counted_skill:Skill {
         workspace_id: $workspace_id
       })
       WHERE $category IS NULL OR counted_skill.category = $category
     } AS job_skill_edge_total
RETURN job.job_id AS job_id,
       type(relationship) AS relationship_type,
       properties(relationship) AS relationship,
       properties(skill) AS skill,
       job_skill_edge_total AS job_skill_edge_total
ORDER BY job.job_id,
         CASE type(relationship) WHEN 'REQUIRES' THEN 0 ELSE 1 END,
         coalesce(relationship.weight, 0.0) DESC,
         coalesce(relationship.confidence, 0.0) DESC,
         coalesce(skill.normalized_name, skill.name, ''),
         skill.skill_id
LIMIT $skill_edge_fetch_limit
