MATCH (field:Field {workspace_id: $workspace_id, code: $field_code})
RETURN properties(field) AS field
