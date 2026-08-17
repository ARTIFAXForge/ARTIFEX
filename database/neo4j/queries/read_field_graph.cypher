MATCH (field:Field {workspace_id: $workspace_id, code: $field_code})
OPTIONAL MATCH (job:Job {workspace_id: $workspace_id})-[:BELONGS_TO_FIELD]->(field)
RETURN field,
       [ (job:Job)-[:BELONGS_TO_FIELD]->(field) | job ] AS jobs,
       [ (field)<-[:BELONGS_TO_FIELD]-(job_inner:Job)
         -[rel:REQUIRES|PREFERS]->(skill:Skill) |
         { rel: rel, job: job_inner, skill: skill }
       ] AS skill_edges,
       [ (field)<-[:BELONGS_TO_FIELD]-(job_inner:Job)
         -[support:SUPPORTED_BY]->(evidence:Evidence) |
         {
           support: support,
           job: job_inner,
           evidence: evidence,
           source: head([(evidence)-[:FROM_SOURCE]->(s:Source) | s])
         }
       ] AS evidence_edges
