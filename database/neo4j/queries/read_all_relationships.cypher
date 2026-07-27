MATCH (a)-[r]->(b)
WHERE (a:Job OR a:Field OR a:Skill OR a:Evidence OR a:Source)
  AND (b:Job OR b:Field OR b:Skill OR b:Evidence OR b:Source)
  AND NOT a:ArtifexMigration
  AND NOT b:ArtifexMigration
RETURN id(a) AS source_id,
       id(b) AS target_id,
       elementId(a) AS source_element_id,
       elementId(b) AS target_element_id,
       type(r) AS rel_type,
       properties(r) AS properties,
       elementId(r) AS relationship_id
ORDER BY type(r), source_id, target_id
