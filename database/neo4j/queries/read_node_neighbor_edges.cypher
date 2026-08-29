// 补全增量展开所需的边：两端都必须落在“本次返回的节点”或“前端已加载的节点”里。
// $visible_node_ids 即调用方传来的 exclude_node_ids —— 这些节点不再重复返回，
// 但连向它们的边仍要给出，否则前端拼图会断线。
// 两端节点都显式校验 workspace_id，不依赖遍历起点的作用域。
UNWIND $scope_element_ids AS scope_element_id
MATCH (anchor)
WHERE elementId(anchor) = scope_element_id
  AND anchor.workspace_id = $workspace_id
MATCH (anchor)-[edge]-(other)
WHERE other.workspace_id = $workspace_id
  AND type(edge) IN $rel_types
  AND ($min_weight IS NULL OR coalesce(edge.weight, 1.0) >= $min_weight)
  AND (
    $min_confidence IS NULL
    OR coalesce(edge.confidence, 1.0) >= $min_confidence
  )
WITH DISTINCT edge, startNode(edge) AS edge_source, endNode(edge) AS edge_target
WITH edge,
     edge_source,
     edge_target,
     CASE
         WHEN edge_source:Job THEN 'job:' + edge_source.job_id
         WHEN edge_source:Field THEN 'field:' + edge_source.code
         WHEN edge_source:Skill THEN 'skill:' + edge_source.skill_id
         WHEN edge_source:Evidence THEN 'evidence:' + edge_source.evidence_id
         WHEN edge_source:Source THEN 'source:' + edge_source.source_id
     END AS source_node_id,
     CASE
         WHEN edge_target:Job THEN 'job:' + edge_target.job_id
         WHEN edge_target:Field THEN 'field:' + edge_target.code
         WHEN edge_target:Skill THEN 'skill:' + edge_target.skill_id
         WHEN edge_target:Evidence THEN 'evidence:' + edge_target.evidence_id
         WHEN edge_target:Source THEN 'source:' + edge_target.source_id
     END AS target_node_id
WHERE (
    elementId(edge_source) IN $scope_element_ids
    OR source_node_id IN $visible_node_ids
  )
  AND (
    elementId(edge_target) IN $scope_element_ids
    OR target_node_id IN $visible_node_ids
  )
RETURN coalesce(edge.edge_id, elementId(edge)) AS edge_id,
       source_node_id AS source_node_id,
       target_node_id AS target_node_id,
       type(edge) AS rel_type,
       edge.weight AS weight,
       edge.confidence AS confidence,
       size(coalesce(edge.evidence_ids, [])) AS evidence_count
ORDER BY rel_type, source_node_id, target_node_id, edge_id
LIMIT $edge_limit
