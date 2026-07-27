MATCH (job:Job {job_id: $job_id})-[:SUPPORTED_BY]->(evidence:Evidence)
OPTIONAL MATCH (evidence)-[:FROM_SOURCE]->(source:Source)
RETURN properties(evidence) AS evidence,
       properties(source) AS source
ORDER BY evidence.evidence_id
