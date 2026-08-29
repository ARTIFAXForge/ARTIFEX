MATCH (job:Job {workspace_id: $workspace_id, job_id: $job_id})-[:SUPPORTED_BY]->
      (evidence:Evidence {workspace_id: $workspace_id})
OPTIONAL MATCH (evidence)-[:FROM_SOURCE]->
               (source:Source {workspace_id: $workspace_id})
RETURN properties(evidence) AS evidence,
       properties(source) AS source
ORDER BY evidence.evidence_id
