MATCH (job:Job)
OPTIONAL MATCH (job)-[:REQUIRES|PREFERS]->(skill:Skill)
OPTIONAL MATCH (field:Field)
OPTIONAL MATCH (evidence:Evidence)
OPTIONAL MATCH (source:Source)
RETURN count(DISTINCT job) AS job_count,
       count(DISTINCT skill) AS skill_count,
       count(DISTINCT field) AS field_count,
       count(DISTINCT evidence) AS evidence_count,
       count(DISTINCT source) AS source_count
