DROP CONSTRAINT artifex_field_code_unique IF EXISTS;

CREATE CONSTRAINT artifex_field_name_unique IF NOT EXISTS
FOR (node:Field)
REQUIRE node.name IS UNIQUE;
