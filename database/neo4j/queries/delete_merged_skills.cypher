UNWIND $skill_ids AS skill_id
MATCH (skill:Skill {workspace_id: $workspace_id, skill_id: skill_id})
WHERE NOT EXISTS {
    MATCH (:Job {workspace_id: $workspace_id})-[:REQUIRES|PREFERS]->(skill)
}
DETACH DELETE skill
RETURN count(*) AS deleted_skill_count
