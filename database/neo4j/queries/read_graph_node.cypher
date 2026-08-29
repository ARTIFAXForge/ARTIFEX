// 按 (kind, 业务主键) 定位单个节点，返回其属性、标签与工作区内度数。
// 每个分支都走各自标签的唯一索引，避免无标签全表扫描。
CALL () {
    MATCH (job:Job {workspace_id: $workspace_id, job_id: $business_id})
    WHERE $kind = 'Job'
    RETURN job AS node
    UNION ALL
    MATCH (field_node:Field {workspace_id: $workspace_id, code: $business_id})
    WHERE $kind = 'Field'
    RETURN field_node AS node
    UNION ALL
    MATCH (skill:Skill {workspace_id: $workspace_id, skill_id: $business_id})
    WHERE $kind = 'Skill'
    RETURN skill AS node
    UNION ALL
    MATCH (evidence:Evidence {
        workspace_id: $workspace_id,
        evidence_id: $business_id
    })
    WHERE $kind = 'Evidence'
    RETURN evidence AS node
    UNION ALL
    MATCH (source:Source {workspace_id: $workspace_id, source_id: $business_id})
    WHERE $kind = 'Source'
    RETURN source AS node
}
WITH node
RETURN elementId(node) AS element_id,
       labels(node) AS labels,
       properties(node) AS properties,
       COUNT {
           (node)--(neighbor) WHERE neighbor.workspace_id = $workspace_id
       } AS degree
LIMIT 1
