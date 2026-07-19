UNWIND $skill_ids AS skill_id
MATCH (skill:Skill {skill_id: skill_id})
WHERE NOT EXISTS {
    MATCH (:Job)-[:REQUIRES|PREFERS]->(skill)
}
DETACH DELETE skill
RETURN count(*) AS deleted_skill_count
