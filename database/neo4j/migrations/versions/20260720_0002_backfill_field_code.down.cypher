MATCH (field:Field)
WHERE field.code IS NOT NULL
SET field.name = coalesce(field.name, field.code)
REMOVE field.code;
