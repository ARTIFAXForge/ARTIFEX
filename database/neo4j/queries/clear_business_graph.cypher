MATCH (node)
WHERE NOT $migration_label IN labels(node)
  AND node.workspace_id = $workspace_id
DETACH DELETE node
RETURN count(*) AS deleted_node_count
