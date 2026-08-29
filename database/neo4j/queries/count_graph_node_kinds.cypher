// 与 search_graph_nodes 使用完全一致的筛选谓词，只做按 kind 的总数聚合，
// 供分页的 total / has_more / by_kind 使用。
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
    RETURN 'Job' AS kind
    UNION ALL
    MATCH (field_node:Field {workspace_id: $workspace_id})
    WHERE 'Field' IN $node_kinds
      AND $category IS NULL
      AND $level IS NULL
      AND ($field IS NULL OR field_node.code = $field)
      AND ($q IS NULL OR toLower(field_node.code) CONTAINS $q)
    RETURN 'Field' AS kind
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
    RETURN 'Skill' AS kind
}
WITH kind
RETURN kind AS kind, count(*) AS node_count
ORDER BY kind
