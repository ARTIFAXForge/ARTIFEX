MATCH (field:Field {code: $field_code})
RETURN properties(field) AS field
