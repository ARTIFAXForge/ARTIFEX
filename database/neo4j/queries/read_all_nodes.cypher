MATCH (n)
WHERE (n:Job OR n:Field OR n:Skill OR n:Evidence OR n:Source)
  AND NOT n:ArtifexMigration
RETURN elementId(n) AS element_id,
       labels(n) AS labels,
       properties(n) AS properties
ORDER BY labels[0],
         coalesce(n.code, n.skill_id, n.job_id, n.evidence_id, n.source_id)
