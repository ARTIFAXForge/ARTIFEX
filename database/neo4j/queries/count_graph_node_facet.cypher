// 节点分面计数：谓词与 search_graph_nodes / count_graph_node_kinds 逐条一致，
// 只把分组键换成 $facet 指定的维度，保证分面计数与 GET /graphs/nodes 的实际
// 结果同源。OLAP facet 口径（计算某个分面时排除该分面自身的过滤条件）由调用方
// 负责——调用方把对应参数置为 null / 全集后再调这条查询。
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
    RETURN CASE $facet
               WHEN 'node_kind' THEN 'Job'
               WHEN 'field' THEN job.field
               WHEN 'level' THEN job.level
               ELSE null
           END AS facet_value
    UNION ALL
    MATCH (field_node:Field {workspace_id: $workspace_id})
    WHERE 'Field' IN $node_kinds
      AND $category IS NULL
      AND $level IS NULL
      AND ($field IS NULL OR field_node.code = $field)
      AND ($q IS NULL OR toLower(field_node.code) CONTAINS $q)
    RETURN CASE $facet
               WHEN 'node_kind' THEN 'Field'
               WHEN 'field' THEN field_node.code
               ELSE null
           END AS facet_value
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
    RETURN CASE $facet
               WHEN 'node_kind' THEN 'Skill'
               WHEN 'skill_category' THEN skill.category
               ELSE null
           END AS facet_value
}
WITH facet_value
WHERE facet_value IS NOT NULL
RETURN facet_value AS facet_value, count(*) AS facet_count
ORDER BY facet_count DESC, facet_value
