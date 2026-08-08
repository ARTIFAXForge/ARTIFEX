MATCH (node)
WHERE node:Job OR node:Skill OR node:Field OR node:Source OR node:Evidence
REMOVE node.workspace_id;
