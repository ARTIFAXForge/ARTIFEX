MATCH (field:Field {workspace_id: $workspace_id, code: $field_code})
OPTIONAL MATCH (job:Job {workspace_id: $workspace_id})-[:BELONGS_TO_FIELD]->(field)
RETURN field,
       [ (job:Job)-[:BELONGS_TO_FIELD]->(field) | job ] AS jobs,
       [ (job_inner:Job)-[:BELONGS_TO_FIELD]->(field),
         (job_inner)-[rel:REQUIRES|PREFERS]->(skill:Skill) |
         { rel: rel, job: job_inner, skill: skill }
       ] AS skill_edges,
       [ (job_inner:Job)-[:BELONGS_TO_FIELD]->(field),
         (job_inner)-[:SUPPORTED_BY]->(evidence:Evidence) |
         {
           support: head([(job_inner)-[s:SUPPORTED_BY]->(evidence) | s]),
           job: job_inner,
           evidence: evidence,
           source: head([(evidence)-[:FROM_SOURCE]->(s:Source) | s])
         }
       ] AS evidence_edges
