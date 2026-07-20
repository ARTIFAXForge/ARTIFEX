MATCH (field:Field)
WHERE field.name IS NOT NULL
SET field.code = coalesce(field.code, field.name)
REMOVE field.name;
