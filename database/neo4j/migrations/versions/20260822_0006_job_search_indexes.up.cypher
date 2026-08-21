CREATE TEXT INDEX artifex_job_normalized_name_text IF NOT EXISTS
FOR (node:Job)
ON (node.normalized_name);

CREATE RANGE INDEX artifex_job_workspace_status IF NOT EXISTS
FOR (node:Job)
ON (node.workspace_id, node.status);
