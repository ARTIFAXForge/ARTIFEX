MATCH (node)
WHERE node:Job OR node:Skill OR node:Field OR node:Source OR node:Evidence
SET node.workspace_id = coalesce(node.workspace_id, 'ws_default');
