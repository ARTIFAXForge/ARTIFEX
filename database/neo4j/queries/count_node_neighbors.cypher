// 邻居总量分布：与 read_node_neighbors 使用同一套筛选谓词，但**不**应用
// exclude_node_ids —— 截断信息要反映真实总量，而不是前端已加载后的余量。
// group_type='kind' 按邻居标签去重计数，group_type='rel_type' 按贴近邻居的
// 那条边的类型去重计数（同一邻居可经不同类型的边到达，因此两组不可相加）。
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
CALL (center) {
    MATCH path = (center)
                 -[:REQUIRES|PREFERS|BELONGS_TO_FIELD|SUPPORTED_BY|FROM_SOURCE*1..3]-
                 (neighbor)
    WHERE neighbor <> center
      AND length(path) <= $hops
      AND ALL(step IN nodes(path) WHERE step.workspace_id = $workspace_id)
      AND ALL(
            edge IN relationships(path)
            WHERE type(edge) IN $rel_types
              AND (
                $min_weight IS NULL OR coalesce(edge.weight, 1.0) >= $min_weight
              )
              AND (
                $min_confidence IS NULL
                OR coalesce(edge.confidence, 1.0) >= $min_confidence
              )
          )
      AND ANY(label IN labels(neighbor) WHERE label IN $node_kinds)
    WITH DISTINCT neighbor
    WITH [label IN labels(neighbor) WHERE label IN $node_kinds][0] AS group_key
    RETURN 'kind' AS group_type, group_key AS group_key, count(*) AS group_count
    UNION ALL
    MATCH path = (center)
                 -[:REQUIRES|PREFERS|BELONGS_TO_FIELD|SUPPORTED_BY|FROM_SOURCE*1..3]-
                 (neighbor)
    WHERE neighbor <> center
      AND length(path) <= $hops
      AND ALL(step IN nodes(path) WHERE step.workspace_id = $workspace_id)
      AND ALL(
            edge IN relationships(path)
            WHERE type(edge) IN $rel_types
              AND (
                $min_weight IS NULL OR coalesce(edge.weight, 1.0) >= $min_weight
              )
              AND (
                $min_confidence IS NULL
                OR coalesce(edge.confidence, 1.0) >= $min_confidence
              )
          )
      AND ANY(label IN labels(neighbor) WHERE label IN $node_kinds)
    WITH DISTINCT neighbor, type(last(relationships(path))) AS anchor_rel_type
    RETURN 'rel_type' AS group_type,
           anchor_rel_type AS group_key,
           count(*) AS group_count
}
RETURN group_type AS group_type,
       group_key AS group_key,
       group_count AS group_count
ORDER BY group_type, group_key
