MATCH (field:Field {workspace_id: $workspace_id, code: $field_code})
OPTIONAL MATCH (job:Job {workspace_id: $workspace_id})-[:BELONGS_TO_FIELD]->(field)
RETURN field,
       [ (job:Job {workspace_id: $workspace_id})
         -[:BELONGS_TO_FIELD]->(field) | job
       ] AS jobs,
       [ (field)<-[:BELONGS_TO_FIELD]-(job_inner:Job {
           workspace_id: $workspace_id
         })
         -[rel:REQUIRES|PREFERS]->(skill:Skill {
           workspace_id: $workspace_id
         }) |
         { rel: rel, job: job_inner, skill: skill }
       ] AS skill_edges,
       [ (field)<-[:BELONGS_TO_FIELD]-(job_inner:Job {
           workspace_id: $workspace_id
         })
         -[support:SUPPORTED_BY]->(evidence:Evidence {
           workspace_id: $workspace_id
         }) |
         {
           support: support,
           job: job_inner,
           evidence: evidence,
           source: head([
             (evidence)-[:FROM_SOURCE]->(s:Source {
               workspace_id: $workspace_id
             }) | s
           ])
         }
       ] AS evidence_edges
