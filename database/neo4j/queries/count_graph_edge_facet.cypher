// 边分面计数：边谓词与邻域展开一致（rel_types / min_weight / min_confidence，
// 属性缺失一律按 1.0 处理，不会被阈值误杀）；端点按 dashboard 图的口径收敛 ——
// field 只约束 Job / Field 端点、level 只约束 Job 端点、category 只约束 Skill
// 端点，不拥有该维度的节点类型不参与该维度的过滤。q 不参与边计数。
// OLAP facet 口径同样由调用方负责：算 rel_type 分面时把 $rel_types 放全集，
// 算 confidence_bucket 分面时把 $min_confidence 置空。
MATCH (source)-[edge]->(target)
WHERE source.workspace_id = $workspace_id
  AND target.workspace_id = $workspace_id
  AND type(edge) IN $rel_types
  AND ($min_weight IS NULL OR coalesce(edge.weight, 1.0) >= $min_weight)
  AND (
    $min_confidence IS NULL
    OR coalesce(edge.confidence, 1.0) >= $min_confidence
  )
  AND ALL(
        endpoint IN [source, target]
        WHERE (
                $field IS NULL
                OR NOT 'Job' IN labels(endpoint)
                OR endpoint.field = $field
              )
          AND (
                $field IS NULL
                OR NOT 'Field' IN labels(endpoint)
                OR endpoint.code = $field
              )
          AND (
                $level IS NULL
                OR NOT 'Job' IN labels(endpoint)
                OR endpoint.level = $level
              )
          AND (
                $category IS NULL
                OR NOT 'Skill' IN labels(endpoint)
                OR endpoint.category = $category
              )
      )
WITH CASE $facet
         WHEN 'rel_type' THEN type(edge)
         WHEN 'confidence_bucket' THEN
             CASE
                 WHEN edge.confidence IS NULL THEN 'unknown'
                 WHEN edge.confidence >= 0.8 THEN 'high'
                 WHEN edge.confidence >= 0.5 THEN 'medium'
                 ELSE 'low'
             END
         ELSE null
     END AS facet_value
WHERE facet_value IS NOT NULL
RETURN facet_value AS facet_value, count(*) AS facet_count
ORDER BY facet_count DESC, facet_value
