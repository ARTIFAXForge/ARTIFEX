MATCH (job:Job {job_id: $job_id})
OPTIONAL MATCH (job)-[relationship:REQUIRES|PREFERS]->(skill:Skill)
WITH job,
     [item IN collect(
         CASE WHEN skill IS NULL THEN NULL ELSE {
             node_id: skill.skill_id,
             node_type: 'skill',
             label: skill.name,
             properties: {
                 normalized_name: skill.normalized_name,
                 category: skill.category,
                 description: skill.description,
                 status: skill.status
             }
         } END
     ) WHERE item IS NOT NULL] AS skill_nodes,
     [item IN collect(
         CASE WHEN relationship IS NULL THEN NULL ELSE {
             edge_id: relationship.edge_id,
             source: job.job_id,
             target: skill.skill_id,
             edge_type: CASE type(relationship)
                 WHEN 'REQUIRES' THEN 'requires_skill'
                 ELSE 'prefers_skill'
             END,
             properties: {
                 weight: relationship.weight,
                 confidence: relationship.confidence,
                 evidence_ids: relationship.evidence_ids
             }
         } END
     ) WHERE item IS NOT NULL] AS skill_edges
RETURN {
           node_id: job.job_id,
           node_type: 'job',
           label: job.name,
           properties: {
               job_version_id: job.job_version_id,
               version: job.version,
               normalized_name: job.normalized_name,
               definition: job.definition,
               field: job.field,
               level: job.level,
               status: job.status,
               confidence: job.confidence,
               published_at: job.published_at
           }
       } AS job_node,
       job.job_version_id AS graph_version,
       job.field AS field,
       skill_nodes,
       skill_edges
