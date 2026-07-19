MATCH (node)
WHERE NOT $migration_label IN labels(node)
DETACH DELETE node
RETURN count(*) AS deleted_node_count
