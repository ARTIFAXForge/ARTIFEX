// 以中心节点为起点做 1..3 跳变长遍历，返回去重后的邻居节点。
// 工作区隔离：中心节点走带标签的索引锚点绑定 workspace_id，
// 路径上的**每一个**节点（含另一端与中间节点）都再显式校验 workspace_id，
// 绝不依赖“从已作用域变量遍历过去所以安全”的隐式推理。
// 排序与 SKIP/LIMIT 全部在 Cypher 内完成，Python 侧不再截断。
CALL () {
    MATCH (job:Job {workspace_id: $workspace_id, job_id: $business_id})
    WHERE $kind = 'Job'
    RETURN job AS center
    UNION ALL
    MATCH (field_node:Field {workspace_id: $workspace_id, code: $business_id})
    WHERE $kind = 'Field'
    RETURN field_node AS center
    UNION ALL
    MATCH (skill:Skill {workspace_id: $workspace_id, skill_id: $business_id})
    WHERE $kind = 'Skill'
    RETURN skill AS center
    UNION ALL
    MATCH (evidence:Evidence {
        workspace_id: $workspace_id,
        evidence_id: $business_id
    })
    WHERE $kind = 'Evidence'
    RETURN evidence AS center
    UNION ALL
    MATCH (source:Source {workspace_id: $workspace_id, source_id: $business_id})
    WHERE $kind = 'Source'
    RETURN source AS center
}
WITH center
MATCH path = (center)
             -[:REQUIRES|PREFERS|BELONGS_TO_FIELD|SUPPORTED_BY|FROM_SOURCE*1..3]-
             (neighbor)
WHERE neighbor <> center
  AND length(path) <= $hops
  AND ALL(step IN nodes(path) WHERE step.workspace_id = $workspace_id)
  AND ALL(
        edge IN relationships(path)
        WHERE type(edge) IN $rel_types
          AND ($min_weight IS NULL OR coalesce(edge.weight, 1.0) >= $min_weight)
          AND (
            $min_confidence IS NULL
            OR coalesce(edge.confidence, 1.0) >= $min_confidence
          )
      )
  AND ANY(label IN labels(neighbor) WHERE label IN $node_kinds)
WITH center,
     neighbor,
     path,
     last(relationships(path)) AS anchor_edge,
     CASE
         WHEN neighbor:Job THEN 'job:' + neighbor.job_id
         WHEN neighbor:Field THEN 'field:' + neighbor.code
         WHEN neighbor:Skill THEN 'skill:' + neighbor.skill_id
         WHEN neighbor:Evidence THEN 'evidence:' + neighbor.evidence_id
         WHEN neighbor:Source THEN 'source:' + neighbor.source_id
     END AS node_id
WHERE NOT node_id IN $exclude_node_ids
WITH neighbor,
     node_id,
     min(length(path)) AS hop_distance,
     max(coalesce(anchor_edge.weight, 0.0)) AS best_weight,
     max(coalesce(anchor_edge.confidence, 0.0)) AS best_confidence,
     collect(DISTINCT type(anchor_edge)) AS anchor_rel_types
WITH neighbor,
     node_id,
     hop_distance,
     best_weight,
     best_confidence,
     anchor_rel_types,
     COUNT {
         (neighbor)--(other) WHERE other.workspace_id = $workspace_id
     } AS degree
ORDER BY CASE $order_by
             WHEN 'confidence' THEN -best_confidence
             WHEN 'degree' THEN -toFloat(degree)
             ELSE -best_weight
         END,
         hop_distance,
         node_id
SKIP $offset
LIMIT $limit
RETURN node_id AS node_id,
       elementId(neighbor) AS element_id,
       labels(neighbor) AS labels,
       properties(neighbor) AS properties,
       hop_distance AS hop_distance,
       anchor_rel_types AS anchor_rel_types,
       degree AS degree
