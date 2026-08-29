// 跨类型服务端搜索：Job / Field / Skill 各走一个带标签的索引锚点，
// 排名（精确 > 前缀 > 包含 > 正文）、排序与分页全部在 Cypher 内完成。
// Skill 的别名命中由调用方从 PostgreSQL skill_aliases 解析后经
// $alias_skill_ids / $alias_ranks 传入，命中别名时 matched_on = 'alias'。
CALL () {
    MATCH (job:Job {workspace_id: $workspace_id})
    WHERE 'Job' IN $node_kinds
      AND $category IS NULL
      AND ($field IS NULL OR job.field = $field)
      AND ($level IS NULL OR job.level = $level)
      AND (
        $q IS NULL
        OR coalesce(job.normalized_name, '') CONTAINS $q
        OR toLower(coalesce(job.name, '')) CONTAINS $q
        OR toLower(coalesce(job.definition, '')) CONTAINS $q
      )
    WITH job,
         coalesce(job.normalized_name, toLower(coalesce(job.name, ''))) AS sort_key,
         coalesce(job.normalized_name, '') + ' ' + toLower(coalesce(job.name, ''))
             AS match_text
    RETURN job AS node,
           'Job' AS kind,
           sort_key,
           CASE
               WHEN $q IS NULL THEN 4
               WHEN sort_key = $q THEN 0
               WHEN sort_key STARTS WITH $q THEN 1
               WHEN match_text CONTAINS $q THEN 2
               ELSE 3
           END AS rank,
           CASE
               WHEN $q IS NULL OR match_text CONTAINS $q THEN 'name'
               ELSE 'text'
           END AS matched_on
    UNION ALL
    MATCH (field_node:Field {workspace_id: $workspace_id})
    WHERE 'Field' IN $node_kinds
      AND $category IS NULL
      AND $level IS NULL
      AND ($field IS NULL OR field_node.code = $field)
      AND ($q IS NULL OR toLower(field_node.code) CONTAINS $q)
    WITH field_node,
         toLower(field_node.code) AS sort_key
    RETURN field_node AS node,
           'Field' AS kind,
           sort_key,
           CASE
               WHEN $q IS NULL THEN 4
               WHEN sort_key = $q THEN 0
               WHEN sort_key STARTS WITH $q THEN 1
               ELSE 2
           END AS rank,
           'code' AS matched_on
    UNION ALL
    MATCH (skill:Skill {workspace_id: $workspace_id})
    WHERE 'Skill' IN $node_kinds
      AND $field IS NULL
      AND $level IS NULL
      AND ($category IS NULL OR skill.category = $category)
      AND (
        $q IS NULL
        OR coalesce(skill.normalized_name, '') CONTAINS $q
        OR toLower(coalesce(skill.name, '')) CONTAINS $q
        OR toLower(coalesce(skill.description, '')) CONTAINS $q
        OR skill.skill_id IN $alias_skill_ids
      )
    WITH skill,
         coalesce(skill.normalized_name, toLower(coalesce(skill.name, '')))
             AS sort_key,
         coalesce(skill.normalized_name, '') + ' '
             + toLower(coalesce(skill.name, '')) AS match_text,
         coalesce($alias_ranks[skill.skill_id], 9) AS alias_rank
    WITH skill,
         sort_key,
         alias_rank,
         CASE
             WHEN $q IS NULL THEN 4
             WHEN sort_key = $q THEN 0
             WHEN sort_key STARTS WITH $q THEN 1
             WHEN match_text CONTAINS $q THEN 2
             WHEN toLower(coalesce(skill.description, '')) CONTAINS $q THEN 3
             ELSE 9
         END AS name_rank
    RETURN skill AS node,
           'Skill' AS kind,
           sort_key,
           CASE WHEN alias_rank < name_rank THEN alias_rank ELSE name_rank END
               AS rank,
           CASE
               WHEN alias_rank < name_rank THEN 'alias'
               WHEN name_rank = 3 THEN 'text'
               ELSE 'name'
           END AS matched_on
}
WITH node, kind, sort_key, rank, matched_on
ORDER BY rank, sort_key, kind, elementId(node)
SKIP $offset
LIMIT $limit
RETURN kind AS kind,
       labels(node) AS labels,
       properties(node) AS properties,
       rank AS rank,
       matched_on AS matched_on,
       COUNT {
           (node)--(neighbor) WHERE neighbor.workspace_id = $workspace_id
       } AS degree
