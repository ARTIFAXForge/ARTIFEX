// 五路计数各自独立。此前 field/evidence/source 三个 OPTIONAL MATCH 与 job 写在同一条
// 模式链里，planner 会对每一行 Job 重新全标签扫描一次，中间行数 = Job × Field × Evidence × Source，
// 演示规模（约 200 Job / 4000 Evidence）下超过 10 分钟不返回。改成互不相关的 CALL {} 子查询后
// 每路只扫一次自己的标签，同一数据集约 3 秒返回，结果不变。
CALL {
  MATCH (job:Job {workspace_id: $workspace_id})
  RETURN count(job) AS job_count
}
CALL {
  MATCH (:Job {workspace_id: $workspace_id})-[:REQUIRES|PREFERS]->
        (skill:Skill {workspace_id: $workspace_id})
  RETURN count(DISTINCT skill) AS skill_count
}
CALL {
  MATCH (field:Field {workspace_id: $workspace_id})
  RETURN count(field) AS field_count
}
CALL {
  MATCH (evidence:Evidence {workspace_id: $workspace_id})
  RETURN count(evidence) AS evidence_count
}
CALL {
  MATCH (source:Source {workspace_id: $workspace_id})
  RETURN count(source) AS source_count
}
RETURN job_count, skill_count, field_count, evidence_count, source_count
