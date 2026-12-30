-- ARTIFEX MySQL 8.4 runtime migration: Python async workers, Agent, Resume,
-- Knowledge & CDC helper tables. Safe to re-run.
-- Apply after database/mysql/schema.sql:
--   mysql -u root -p artifex < database/mysql/02_async_tasks.sql
CREATE TABLE IF NOT EXISTS artifex_sequence_counters (
    sequence_name VARCHAR(128) NOT NULL,
    current_value BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (sequence_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS resumes (
    `resume_id` VARCHAR(64) NOT NULL,
    `original_file_name` VARCHAR(500) NOT NULL,
    `declared_content_type` VARCHAR(100),
    `detected_content_type` VARCHAR(100) NOT NULL,
    `file_size` BIGINT NOT NULL,
    `file_sha256` VARCHAR(64) NOT NULL,
    `object_key` VARCHAR(512) NOT NULL,
    `workflow_disposition` VARCHAR(20) NOT NULL DEFAULT 'active',
    `deleted_at` DATETIME(6),
    `purge_after` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`resume_id`),
    UNIQUE KEY uq_resumes_object_key (`object_key`),
    KEY ix_resumes_active_created (`resume_id`),
    KEY ix_resumes_sha256 (`file_sha256`),
    KEY ix_resumes_workspace_id (`workspace_id`),
    UNIQUE KEY uq_resumes_cleanup_owner (workspace_id,resume_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS resume_parse_runs (
    `parse_run_id` VARCHAR(64) NOT NULL,
    `resume_id` VARCHAR(64) NOT NULL,
    `run_no` INTEGER NOT NULL,
    `status` VARCHAR(20) NOT NULL,
    `attempt_count` INTEGER NOT NULL DEFAULT 0,
    `stage` VARCHAR(32) NOT NULL DEFAULT 'queued',
    `progress` NUMERIC(5, 4) NOT NULL DEFAULT 0,
    `completed_stages` JSON NOT NULL DEFAULT ('[]'),
    `stage_updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `state_version` BIGINT NOT NULL DEFAULT 0,
    `skill_review_mode` VARCHAR(20) NOT NULL DEFAULT 'auto',
    `target_job_id` VARCHAR(128),
    `normalize_skills` BOOL NOT NULL DEFAULT true,
    `hallucination_guard` BOOL NOT NULL DEFAULT true,
    `request_variant` VARCHAR(64) NOT NULL DEFAULT '',
    `trigger` VARCHAR(20) NOT NULL DEFAULT 'upload',
    `manual_retry_count` INTEGER NOT NULL DEFAULT 0,
    `parent_parse_run_id` VARCHAR(64),
    `source_object_key` MEDIUMTEXT NOT NULL,
    `source_file_name` VARCHAR(500) NOT NULL,
    `source_content_type` VARCHAR(100) NOT NULL,
    `source_file_sha256` VARCHAR(64) NOT NULL,
    `source_file_size` BIGINT NOT NULL,
    `cleaning_result` JSON,
    `cleaned_content_hash` VARCHAR(64),
    `model_name` VARCHAR(200) NOT NULL,
    `parser_version` VARCHAR(50) NOT NULL,
    `prompt_version` VARCHAR(50) NOT NULL,
    `schema_version` VARCHAR(50) NOT NULL,
    `extractor_version` VARCHAR(50) NOT NULL,
    `extraction_fingerprint` VARCHAR(64) NOT NULL,
    `parsed_result` JSON,
    `overall_confidence` NUMERIC(5, 4),
    `warnings` JSON NOT NULL DEFAULT ('[]'),
    `input_tokens` INTEGER,
    `output_tokens` INTEGER,
    `latency_ms` INTEGER,
    `error_code` VARCHAR(100),
    `error_message` MEDIUMTEXT,
    `change_reason` VARCHAR(500),
    `locked_by` VARCHAR(200),
    `locked_until` DATETIME(6),
    `started_at` DATETIME(6),
    `finished_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`parse_run_id`),
    UNIQUE KEY uq_resume_parse_runs_resume_no (`resume_id`, `run_no`),
    UNIQUE KEY uq_resume_parse_runs_workspace_resume_run (`workspace_id`, `resume_id`, `parse_run_id`),
    KEY ix_resume_parse_expired (`locked_until`),
    KEY ix_resume_parse_latest (`resume_id`),
    KEY ix_resume_parse_parent (`parent_parse_run_id`),
    KEY ix_resume_parse_pending (`created_at`, `parse_run_id`),
    KEY ix_resume_parse_runs_workspace_id (`workspace_id`),
    UNIQUE KEY uq_resume_parse_fingerprint (`resume_id`, `extraction_fingerprint`, ((CASE WHEN status = 'succeeded' THEN 1 END))),
    FOREIGN KEY (workspace_id,resume_id) REFERENCES resumes(workspace_id,resume_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_action_decisions (
    `decision_id` VARCHAR(64) NOT NULL,
    `run_id` VARCHAR(64) NOT NULL,
    `action_id` VARCHAR(64) NOT NULL,
    `source` VARCHAR(20) NOT NULL,
    `outcome` VARCHAR(20) NOT NULL,
    `decision_path` VARCHAR(30) NOT NULL,
    `actor_type` VARCHAR(30) NOT NULL,
    `actor_id` VARCHAR(200) NOT NULL,
    `reason_text` MEDIUMTEXT,
    `decision_contract` JSON NOT NULL,
    `permission_snapshot` JSON NOT NULL,
    `decision_binding_digest` VARCHAR(64) NOT NULL,
    `decision_digest` VARCHAR(64) NOT NULL,
    `idempotency_key` VARCHAR(200) NOT NULL,
    `request_digest` VARCHAR(64) NOT NULL,
    `status` VARCHAR(20) NOT NULL DEFAULT 'current',
    `valid_until` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`decision_id`),
    UNIQUE KEY uq_agent_action_decisions_idempotency (`workspace_id`, `action_id`, `idempotency_key`),
    UNIQUE KEY uq_agent_action_decisions_workspace_decision (`workspace_id`, `decision_id`),
    UNIQUE KEY uq_agent_action_decisions_workspace_run_action_decision (`workspace_id`, `run_id`, `action_id`, `decision_id`),
    KEY ix_agent_action_decisions_action_created (`workspace_id`, `action_id`, `created_at`, `decision_id`),
    KEY ix_agent_action_decisions_workspace_id (`workspace_id`),
    UNIQUE KEY uq_agent_action_decisions_current (`workspace_id`, `action_id`, ((CASE WHEN status = 'current' THEN 1 END)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_action_requests (
    `action_id` VARCHAR(64) NOT NULL,
    `run_id` VARCHAR(64) NOT NULL,
    `invocation_id` VARCHAR(64) NOT NULL,
    `action_version` INTEGER NOT NULL DEFAULT 1,
    `action_digest` VARCHAR(64) NOT NULL,
    `action_payload` JSON NOT NULL,
    `input_digest` VARCHAR(64) NOT NULL,
    `safe_summary` JSON NOT NULL,
    `status` VARCHAR(30) NOT NULL DEFAULT 'waiting_decision',
    `current_decision_id` VARCHAR(64),
    `row_version` INTEGER NOT NULL DEFAULT 1,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`action_id`),
    UNIQUE KEY uq_agent_action_requests_invocation (`workspace_id`, `invocation_id`),
    UNIQUE KEY uq_agent_action_requests_workspace_action (`workspace_id`, `action_id`),
    UNIQUE KEY uq_agent_action_requests_workspace_run_action (`workspace_id`, `run_id`, `action_id`),
    KEY ix_agent_action_requests_run_status (`workspace_id`, `run_id`, `status`, `created_at`, `action_id`),
    KEY ix_agent_action_requests_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_messages (
    `message_id` VARCHAR(64) NOT NULL,
    `session_id` VARCHAR(64) NOT NULL,
    `run_id` VARCHAR(64),
    `sequence` INTEGER NOT NULL,
    `role` VARCHAR(20) NOT NULL,
    `message_type` VARCHAR(30) NOT NULL,
    `content_schema_version` VARCHAR(50) NOT NULL DEFAULT 'artifex-agent-message/1.0',
    `content` JSON NOT NULL,
    `content_hash` VARCHAR(64) NOT NULL,
    `actor_type` VARCHAR(30),
    `actor_id` VARCHAR(200),
    `pending_input_id` VARCHAR(64),
    `idempotency_key` VARCHAR(200) NOT NULL,
    `request_id` VARCHAR(100),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`message_id`),
    UNIQUE KEY uq_agent_messages_session_idempotency (`workspace_id`, `session_id`, `idempotency_key`),
    UNIQUE KEY uq_agent_messages_session_sequence (`workspace_id`, `session_id`, `sequence`),
    KEY ix_agent_messages_run_replay (`workspace_id`, `run_id`, `sequence`),
    KEY ix_agent_messages_session_replay (`workspace_id`, `session_id`, `sequence`),
    KEY ix_agent_messages_workspace_id (`workspace_id`),
    UNIQUE KEY uq_agent_messages_pending_input_response (`workspace_id`, `run_id`, `pending_input_id`, ((CASE WHEN message_type = 'input_response' AND run_id IS NOT NULL AND pending_input_id IS NOT NULL THEN 1 END)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_notifications (
    `notification_id` VARCHAR(64) NOT NULL,
    `run_id` VARCHAR(64) NOT NULL,
    `session_id` VARCHAR(64) NOT NULL,
    `actor_type` VARCHAR(30) NOT NULL,
    `actor_id` VARCHAR(200) NOT NULL,
    `kind` VARCHAR(30) NOT NULL,
    `source_event_sequence` INTEGER NOT NULL,
    `title` VARCHAR(200) NOT NULL,
    `body` MEDIUMTEXT NOT NULL,
    `read_at` DATETIME(6),
    `delivery_attempt_count` INTEGER NOT NULL DEFAULT 0,
    `delivery_locked_by` VARCHAR(200),
    `delivery_locked_until` DATETIME(6),
    `delivery_next_attempt_at` DATETIME(6),
    `web_push_delivered_at` DATETIME(6),
    `email_delivered_at` DATETIME(6),
    `delivery_completed_at` DATETIME(6),
    `delivery_last_error` MEDIUMTEXT,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`notification_id`),
    UNIQUE KEY uq_agent_notifications_run_event_kind (`workspace_id`, `run_id`, `source_event_sequence`, `kind`),
    KEY ix_agent_notifications_actor_created (`workspace_id`, `actor_type`, `actor_id`, `created_at`, `notification_id`),
    KEY ix_agent_notifications_actor_unread (`workspace_id`, `actor_type`, `actor_id`, `read_at`),
    KEY ix_agent_notifications_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_push_subscriptions (
    `subscription_id` VARCHAR(64) NOT NULL,
    `actor_type` VARCHAR(30) NOT NULL,
    `actor_id` VARCHAR(200) NOT NULL,
    `endpoint` MEDIUMTEXT NOT NULL,
    `endpoint_hash` VARCHAR(64) NOT NULL,
    `p256dh` MEDIUMTEXT NOT NULL,
    `auth` MEDIUMTEXT NOT NULL,
    `user_agent` VARCHAR(500),
    `last_success_at` DATETIME(6),
    `last_failure_at` DATETIME(6),
    `disabled_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`subscription_id`),
    UNIQUE KEY uq_agent_push_subscriptions_actor_endpoint (`workspace_id`, `actor_type`, `actor_id`, `endpoint_hash`),
    KEY ix_agent_push_subscriptions_actor_active (`workspace_id`, `actor_type`, `actor_id`, `disabled_at`),
    KEY ix_agent_push_subscriptions_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_run_control_receipts (
    `command_id` VARCHAR(64) NOT NULL,
    `run_id` VARCHAR(64) NOT NULL,
    `command_type` VARCHAR(20) NOT NULL,
    `idempotency_key` VARCHAR(200) NOT NULL,
    `request_digest` VARCHAR(64) NOT NULL,
    `result_event_sequence` INTEGER NOT NULL,
    `actor_type` VARCHAR(30) NOT NULL,
    `actor_id` VARCHAR(200) NOT NULL,
    `request_id` VARCHAR(100),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`command_id`),
    UNIQUE KEY uq_agent_run_control_receipts_idempotency (`workspace_id`, `run_id`, `idempotency_key`),
    KEY ix_agent_run_control_receipts_run_created (`workspace_id`, `run_id`, `created_at`, `command_id`),
    KEY ix_agent_run_control_receipts_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_run_events (
    `event_id` VARCHAR(64) NOT NULL,
    `run_id` VARCHAR(64) NOT NULL,
    `session_id` VARCHAR(64) NOT NULL,
    `supervision_session_id` VARCHAR(64) NOT NULL,
    `sequence` INTEGER NOT NULL,
    `stream_sequence` BIGINT NOT NULL DEFAULT 0,
    `schema_version` VARCHAR(50) NOT NULL DEFAULT 'artifex-agent-event/1.0',
    `event_type` VARCHAR(100) NOT NULL,
    `actor_type` VARCHAR(30),
    `actor_id` VARCHAR(200),
    `node` VARCHAR(100),
    `request_id` VARCHAR(100),
    `payload` JSON NOT NULL DEFAULT ('{}'),
    `previous_event_hash` VARCHAR(64),
    `event_hash` VARCHAR(64) NOT NULL,
    `occurred_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`event_id`),
    UNIQUE KEY uq_agent_run_events_run_hash (`run_id`, `event_hash`),
    UNIQUE KEY uq_agent_run_events_run_sequence (`run_id`, `sequence`),
    UNIQUE KEY uq_agent_run_events_workspace_stream_sequence (`workspace_id`, `stream_sequence`),
    KEY ix_agent_run_events_occurred (`workspace_id`, `occurred_at`, `event_id`),
    KEY ix_agent_run_events_replay (`workspace_id`, `run_id`, `sequence`),
    KEY ix_agent_run_events_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_run_leases (
    `run_id` VARCHAR(64) NOT NULL,
    `locked_by` VARCHAR(200),
    `locked_until` DATETIME(6),
    `attempt_count` INTEGER NOT NULL DEFAULT 0,
    `claimed_at` DATETIME(6),
    `heartbeat_at` DATETIME(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`run_id`),
    UNIQUE KEY uq_agent_run_leases_workspace_run (`workspace_id`, `run_id`),
    KEY ix_agent_run_leases_expiry (`locked_until`, `run_id`),
    KEY ix_agent_run_leases_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_runs (
    `run_id` VARCHAR(64) NOT NULL,
    `session_id` VARCHAR(64) NOT NULL,
    `created_by_actor_type` VARCHAR(30) NOT NULL,
    `created_by_actor_id` VARCHAR(200) NOT NULL,
    `contract_version` VARCHAR(50) NOT NULL DEFAULT 'artifex-agent/1.0',
    `workflow_name` VARCHAR(100) NOT NULL,
    `workflow_version` VARCHAR(50) NOT NULL,
    `purpose` MEDIUMTEXT NOT NULL,
    `requested_mode` VARCHAR(30) NOT NULL DEFAULT 'ask_me',
    `effective_mode` VARCHAR(30) NOT NULL DEFAULT 'ask_me',
    `requested_reasoning_effort` VARCHAR(20),
    `effective_reasoning_effort` VARCHAR(20),
    `status` VARCHAR(30) NOT NULL DEFAULT 'queued',
    `state_version` INTEGER NOT NULL DEFAULT 0,
    `request_idempotency_key` VARCHAR(200) NOT NULL,
    `request_digest` VARCHAR(64) NOT NULL,
    `budget_schema_version` VARCHAR(50) NOT NULL DEFAULT 'artifex-agent-budget/1.0',
    `budget_limits` JSON NOT NULL DEFAULT ('{}'),
    `budget_state` JSON NOT NULL DEFAULT ('{}'),
    `event_sequence` INTEGER NOT NULL DEFAULT 0,
    `last_event_hash` VARCHAR(64),
    `terminal_reason` VARCHAR(100),
    `error_code` VARCHAR(100),
    `checkpoint_head_namespace` VARCHAR(500),
    `checkpoint_head_id` VARCHAR(200),
    `checkpoint_head_attempt` INTEGER,
    `checkpoint_head_version` INTEGER,
    `next_attempt_at` DATETIME(6),
    `recovery_count` INTEGER NOT NULL DEFAULT 0,
    `started_at` DATETIME(6),
    `finished_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`run_id`),
    UNIQUE KEY uq_agent_runs_session_idempotency (`workspace_id`, `session_id`, `request_idempotency_key`),
    UNIQUE KEY uq_agent_runs_workspace_run (`workspace_id`, `run_id`),
    UNIQUE KEY uq_agent_runs_workspace_run_session (`workspace_id`, `run_id`, `session_id`),
    KEY ix_agent_runs_recovery_due (`status`, `next_attempt_at`, `run_id`),
    KEY ix_agent_runs_session_created (`workspace_id`, `session_id`, `created_at`, `run_id`),
    KEY ix_agent_runs_status_updated (`workspace_id`, `status`, `updated_at`, `run_id`),
    KEY ix_agent_runs_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_sessions (
    `session_id` VARCHAR(64) NOT NULL,
    `owner_actor_type` VARCHAR(30) NOT NULL,
    `owner_actor_id` VARCHAR(200) NOT NULL,
    `title` VARCHAR(300),
    `pinned_at` DATETIME(6),
    `archived_at` DATETIME(6),
    `message_sequence` INTEGER NOT NULL DEFAULT 0,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`session_id`),
    UNIQUE KEY uq_agent_sessions_workspace_session (`workspace_id`, `session_id`),
    KEY ix_agent_sessions_owner_archive_pin_updated (`workspace_id`, `owner_actor_id`, `archived_at`, `pinned_at`, `updated_at`, `session_id`),
    KEY ix_agent_sessions_owner_updated (`workspace_id`, `owner_actor_id`, `updated_at`, `session_id`),
    KEY ix_agent_sessions_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_supervision_sessions (
    `supervision_session_id` VARCHAR(64) NOT NULL,
    `run_id` VARCHAR(64) NOT NULL,
    `requested_mode` VARCHAR(30) NOT NULL DEFAULT 'ask_me',
    `effective_mode` VARCHAR(30) NOT NULL DEFAULT 'ask_me',
    `status` VARCHAR(30) NOT NULL DEFAULT 'active',
    `command_sequence` INTEGER NOT NULL DEFAULT 0,
    `decision_sequence` INTEGER NOT NULL DEFAULT 0,
    `pending_input_id` VARCHAR(64),
    `pending_input_version` INTEGER,
    `pending_action_id` VARCHAR(64),
    `pending_action_version` INTEGER,
    `closed_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`supervision_session_id`),
    UNIQUE KEY uq_agent_supervision_sessions_run (`run_id`),
    UNIQUE KEY uq_agent_supervision_workspace_session_run (`workspace_id`, `supervision_session_id`, `run_id`),
    KEY ix_agent_supervision_sessions_workspace_id (`workspace_id`),
    KEY ix_agent_supervision_status_updated (`workspace_id`, `status`, `updated_at`, `supervision_session_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_tool_invocations (
    `invocation_id` VARCHAR(64) NOT NULL,
    `run_id` VARCHAR(64) NOT NULL,
    `call_id` VARCHAR(200) NOT NULL,
    `tool_name` VARCHAR(200) NOT NULL,
    `tool_version` VARCHAR(32) NOT NULL,
    `tool_spec_digest` VARCHAR(64) NOT NULL,
    `canonical_input` JSON NOT NULL,
    `input_digest` VARCHAR(64) NOT NULL,
    `purpose` MEDIUMTEXT NOT NULL,
    `actor_id` VARCHAR(200) NOT NULL,
    `authorization_snapshot_id` VARCHAR(200) NOT NULL,
    `authorization_snapshot_revision` BIGINT NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`invocation_id`),
    UNIQUE KEY uq_agent_tool_invocations_run_call (`workspace_id`, `run_id`, `call_id`),
    UNIQUE KEY uq_agent_tool_invocations_workspace_invocation (`workspace_id`, `invocation_id`),
    UNIQUE KEY uq_agent_tool_invocations_workspace_run_invocation (`workspace_id`, `run_id`, `invocation_id`),
    KEY ix_agent_tool_invocations_run_created (`workspace_id`, `run_id`, `created_at`, `invocation_id`),
    KEY ix_agent_tool_invocations_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_tool_receipts (
    `receipt_id` VARCHAR(64) NOT NULL,
    `run_id` VARCHAR(64) NOT NULL,
    `invocation_id` VARCHAR(64) NOT NULL,
    `action_id` VARCHAR(64) NOT NULL,
    `decision_id` VARCHAR(64) NOT NULL,
    `status` VARCHAR(20) NOT NULL,
    `output` JSON,
    `output_digest` VARCHAR(64),
    `error_code` VARCHAR(100),
    `authorization_snapshot` JSON NOT NULL,
    `attempt_count` INTEGER NOT NULL,
    `worker_id` VARCHAR(200) NOT NULL,
    `idempotency_key` VARCHAR(200) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `completed_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`receipt_id`),
    UNIQUE KEY uq_agent_tool_receipts_idempotency (`workspace_id`, `action_id`, `idempotency_key`),
    UNIQUE KEY uq_agent_tool_receipts_workspace_receipt (`workspace_id`, `receipt_id`),
    KEY ix_agent_tool_receipts_action_created (`workspace_id`, `action_id`, `created_at`, `receipt_id`),
    KEY ix_agent_tool_receipts_run_status (`workspace_id`, `run_id`, `status`, `completed_at`, `receipt_id`),
    KEY ix_agent_tool_receipts_workspace_id (`workspace_id`),
    UNIQUE KEY uq_agent_tool_receipts_success (`workspace_id`, `action_id`, ((CASE WHEN status = 'succeeded' THEN 1 END)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_workbench_preferences (
    `preference_id` VARCHAR(64) NOT NULL,
    `actor_type` VARCHAR(30) NOT NULL,
    `actor_id` VARCHAR(200) NOT NULL,
    `revision` INTEGER NOT NULL DEFAULT 1,
    `notifications` JSON NOT NULL DEFAULT ('{}'),
    `history_enabled` BOOL NOT NULL DEFAULT true,
    `history_retention_days` INTEGER NOT NULL DEFAULT 90,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`preference_id`),
    UNIQUE KEY uq_agent_workbench_preferences_actor (`workspace_id`, `actor_type`, `actor_id`),
    KEY ix_agent_workbench_preferences_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS agent_workspace_event_streams (
    `workspace_id` VARCHAR(128) NOT NULL,
    `head_sequence` BIGINT NOT NULL DEFAULT 0,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS candidate_capability_claims (
    `claim_id` VARCHAR(64) NOT NULL,
    `evidence_run_id` VARCHAR(64) NOT NULL,
    `episode_id` VARCHAR(64) NOT NULL,
    `capability` VARCHAR(300) NOT NULL,
    `ownership` VARCHAR(30) NOT NULL,
    `depth` INTEGER NOT NULL,
    `inference_state` VARCHAR(30) NOT NULL,
    `evidence_segment_ids` JSON NOT NULL,
    `claim_data` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`claim_id`),
    KEY ix_candidate_capability_claims_workspace_id (`workspace_id`),
    KEY ix_candidate_claims_episode (`episode_id`),
    KEY ix_candidate_claims_run_depth (`evidence_run_id`, `depth`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS candidate_evidence_build_runs (
    `evidence_run_id` VARCHAR(64) NOT NULL,
    `resume_id` VARCHAR(64) NOT NULL,
    `resume_parse_run_id` VARCHAR(64) NOT NULL,
    `status` VARCHAR(20) NOT NULL,
    `builder_version` VARCHAR(80) NOT NULL,
    `model_name` VARCHAR(200),
    `prompt_version` VARCHAR(80),
    `profile` JSON,
    `warnings` JSON NOT NULL DEFAULT ('[]'),
    `error_message` MEDIUMTEXT,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `finished_at` DATETIME(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`evidence_run_id`),
    UNIQUE KEY uq_candidate_evidence_run_parse_builder (`workspace_id`, `resume_parse_run_id`, `builder_version`),
    KEY ix_candidate_evidence_build_runs_resume (`workspace_id`, `resume_id`, `created_at`),
    KEY ix_candidate_evidence_build_runs_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS candidate_experience_episodes (
    `episode_id` VARCHAR(64) NOT NULL,
    `evidence_run_id` VARCHAR(64) NOT NULL,
    `episode_type` VARCHAR(30) NOT NULL,
    `title` VARCHAR(300) NOT NULL,
    `organization` VARCHAR(300),
    `role` VARCHAR(300),
    `ownership` VARCHAR(30) NOT NULL,
    `evidence_segment_ids` JSON NOT NULL,
    `episode_data` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`episode_id`),
    KEY ix_candidate_experience_episodes_run_type (`evidence_run_id`, `episode_type`),
    KEY ix_candidate_experience_episodes_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS cleaned_job_postings (
    `cleaned_posting_id` VARCHAR(128) NOT NULL,
    `raw_posting_id` VARCHAR(128) NOT NULL,
    `content_hash` VARCHAR(64) NOT NULL,
    `canonical_raw_posting_id` VARCHAR(128),
    `dedup_status` VARCHAR(30) NOT NULL,
    `cleaning_result` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`cleaned_posting_id`),
    UNIQUE KEY uq_cleaned_job_postings_raw_posting (`raw_posting_id`),
    KEY ix_cleaned_job_postings_content_hash (`content_hash`),
    KEY ix_cleaned_job_postings_hash_canonical (`content_hash`, `canonical_raw_posting_id`),
    KEY ix_cleaned_job_postings_workspace_id (`workspace_id`),
    UNIQUE KEY uq_cleaned_job_postings_canonical_content_hash (`workspace_id`, `content_hash`, ((CASE WHEN canonical_raw_posting_id IS NULL THEN 1 END)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS extraction_revision_idempotency (
    `request_id` VARCHAR(128) NOT NULL,
    `job_id` VARCHAR(128) NOT NULL,
    `idempotency_key` VARCHAR(200) NOT NULL,
    `request_digest` VARCHAR(64) NOT NULL,
    `revision_id` VARCHAR(128),
    `changed` BOOL NOT NULL,
    `response` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`request_id`),
    UNIQUE KEY uq_extraction_revision_idempotency_workspace_job_key (`workspace_id`, `job_id`, `idempotency_key`),
    KEY ix_extraction_revision_idempotency_revision (`revision_id`),
    KEY ix_extraction_revision_idempotency_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS extraction_revisions (
    `quality_status` VARCHAR(16),
    `quality_owner` VARCHAR(200),
    `quality_due_at` DATETIME(6),
    `quality_attempt` INTEGER NOT NULL DEFAULT 0,
    `quality_retries` INTEGER NOT NULL DEFAULT 0,
    `quality_error` MEDIUMTEXT,
    `revision_id` VARCHAR(128) NOT NULL,
    `job_id` VARCHAR(128) NOT NULL,
    `resource_type` VARCHAR(30) NOT NULL DEFAULT 'job',
    `resource_id` VARCHAR(128) NOT NULL,
    `revision_no` INTEGER NOT NULL,
    `parent_revision_id` VARCHAR(128),
    `restored_from_revision_id` VARCHAR(128),
    `source` VARCHAR(20) NOT NULL,
    `run_id` VARCHAR(128),
    `created_by` VARCHAR(128),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `change_reason` MEDIUMTEXT,
    `payload` JSON NOT NULL,
    `payload_digest` VARCHAR(64) NOT NULL,
    `schema_version` VARCHAR(50) NOT NULL,
    `normalizer_version` VARCHAR(50) NOT NULL,
    `diff_version` VARCHAR(50) NOT NULL,
    `source_revision_id` VARCHAR(128),
    `source_content_digest` VARCHAR(64),
    `diff_from_parent` JSON,
    `diff_summary` MEDIUMTEXT NOT NULL,
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`revision_id`),
    UNIQUE KEY uq_extraction_revisions_workspace_job_revision (`workspace_id`, `resource_type`, `resource_id`, `revision_no`),
    KEY ix_extraction_revisions_workspace_id (`workspace_id`),
    KEY ix_extraction_revisions_workspace_job_created (`workspace_id`, `resource_type`, `resource_id`, `created_at`),
    KEY ix_extraction_revisions_workspace_job_digest (`workspace_id`, `resource_type`, `resource_id`, `payload_digest`),
    KEY ix_quality_due (quality_status, quality_due_at, revision_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS extraction_runs (
    `extraction_id` VARCHAR(128) NOT NULL,
    `raw_posting_id` VARCHAR(128) NOT NULL,
    `cleaned_posting_id` VARCHAR(128) NOT NULL,
    `job_version_id` VARCHAR(128),
    `model_name` VARCHAR(200) NOT NULL,
    `prompt_version` VARCHAR(50) NOT NULL,
    `schema_version` VARCHAR(50) NOT NULL,
    `extraction_fingerprint` VARCHAR(64) NOT NULL,
    `base_revision_id` VARCHAR(128),
    `source_revision_id` VARCHAR(128),
    `source_content_digest` VARCHAR(64),
    `normalizer_version` VARCHAR(50),
    `status` VARCHAR(20) NOT NULL,
    `parsed_result` JSON,
    `raw_response` JSON,
    `input_tokens` INTEGER,
    `output_tokens` INTEGER,
    `latency_ms` INTEGER,
    `error_message` MEDIUMTEXT,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `finished_at` DATETIME(6),
    `deleted_at` DATETIME(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`extraction_id`),
    KEY ix_extraction_runs_fingerprint_status (`extraction_fingerprint`, `status`),
    KEY ix_extraction_runs_raw_posting_created_at (`raw_posting_id`, `created_at`),
    KEY ix_extraction_runs_visible_created_at (`workspace_id`, `created_at`, `extraction_id`),
    KEY ix_extraction_runs_workspace_id (`workspace_id`),
    UNIQUE KEY uq_extraction_runs_succeeded_fingerprint (`workspace_id`, `extraction_fingerprint`, ((CASE WHEN status = 'succeeded' AND extraction_fingerprint <> 'legacy' THEN 1 END)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS graph_projection_states (
    `state_id` VARCHAR(128) NOT NULL,
    `resource_type` VARCHAR(30) NOT NULL DEFAULT 'job',
    `resource_id` VARCHAR(128) NOT NULL,
    `desired_revision_no` INTEGER NOT NULL DEFAULT 0,
    `synced_revision_no` INTEGER NOT NULL DEFAULT 0,
    `desired_revision_id` VARCHAR(128),
    `status` VARCHAR(20) NOT NULL DEFAULT 'pending',
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `last_synced_at` DATETIME(6),
    `retry_count` INTEGER NOT NULL DEFAULT 0,
    `next_retry_at` DATETIME(6),
    `last_error` TEXT,
    `locked_by` VARCHAR(200),
    `locked_until` DATETIME(6),
    `attempt_count` INTEGER NOT NULL DEFAULT 0,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`state_id`),
    UNIQUE KEY uq_graph_projection_states_resource (`workspace_id`, `resource_type`, `resource_id`),
    KEY ix_graph_projection_states_due (`desired_revision_no`, `synced_revision_no`, `next_retry_at`, `locked_until`, `updated_at`),
    KEY ix_graph_projection_states_status_due (`status`, `desired_revision_no`, `synced_revision_no`, `next_retry_at`, `locked_until`, `updated_at`),
    KEY ix_graph_projection_states_workspace_freshness (`workspace_id`, `resource_type`, `status`, `desired_revision_no`, `synced_revision_no`, `resource_id`),
    KEY ix_graph_projection_states_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_content_corpus_members (
    `corpus_snapshot_id` VARCHAR(128) NOT NULL,
    `raw_posting_id` VARCHAR(128) NOT NULL,
    `cleaned_content_hash` VARCHAR(64) NOT NULL,
    `projection_hash` VARCHAR(64) NOT NULL,
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`corpus_snapshot_id`, `raw_posting_id`),
    KEY ix_job_content_corpus_members_posting (`workspace_id`, `raw_posting_id`, `corpus_snapshot_id`),
    KEY ix_job_content_corpus_members_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_content_corpus_snapshots (
    `corpus_snapshot_id` VARCHAR(128) NOT NULL,
    `corpus_scope` VARCHAR(50) NOT NULL,
    `filter_definition` JSON NOT NULL,
    `filter_digest` VARCHAR(64) NOT NULL,
    `record_count` INTEGER NOT NULL,
    `minimum_source_time` DATETIME(6),
    `maximum_source_time` DATETIME(6),
    `detector_policy_version` VARCHAR(100) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`corpus_snapshot_id`),
    UNIQUE KEY uq_job_content_corpus_snapshots_filter_policy (`workspace_id`, `filter_digest`, `detector_policy_version`),
    KEY ix_job_content_corpus_snapshots_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_content_lexical_index_states (
    `lexical_index_state_id` VARCHAR(128) NOT NULL,
    `projection_version` VARCHAR(100) NOT NULL,
    `index_revision` BIGINT NOT NULL DEFAULT 0,
    `record_count` INTEGER NOT NULL DEFAULT 0,
    `minimum_source_time` DATETIME(6),
    `maximum_source_time` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`lexical_index_state_id`),
    UNIQUE KEY uq_job_content_lexical_index_states_version (`workspace_id`, `projection_version`),
    KEY ix_job_content_lexical_index_states_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_content_lexical_projections (
    `lexical_projection_id` VARCHAR(128) NOT NULL,
    `raw_posting_id` VARCHAR(128) NOT NULL,
    `cleaned_content_hash` VARCHAR(64) NOT NULL,
    `projection_hash` VARCHAR(64) NOT NULL,
    `projection_version` VARCHAR(100) NOT NULL,
    `projection_text` MEDIUMTEXT NOT NULL,
    `index_revision` BIGINT NOT NULL,
    `indexed_at` DATETIME(6) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`lexical_projection_id`),
    UNIQUE KEY uq_job_content_lexical_projections_posting_version (`workspace_id`, `raw_posting_id`, `projection_version`),
    KEY ix_job_content_lexical_projections_content_hash (`workspace_id`, `projection_version`, `cleaned_content_hash`),
    KEY ix_job_content_lexical_projections_lookup (`workspace_id`, `projection_version`, `index_revision`),
    KEY ix_job_content_lexical_projections_projection_hash (`workspace_id`, `projection_version`, `projection_hash`),
    KEY ix_job_content_lexical_projections_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_content_relations (
    `relation_id` VARCHAR(128) NOT NULL,
    `left_raw_posting_id` VARCHAR(128) NOT NULL,
    `right_raw_posting_id` VARCHAR(128) NOT NULL,
    `relation_type` VARCHAR(50) NOT NULL,
    `relation_direction` VARCHAR(30) NOT NULL,
    `candidate_source_raw_posting_id` VARCHAR(128),
    `lineage_root_id` VARCHAR(128),
    `exact_hash_match` BOOL NOT NULL,
    `copied_span_ratio` NUMERIC(5, 4) NOT NULL,
    `ngram_jaccard` NUMERIC(5, 4) NOT NULL,
    `semantic_similarity` NUMERIC(5, 4),
    `template_overlap_ratio` NUMERIC(5, 4) NOT NULL,
    `metadata_consistency` NUMERIC(5, 4) NOT NULL,
    `chronology_confidence` NUMERIC(5, 4) NOT NULL,
    `directional_derivation_risk_score` NUMERIC(5, 2),
    `left_evidence_segment_ids` JSON NOT NULL,
    `right_evidence_segment_ids` JSON NOT NULL,
    `corpus_snapshot_id` VARCHAR(128) NOT NULL,
    `candidate_recall_mode` VARCHAR(40) NOT NULL,
    `detector_version` VARCHAR(100) NOT NULL,
    `embedding_model_version` VARCHAR(200),
    `decision_source` VARCHAR(30) NOT NULL,
    `review_status` VARCHAR(30) NOT NULL,
    `assessed_at` DATETIME(6) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`relation_id`),
    UNIQUE KEY uq_job_content_relations_pair_detector_corpus (`workspace_id`, `left_raw_posting_id`, `right_raw_posting_id`, `detector_version`, `corpus_snapshot_id`),
    KEY ix_job_content_relations_left_assessed (`workspace_id`, `left_raw_posting_id`, `assessed_at`),
    KEY ix_job_content_relations_right_assessed (`workspace_id`, `right_raw_posting_id`, `assessed_at`),
    KEY ix_job_content_relations_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_embedding_projection_states (
    `projection_state_id` VARCHAR(128) NOT NULL,
    `raw_posting_id` VARCHAR(128) NOT NULL,
    `projection_hash` VARCHAR(64) NOT NULL,
    `projection_version` VARCHAR(100) NOT NULL,
    `embedding_model` VARCHAR(200) NOT NULL,
    `embedding_dimension` INTEGER NOT NULL,
    `qdrant_collection` VARCHAR(200) NOT NULL,
    `qdrant_point_id` VARCHAR(100) NOT NULL,
    `projection_status` VARCHAR(20) NOT NULL,
    `indexed_at` DATETIME(6),
    `last_error_code` VARCHAR(100),
    `retry_count` INTEGER NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`projection_state_id`),
    UNIQUE KEY uq_job_embedding_projection_states_projection (`workspace_id`, `raw_posting_id`, `projection_version`, `embedding_model`, `embedding_dimension`),
    KEY ix_job_embedding_projection_states_status (`workspace_id`, `projection_status`, `created_at`),
    KEY ix_job_embedding_projection_states_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_status_observations (
    `observation_id` VARCHAR(128) NOT NULL,
    `refresh_attempt_id` VARCHAR(100),
    `raw_posting_id` VARCHAR(128) NOT NULL,
    `observed_status` VARCHAR(20) NOT NULL,
    `observed_at` DATETIME(6) NOT NULL,
    `evidence_type` VARCHAR(30) NOT NULL,
    `evidence_digest` VARCHAR(64) NOT NULL,
    `evidence_payload` JSON,
    `source_snapshot_ref` MEDIUMTEXT,
    `classification_policy_version` VARCHAR(255) NOT NULL,
    `confidence` NUMERIC(5, 4),
    `observation_origin` VARCHAR(30) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`observation_id`),
    UNIQUE KEY uq_job_status_observations_refresh_attempt (`workspace_id`, `refresh_attempt_id`),
    KEY ix_job_status_observations_posting_observed (`workspace_id`, `raw_posting_id`, `observed_at`),
    KEY ix_job_status_observations_status_observed (`workspace_id`, `observed_status`, `observed_at`),
    KEY ix_job_status_observations_workspace_id (`workspace_id`),
    CONSTRAINT ck_job_status_observations_evidence_payload_size CHECK (evidence_payload IS NULL OR OCTET_LENGTH(CAST(evidence_payload AS CHAR)) <= 8192),
    CONSTRAINT ck_job_status_observations_status CHECK (observed_status IN ('active', 'inactive', 'closed', 'unknown')),
    CONSTRAINT ck_job_status_observations_confidence CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    CONSTRAINT ck_job_status_observations_origin CHECK (observation_origin IN ('realtime', 'partner', 'manual', 'backfill')),
    CONSTRAINT ck_job_status_observations_evidence_type CHECK (evidence_type IN ('source_api', 'page_marker', 'http_state', 'partner_feed', 'manual_review', 'imported_metadata'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_status_refresh_states (
    `raw_posting_id` VARCHAR(128) NOT NULL,
    `refreshability` VARCHAR(30) NOT NULL,
    `normalized_source_url` MEDIUMTEXT,
    `status` VARCHAR(20) NOT NULL,
    `next_refresh_at` DATETIME(6),
    `last_attempt_at` DATETIME(6),
    `last_success_at` DATETIME(6),
    `last_http_status` INTEGER,
    `consecutive_failures` INTEGER NOT NULL,
    `last_error_code` VARCHAR(100),
    `pending_status` VARCHAR(20),
    `pending_status_count` INTEGER NOT NULL,
    `pending_status_first_seen_at` DATETIME(6),
    `etag` MEDIUMTEXT,
    `last_modified` MEDIUMTEXT,
    `locked_by` VARCHAR(200),
    `locked_until` DATETIME(6),
    `attempt_count` INTEGER NOT NULL,
    `refresh_attempt_id` VARCHAR(100),
    `disabled_reason` MEDIUMTEXT,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`raw_posting_id`),
    UNIQUE KEY uq_job_status_refresh_states_posting (`workspace_id`, `raw_posting_id`),
    KEY ix_job_status_refresh_states_due (`status`, `next_refresh_at`, `locked_until`),
    KEY ix_job_status_refresh_states_workspace_id (`workspace_id`),
    CONSTRAINT ck_job_status_refresh_states_running_lease CHECK ((status = 'running' AND locked_by IS NOT NULL AND locked_until IS NOT NULL AND refresh_attempt_id IS NOT NULL) OR (status <> 'running' AND locked_by IS NULL AND locked_until IS NULL)),
    CONSTRAINT ck_job_status_refresh_states_pending_status CHECK (pending_status IS NULL OR pending_status IN ('active', 'inactive', 'closed', 'unknown')),
    CONSTRAINT ck_job_status_refresh_states_refreshability CHECK (refreshability IN ('eligible', 'unrefreshable', 'paused', 'disabled')),
    CONSTRAINT ck_job_status_refresh_states_eligible_identity CHECK (refreshability <> 'eligible' OR normalized_source_url IS NOT NULL),
    CONSTRAINT ck_job_status_refresh_states_http_status CHECK (last_http_status IS NULL OR (last_http_status >= 100 AND last_http_status <= 599)),
    CONSTRAINT ck_job_status_refresh_states_pending_confirmation CHECK ((pending_status IS NULL AND pending_status_count = 0 AND pending_status_first_seen_at IS NULL) OR (pending_status IS NOT NULL AND pending_status_count > 0 AND pending_status_first_seen_at IS NOT NULL)),
    CONSTRAINT ck_job_status_refresh_states_status CHECK (status IN ('pending', 'running', 'waiting', 'suspended')),
    CONSTRAINT ck_job_status_refresh_states_lease_pair CHECK ((locked_by IS NULL AND locked_until IS NULL) OR (locked_by IS NOT NULL AND locked_until IS NOT NULL)),
    CONSTRAINT ck_job_status_refresh_states_counts CHECK (attempt_count >= 0 AND consecutive_failures >= 0 AND pending_status_count >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS resume_file_deletions (
    `deletion_id` VARCHAR(64) NOT NULL,
    `resume_id` VARCHAR(128) NOT NULL,
    `object_key` VARCHAR(512) NOT NULL,
    `due_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `attempts` INTEGER NOT NULL DEFAULT 0,
    `last_error` MEDIUMTEXT,
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`deletion_id`),
    KEY ix_resume_cleanup_due (`due_at`),
    KEY ix_resume_file_deletions_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS resume_job_skill_mappings (
    `resume_skill_id` VARCHAR(64) NOT NULL,
    `job_skill_id` VARCHAR(128) NOT NULL,
    `mapping_type` VARCHAR(30) NOT NULL,
    `confidence` NUMERIC(5, 4) NOT NULL,
    `mapping_source` VARCHAR(100) NOT NULL,
    `is_active` BOOL NOT NULL DEFAULT true,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`resume_skill_id`, `job_skill_id`),
    KEY ix_resume_job_mapping_job_skill (`job_skill_id`, `resume_skill_id`),
    KEY ix_resume_job_skill_mappings_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS resume_reviews (
    `review_id` VARCHAR(64) NOT NULL,
    `resume_id` VARCHAR(64) NOT NULL,
    `parse_run_id` VARCHAR(64) NOT NULL,
    `status` VARCHAR(20) NOT NULL DEFAULT 'pending',
    `auto_confirm_threshold` NUMERIC(5, 4) NOT NULL DEFAULT 0.9,
    `profile_overrides` JSON NOT NULL DEFAULT ('{}'),
    `confirmed_target_ids` JSON NOT NULL DEFAULT ('[]'),
    `revision` BIGINT NOT NULL DEFAULT 0,
    `updated_by_actor_id` VARCHAR(200),
    `confirmation_source` VARCHAR(20),
    `confirmed_by_actor_id` VARCHAR(200),
    `confirmed_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`review_id`),
    UNIQUE KEY uq_resume_reviews_workspace_parse_run (`workspace_id`, `parse_run_id`),
    KEY ix_resume_reviews_resume (`resume_id`, `parse_run_id`),
    KEY ix_resume_reviews_workspace_id (`workspace_id`),
    KEY ix_resume_reviews_workspace_status_updated (`workspace_id`, `status`),
    FOREIGN KEY (parse_run_id) REFERENCES resume_parse_runs(parse_run_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS resume_run_skills (
    `resume_run_skill_id` VARCHAR(64) NOT NULL,
    `parse_run_id` VARCHAR(64) NOT NULL,
    `source_skill_index` INTEGER NOT NULL,
    `resume_skill_id` VARCHAR(64),
    `canonical_skill_id` VARCHAR(128),
    `review_candidate_id` VARCHAR(64),
    `extracted_name` VARCHAR(200) NOT NULL,
    `normalized_name` VARCHAR(200) NOT NULL,
    `extracted_category` VARCHAR(100),
    `level` VARCHAR(30),
    `experience_months` INTEGER,
    `confidence` NUMERIC(5, 4) NOT NULL,
    `evidence_segment_ids` JSON NOT NULL,
    `resolution_status` VARCHAR(20) NOT NULL,
    `resolution_method` VARCHAR(30),
    `review_status` VARCHAR(20) NOT NULL DEFAULT 'unreviewed',
    `name_override` VARCHAR(200),
    `level_override` VARCHAR(30),
    `is_manual` BOOL NOT NULL DEFAULT false,
    `reviewed_by_actor_id` VARCHAR(200),
    `reviewed_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`resume_run_skill_id`),
    UNIQUE KEY uq_resume_run_skills_run_index (`parse_run_id`, `source_skill_index`),
    KEY ix_resume_run_skills_canonical_skill (`canonical_skill_id`, `parse_run_id`),
    KEY ix_resume_run_skills_review_candidate (`review_candidate_id`, `created_at`),
    KEY ix_resume_run_skills_run (`parse_run_id`, `source_skill_index`),
    KEY ix_resume_run_skills_skill (`resume_skill_id`, `parse_run_id`),
    KEY ix_resume_run_skills_unresolved (`normalized_name`, `created_at`),
    KEY ix_resume_run_skills_workspace_id (`workspace_id`),
    UNIQUE KEY uq_resume_run_resolved_skill (`parse_run_id`, `resume_skill_id`, ((CASE WHEN resume_skill_id IS NOT NULL THEN 1 END))),
    FOREIGN KEY (parse_run_id) REFERENCES resume_parse_runs(parse_run_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS resume_skill_aliases (
    `alias_id` BIGINT NOT NULL AUTO_INCREMENT,
    `resume_skill_id` VARCHAR(64) NOT NULL,
    `alias` VARCHAR(200) NOT NULL,
    `normalized_alias` VARCHAR(200) NOT NULL,
    `source` VARCHAR(100) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`alias_id`),
    UNIQUE KEY uq_resume_skill_aliases_skill_normalized (`resume_skill_id`, `normalized_alias`),
    KEY ix_resume_skill_alias_normalized (`normalized_alias`),
    KEY ix_resume_skill_alias_skill (`resume_skill_id`),
    KEY ix_resume_skill_aliases_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS resume_skill_relations (
    `source_skill_id` VARCHAR(64) NOT NULL,
    `target_skill_id` VARCHAR(64) NOT NULL,
    `relation_type` VARCHAR(30) NOT NULL,
    `source` VARCHAR(100) NOT NULL,
    `is_active` BOOL NOT NULL DEFAULT true,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`source_skill_id`, `target_skill_id`, `relation_type`),
    KEY ix_resume_skill_relations_target (`target_skill_id`, `relation_type`),
    KEY ix_resume_skill_relations_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS resume_skill_review_candidates (
    `candidate_id` VARCHAR(64) NOT NULL,
    `proposed_name` VARCHAR(200) NOT NULL,
    `normalized_name` VARCHAR(200) NOT NULL,
    `proposed_category` VARCHAR(100),
    `confidence` NUMERIC(5, 4) NOT NULL,
    `status` VARCHAR(20) NOT NULL DEFAULT 'pending',
    `approved_resume_skill_id` VARCHAR(64),
    `reviewed_by` VARCHAR(200),
    `review_note` MEDIUMTEXT,
    `reviewed_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`candidate_id`),
    UNIQUE KEY uq_resume_skill_review_candidates_normalized_name (`workspace_id`, `normalized_name`),
    KEY ix_resume_skill_review_candidates_status_created (`status`, `candidate_id`),
    KEY ix_resume_skill_review_candidates_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS resume_skills (
    `resume_skill_id` VARCHAR(64) NOT NULL,
    `name` VARCHAR(200) NOT NULL,
    `normalized_name` VARCHAR(200) NOT NULL,
    `category` VARCHAR(100) NOT NULL,
    `description` MEDIUMTEXT,
    `source` VARCHAR(100) NOT NULL,
    `is_active` BOOL NOT NULL DEFAULT true,
    `merged_into_skill_id` VARCHAR(64),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`resume_skill_id`),
    UNIQUE KEY uq_resume_skills_normalized_name (`workspace_id`, `normalized_name`),
    KEY ix_resume_skills_category_active (`category`, `is_active`),
    KEY ix_resume_skills_merged_into (`merged_into_skill_id`),
    KEY ix_resume_skills_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS skill_pair_reviews (
    `review_id` BIGINT NOT NULL AUTO_INCREMENT,
    `input_fingerprint` VARCHAR(64) NOT NULL,
    `policy_fingerprint` VARCHAR(64) NOT NULL,
    `left_skill_id` VARCHAR(128) NOT NULL,
    `right_skill_id` VARCHAR(128) NOT NULL,
    `reported_relation` VARCHAR(20) NOT NULL,
    `applied_relation` VARCHAR(20) NOT NULL,
    `confidence` NUMERIC(5, 4) NOT NULL,
    `reason_code` VARCHAR(100) NOT NULL,
    `rationale` MEDIUMTEXT NOT NULL,
    `model_name` VARCHAR(200) NOT NULL,
    `prompt_version` VARCHAR(100) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`review_id`),
    UNIQUE KEY uq_skill_pair_reviews_input_policy_fingerprint (`workspace_id`, `input_fingerprint`, `policy_fingerprint`),
    KEY ix_skill_pair_reviews_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS mysql_advisory_locks (
    `lock_key` VARCHAR(191) NOT NULL,
    PRIMARY KEY (`lock_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

DROP PROCEDURE IF EXISTS artifex_apply_async_task_migration;
DELIMITER //
CREATE PROCEDURE artifex_apply_async_task_migration()
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'data_sources'
          AND INDEX_NAME = 'uq_data_sources_name_type'
    ) THEN
        ALTER TABLE data_sources
            ADD UNIQUE KEY uq_data_sources_name_type (workspace_id, name, source_type);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'match_results'
          AND INDEX_NAME = 'uq_match_results_workspace_match'
    ) THEN
        ALTER TABLE match_results
            ADD UNIQUE KEY uq_match_results_workspace_match (workspace_id, match_id);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'match_results'
          AND CONSTRAINT_NAME = 'ck_match_results_overall_score'
    ) THEN
        ALTER TABLE match_results
            ADD CONSTRAINT ck_match_results_overall_score
            CHECK (overall_score IS NULL OR (overall_score >= 0 AND overall_score <= 1));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'match_results'
          AND CONSTRAINT_NAME = 'ck_match_results_agent_provenance'
    ) THEN
        ALTER TABLE match_results
            ADD CONSTRAINT ck_match_results_agent_provenance CHECK (
                (agent_action_id IS NULL AND origin_tool_name IS NULL AND origin_tool_version IS NULL)
                OR (
                    agent_action_id IS NOT NULL AND job_version_id IS NOT NULL AND resume_id IS NOT NULL
                    AND resume_parse_run_id IS NOT NULL AND algorithm_version IS NOT NULL
                    AND origin_tool_name IS NOT NULL AND origin_tool_version IS NOT NULL
                    AND origin_tool_name = 'matching.create_match' AND origin_tool_version = '1'
                )
            );
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_versions'
          AND INDEX_NAME = 'uq_job_versions_job_version'
    ) THEN
        ALTER TABLE `job_versions` ADD UNIQUE KEY `uq_job_versions_job_version` (`job_id`, `version`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_versions'
          AND INDEX_NAME = 'uq_job_versions_workspace_job_version_id'
    ) THEN
        ALTER TABLE `job_versions` ADD UNIQUE KEY `uq_job_versions_workspace_job_version_id` (`workspace_id`, `job_id`, `job_version_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'jobs'
          AND INDEX_NAME = 'uq_jobs_job_number'
    ) THEN
        ALTER TABLE `jobs` ADD UNIQUE KEY `uq_jobs_job_number` (`job_number`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'jobs'
          AND INDEX_NAME = 'uq_jobs_workspace_job_id'
    ) THEN
        ALTER TABLE `jobs` ADD UNIQUE KEY `uq_jobs_workspace_job_id` (`workspace_id`, `job_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'evaluation_acceptance_runs'
          AND INDEX_NAME = 'uq_evaluation_acceptance_runs_workspace_run'
    ) THEN
        ALTER TABLE `evaluation_acceptance_runs` ADD UNIQUE KEY `uq_evaluation_acceptance_runs_workspace_run` (`workspace_id`, `run_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'evaluation_datasets'
          AND INDEX_NAME = 'uq_evaluation_datasets_workspace_dataset'
    ) THEN
        ALTER TABLE `evaluation_datasets` ADD UNIQUE KEY `uq_evaluation_datasets_workspace_dataset` (`workspace_id`, `dataset_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'evaluation_datasets'
          AND INDEX_NAME = 'uq_evaluation_datasets_identity'
    ) THEN
        ALTER TABLE `evaluation_datasets` ADD UNIQUE KEY `uq_evaluation_datasets_identity` (`workspace_id`, `evaluation_type`, `dataset_name`, `dataset_version`, `content_sha256`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'generated_job_quality_evaluations'
          AND INDEX_NAME = 'uq_generated_job_quality_versioned_snapshot'
    ) THEN
        ALTER TABLE `generated_job_quality_evaluations` ADD UNIQUE KEY `uq_generated_job_quality_versioned_snapshot` (`workspace_id`, `job_version_id`, `revision_id`, `rubric_version`, `evaluator_version`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'knowledge_entities'
          AND INDEX_NAME = 'uq_dynamic_knowledge_entities_name_type'
    ) THEN
        ALTER TABLE `knowledge_entities` ADD UNIQUE KEY `uq_dynamic_knowledge_entities_name_type` (`workspace_id`, `canonical_name`, `entity_type`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'knowledge_sources'
          AND INDEX_NAME = 'uq_knowledge_sources_workspace_source'
    ) THEN
        ALTER TABLE `knowledge_sources` ADD UNIQUE KEY `uq_knowledge_sources_workspace_source` (`workspace_id`, `source_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'skills'
          AND INDEX_NAME = 'uq_skills_normalized_name'
    ) THEN
        ALTER TABLE `skills` ADD UNIQUE KEY `uq_skills_normalized_name` (`workspace_id`, `normalized_name`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'evaluation_runs'
          AND INDEX_NAME = 'uq_evaluation_runs_workspace_run'
    ) THEN
        ALTER TABLE `evaluation_runs` ADD UNIQUE KEY `uq_evaluation_runs_workspace_run` (`workspace_id`, `run_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_version_skills'
          AND INDEX_NAME = 'uq_job_version_skills_job_version_skill'
    ) THEN
        ALTER TABLE `job_version_skills` ADD UNIQUE KEY `uq_job_version_skills_job_version_skill` (`job_version_id`, `skill_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'knowledge_versions'
          AND INDEX_NAME = 'uq_dynamic_knowledge_versions_document_version'
    ) THEN
        ALTER TABLE `knowledge_versions` ADD UNIQUE KEY `uq_dynamic_knowledge_versions_document_version` (`workspace_id`, `document_id`, `version_no`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'raw_job_postings'
          AND INDEX_NAME = 'uq_raw_job_postings_source_external'
    ) THEN
        ALTER TABLE `raw_job_postings` ADD UNIQUE KEY `uq_raw_job_postings_source_external` (`source_id`, `external_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'skill_aliases'
          AND INDEX_NAME = 'uq_skill_aliases_normalized_alias'
    ) THEN
        ALTER TABLE `skill_aliases` ADD UNIQUE KEY `uq_skill_aliases_normalized_alias` (`workspace_id`, `normalized_alias`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'knowledge_relations'
          AND INDEX_NAME = 'uq_dynamic_knowledge_relations_version_edge'
    ) THEN
        ALTER TABLE `knowledge_relations` ADD UNIQUE KEY `uq_dynamic_knowledge_relations_version_edge` (`workspace_id`, `source_entity_id`, `target_entity_id`, `relation_type`, `version_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'evidences'
          AND INDEX_NAME = 'uq_evidences_extraction_segment'
    ) THEN
        ALTER TABLE `evidences` ADD UNIQUE KEY `uq_evidences_extraction_segment` (`extraction_id`, `segment_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_quality_evaluations'
          AND INDEX_NAME = 'uq_job_quality_evaluations_versioned_snapshot'
    ) THEN
        ALTER TABLE `job_quality_evaluations` ADD UNIQUE KEY `uq_job_quality_evaluations_versioned_snapshot` (`workspace_id`, `raw_posting_id`, `extraction_id`, `rubric_version`, `model_name`, `prompt_version`, `evaluator_version`, `score_policy_version`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'import_task_items'
          AND INDEX_NAME = 'uq_import_task_items_task_external'
    ) THEN
        ALTER TABLE `import_task_items` ADD UNIQUE KEY `uq_import_task_items_task_external` (`task_id`, `external_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'import_task_items'
          AND INDEX_NAME = 'uq_import_task_items_candidate'
    ) THEN
        ALTER TABLE `import_task_items` ADD UNIQUE KEY `uq_import_task_items_candidate` (`candidate_id`);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'resume_skill_aliases'
          AND COLUMN_NAME = 'alias_id'
          AND EXTRA LIKE '%auto_increment%'
    ) THEN
        ALTER TABLE resume_skill_aliases
            MODIFY COLUMN alias_id BIGINT NOT NULL AUTO_INCREMENT;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'skill_pair_reviews'
          AND COLUMN_NAME = 'review_id'
          AND EXTRA LIKE '%auto_increment%'
    ) THEN
        ALTER TABLE skill_pair_reviews
            MODIFY COLUMN review_id BIGINT NOT NULL AUTO_INCREMENT;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_observations'
          AND CONSTRAINT_NAME = 'ck_job_status_observations_evidence_payload_size'
    ) THEN
        ALTER TABLE `job_status_observations` ADD CONSTRAINT `ck_job_status_observations_evidence_payload_size` CHECK (evidence_payload IS NULL OR OCTET_LENGTH(CAST(evidence_payload AS CHAR)) <= 8192);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_observations'
          AND CONSTRAINT_NAME = 'ck_job_status_observations_status'
    ) THEN
        ALTER TABLE `job_status_observations` ADD CONSTRAINT `ck_job_status_observations_status` CHECK (observed_status IN ('active', 'inactive', 'closed', 'unknown'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_observations'
          AND CONSTRAINT_NAME = 'ck_job_status_observations_confidence'
    ) THEN
        ALTER TABLE `job_status_observations` ADD CONSTRAINT `ck_job_status_observations_confidence` CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_observations'
          AND CONSTRAINT_NAME = 'ck_job_status_observations_origin'
    ) THEN
        ALTER TABLE `job_status_observations` ADD CONSTRAINT `ck_job_status_observations_origin` CHECK (observation_origin IN ('realtime', 'partner', 'manual', 'backfill'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_observations'
          AND CONSTRAINT_NAME = 'ck_job_status_observations_evidence_type'
    ) THEN
        ALTER TABLE `job_status_observations` ADD CONSTRAINT `ck_job_status_observations_evidence_type` CHECK (evidence_type IN ('source_api', 'page_marker', 'http_state', 'partner_feed', 'manual_review', 'imported_metadata'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_refresh_states'
          AND CONSTRAINT_NAME = 'ck_job_status_refresh_states_running_lease'
    ) THEN
        ALTER TABLE `job_status_refresh_states` ADD CONSTRAINT `ck_job_status_refresh_states_running_lease` CHECK ((status = 'running' AND locked_by IS NOT NULL AND locked_until IS NOT NULL AND refresh_attempt_id IS NOT NULL) OR (status <> 'running' AND locked_by IS NULL AND locked_until IS NULL));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_refresh_states'
          AND CONSTRAINT_NAME = 'ck_job_status_refresh_states_pending_status'
    ) THEN
        ALTER TABLE `job_status_refresh_states` ADD CONSTRAINT `ck_job_status_refresh_states_pending_status` CHECK (pending_status IS NULL OR pending_status IN ('active', 'inactive', 'closed', 'unknown'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_refresh_states'
          AND CONSTRAINT_NAME = 'ck_job_status_refresh_states_refreshability'
    ) THEN
        ALTER TABLE `job_status_refresh_states` ADD CONSTRAINT `ck_job_status_refresh_states_refreshability` CHECK (refreshability IN ('eligible', 'unrefreshable', 'paused', 'disabled'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_refresh_states'
          AND CONSTRAINT_NAME = 'ck_job_status_refresh_states_eligible_identity'
    ) THEN
        ALTER TABLE `job_status_refresh_states` ADD CONSTRAINT `ck_job_status_refresh_states_eligible_identity` CHECK (refreshability <> 'eligible' OR normalized_source_url IS NOT NULL);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_refresh_states'
          AND CONSTRAINT_NAME = 'ck_job_status_refresh_states_http_status'
    ) THEN
        ALTER TABLE `job_status_refresh_states` ADD CONSTRAINT `ck_job_status_refresh_states_http_status` CHECK (last_http_status IS NULL OR (last_http_status >= 100 AND last_http_status <= 599));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_refresh_states'
          AND CONSTRAINT_NAME = 'ck_job_status_refresh_states_pending_confirmation'
    ) THEN
        ALTER TABLE `job_status_refresh_states` ADD CONSTRAINT `ck_job_status_refresh_states_pending_confirmation` CHECK ((pending_status IS NULL AND pending_status_count = 0 AND pending_status_first_seen_at IS NULL) OR (pending_status IS NOT NULL AND pending_status_count > 0 AND pending_status_first_seen_at IS NOT NULL));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_refresh_states'
          AND CONSTRAINT_NAME = 'ck_job_status_refresh_states_status'
    ) THEN
        ALTER TABLE `job_status_refresh_states` ADD CONSTRAINT `ck_job_status_refresh_states_status` CHECK (status IN ('pending', 'running', 'waiting', 'suspended'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_refresh_states'
          AND CONSTRAINT_NAME = 'ck_job_status_refresh_states_lease_pair'
    ) THEN
        ALTER TABLE `job_status_refresh_states` ADD CONSTRAINT `ck_job_status_refresh_states_lease_pair` CHECK ((locked_by IS NULL AND locked_until IS NULL) OR (locked_by IS NOT NULL AND locked_until IS NOT NULL));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.TABLE_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_status_refresh_states'
          AND CONSTRAINT_NAME = 'ck_job_status_refresh_states_counts'
    ) THEN
        ALTER TABLE `job_status_refresh_states` ADD CONSTRAINT `ck_job_status_refresh_states_counts` CHECK (attempt_count >= 0 AND consecutive_failures >= 0 AND pending_status_count >= 0);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'import_tasks'
          AND COLUMN_NAME = 'resolution_status'
    ) THEN
        ALTER TABLE import_tasks
            ADD COLUMN resolution_status VARCHAR(16),
            ADD COLUMN resolution_retries INT NOT NULL DEFAULT 0,
            ADD COLUMN resolution_page INT NOT NULL DEFAULT 1,
            ADD COLUMN resolution_due_at DATETIME(6),
            ADD COLUMN resolution_error TEXT,
            ADD KEY ix_import_resolution_due (resolution_status, resolution_due_at, task_id);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'entity_evidences'
          AND COLUMN_NAME = 'extraction_model'
    ) THEN
        ALTER TABLE entity_evidences
            ADD COLUMN extraction_model VARCHAR(200),
            ADD COLUMN prompt_version VARCHAR(100),
            ADD COLUMN schema_version VARCHAR(100),
            ADD COLUMN locator_json JSON;
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'entity_evidences'
          AND COLUMN_NAME = 'search_vector'
    ) THEN
        ALTER TABLE entity_evidences
            DROP COLUMN search_text,
            DROP COLUMN search_vector;
    END IF;
    ALTER TABLE agent_run_events
        MODIFY COLUMN stream_sequence BIGINT NOT NULL DEFAULT 0;
END//
DELIMITER ;
CALL artifex_apply_async_task_migration();
DROP PROCEDURE IF EXISTS artifex_apply_async_task_migration;

-- One-time catch-up. Only successful imports with traceable version skills qualify.
UPDATE import_tasks t SET resolution_status='pending'
WHERE t.status='succeeded' AND t.deleted_at IS NULL AND t.resolution_status IS NULL
AND EXISTS (
    SELECT 1 FROM import_task_items i
    JOIN job_version_sources s ON s.workspace_id=i.workspace_id AND s.raw_posting_id=i.raw_posting_id
    JOIN job_version_skills k ON k.workspace_id=s.workspace_id AND k.job_version_id=s.job_version_id
    WHERE i.workspace_id=t.workspace_id AND i.task_id=t.task_id AND i.status='succeeded'
);

UPDATE extraction_revisions r
JOIN jobs j ON j.workspace_id=r.workspace_id AND j.job_id=r.job_id AND j.current_extraction_revision_id=r.revision_id
JOIN job_versions v ON v.workspace_id=j.workspace_id AND v.job_id=j.job_id AND v.version=j.current_version
SET r.quality_status='pending'
WHERE r.quality_status IS NULL AND j.status='published' AND v.review_status='published'
AND j.published_version=v.version AND EXISTS (
    SELECT 1 FROM job_version_sources s WHERE s.workspace_id=v.workspace_id AND s.job_version_id=v.job_version_id
    AND NOT EXISTS (SELECT 1 FROM job_quality_evaluations q WHERE q.workspace_id=s.workspace_id
        AND q.job_version_id=s.job_version_id AND q.raw_posting_id=s.raw_posting_id)
);

-- =============================================================================
-- =============================================================================
-- MySQL triggers matching the PostgreSQL agent/knowledge invariants
-- =============================================================================
DROP TRIGGER IF EXISTS trg_agent_run_events_workspace_stream_sequence;
DELIMITER //
CREATE TRIGGER trg_agent_run_events_workspace_stream_sequence
BEFORE INSERT ON agent_run_events
FOR EACH ROW
BEGIN
    DECLARE next_sequence BIGINT;
    IF NEW.stream_sequence IS NULL OR NEW.stream_sequence <= 0 THEN
        INSERT INTO agent_workspace_event_streams (workspace_id, head_sequence)
        VALUES (NEW.workspace_id, 1)
        ON DUPLICATE KEY UPDATE head_sequence = head_sequence + 1;
        SELECT head_sequence INTO next_sequence
        FROM agent_workspace_event_streams
        WHERE workspace_id = NEW.workspace_id;
        SET NEW.stream_sequence = next_sequence;
    END IF;
END//
DELIMITER ;

DROP TRIGGER IF EXISTS trg_job_content_relations_cross_source;
DELIMITER //
CREATE TRIGGER trg_job_content_relations_cross_source
BEFORE INSERT ON job_content_relations
FOR EACH ROW
BEGIN
    DECLARE left_source_id VARCHAR(128);
    DECLARE right_source_id VARCHAR(128);
    SELECT source_id INTO left_source_id
    FROM raw_job_postings
    WHERE raw_posting_id = NEW.left_raw_posting_id
      AND workspace_id = NEW.workspace_id
    LIMIT 1;
    SELECT source_id INTO right_source_id
    FROM raw_job_postings
    WHERE raw_posting_id = NEW.right_raw_posting_id
      AND workspace_id = NEW.workspace_id
    LIMIT 1;
    IF left_source_id IS NOT NULL AND left_source_id = right_source_id THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'job_content_relations only supports cross-source pairs';
    END IF;
END//
DELIMITER ;

-- =============================================================================
-- Python application tables (generated from SQLAlchemy models, MySQL 8.4)
-- =============================================================================

CREATE TABLE IF NOT EXISTS auth_audit_logs (
    `audit_id` VARCHAR(128) NOT NULL,
    `user_id` VARCHAR(128),
    `action` VARCHAR(100) NOT NULL,
    `result` VARCHAR(30) NOT NULL,
    `auth_method` VARCHAR(50) NOT NULL,
    `provider` VARCHAR(50),
    `request_id` VARCHAR(128),
    `client_ip` VARCHAR(100),
    `user_agent` VARCHAR(500),
    `error_code` VARCHAR(100),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`audit_id`),
    KEY ix_auth_audit_logs_created_at (`created_at`),
    KEY ix_auth_audit_logs_user_created (`user_id`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS auth_identities (
    `identity_id` VARCHAR(128) NOT NULL,
    `user_id` VARCHAR(128) NOT NULL,
    `provider` VARCHAR(100) NOT NULL,
    `subject` VARCHAR(500) NOT NULL,
    `provider_app_id` VARCHAR(200),
    `provider_user_id` VARCHAR(500),
    `provider_union_id` VARCHAR(500),
    `tenant_id` VARCHAR(500),
    `email_at_link` VARCHAR(320),
    `email_verified` BOOL,
    `phone` VARCHAR(100),
    `phone_verified` BOOL,
    `display_name` VARCHAR(200),
    `avatar_url` MEDIUMTEXT,
    `raw_profile` JSON,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `last_login_at` DATETIME(6),
    PRIMARY KEY (`identity_id`),
    KEY ix_auth_identities_user_id (`user_id`),
    UNIQUE KEY uq_auth_identities_local_subject (`provider`, `subject`, ((CASE WHEN provider = 'local' THEN 1 END))),
    UNIQUE KEY uq_auth_identities_user_provider (`user_id`, `provider`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS auth_login_throttles (
    `throttle_key` VARCHAR(64) NOT NULL,
    `attempt_count` INTEGER NOT NULL DEFAULT 0,
    `window_started_at` DATETIME(6) NOT NULL,
    `blocked_until` DATETIME(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`throttle_key`),
    KEY ix_auth_login_throttles_blocked_until (`blocked_until`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS crawl_profiles (
    `profile_id` VARCHAR(128) NOT NULL,
    `source_id` VARCHAR(128) NOT NULL,
    `version` INTEGER NOT NULL,
    `profile_json` JSON NOT NULL,
    `confidence` DECIMAL(5,4) NOT NULL,
    `test_report_json` JSON NOT NULL DEFAULT ('{}'),
    `profile_status` VARCHAR(20) NOT NULL,
    `created_by` VARCHAR(50) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `activated_at` DATETIME(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`profile_id`),
    UNIQUE KEY uq_crawl_profiles_source_version (`workspace_id`, `source_id`, `version`),
    KEY ix_crawl_profiles_source_status_version (`workspace_id`, `source_id`, `profile_status`, `version`),
    KEY ix_crawl_profiles_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS crawl_runs (
    `run_id` VARCHAR(128) NOT NULL,
    `source_id` VARCHAR(128) NOT NULL,
    `endpoint_id` VARCHAR(128),
    `profile_id` VARCHAR(128),
    `run_type` VARCHAR(20) NOT NULL,
    `trigger_type` VARCHAR(30) NOT NULL,
    `status` VARCHAR(20) NOT NULL,
    `requested_endpoint_ids` JSON,
    `reason` VARCHAR(500),
    `dedupe_key` VARCHAR(300),
    `started_at` DATETIME(6),
    `finished_at` DATETIME(6),
    `pages_fetched` INTEGER NOT NULL,
    `items_discovered` INTEGER NOT NULL,
    `known_items` INTEGER NOT NULL,
    `new_candidates` INTEGER NOT NULL,
    `new_jobs_created` INTEGER NOT NULL,
    `locator_updates` INTEGER NOT NULL,
    `failed_items` INTEGER NOT NULL,
    `error_summary` MEDIUMTEXT,
    `stats_json` JSON NOT NULL DEFAULT ('{}'),
    `locked_by` VARCHAR(200),
    `locked_until` DATETIME(6),
    `attempt_count` INTEGER NOT NULL DEFAULT 0,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`run_id`),
    UNIQUE KEY uq_crawl_runs_dedupe_key (`workspace_id`, `dedupe_key`),
    KEY ix_crawl_runs_claim (`status`, `locked_until`, `created_at`),
    KEY ix_crawl_runs_source_created (`workspace_id`, `source_id`, `created_at`),
    KEY ix_crawl_runs_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS data_source_endpoints (
    `endpoint_id` VARCHAR(128) NOT NULL,
    `source_id` VARCHAR(128) NOT NULL,
    `name` VARCHAR(200) NOT NULL,
    `url` MEDIUMTEXT NOT NULL,
    `endpoint_type` VARCHAR(30) NOT NULL,
    `fetch_mode` VARCHAR(20) NOT NULL,
    `scope_json` JSON NOT NULL DEFAULT ('{}'),
    `priority` INTEGER NOT NULL DEFAULT 100,
    `enabled` BOOL NOT NULL DEFAULT 1,
    `endpoint_status` VARCHAR(20) NOT NULL DEFAULT 'pending',
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`endpoint_id`),
    KEY ix_data_source_endpoints_source_enabled_priority (`workspace_id`, `source_id`, `enabled`, `priority`),
    KEY ix_data_source_endpoints_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS data_source_job_archive_states (
    `source_id` VARCHAR(128) NOT NULL,
    `job_id` VARCHAR(128) NOT NULL,
    `job_version_id` VARCHAR(128) NOT NULL,
    `job_status` VARCHAR(30) NOT NULL,
    `published_version` INTEGER,
    `version_review_status` VARCHAR(30) NOT NULL,
    `archived_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`source_id`, `job_id`),
    KEY ix_data_source_job_archive_states_source (`workspace_id`, `source_id`),
    KEY ix_data_source_job_archive_states_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS discovery_checkpoints (
    `checkpoint_id` VARCHAR(128) NOT NULL,
    `endpoint_id` VARCHAR(128) NOT NULL,
    `profile_id` VARCHAR(128) NOT NULL,
    `checkpoint_type` VARCHAR(20) NOT NULL,
    `checkpoint_json` JSON NOT NULL DEFAULT ('{}'),
    `last_successful_run_id` VARCHAR(128),
    `last_full_scan_at` DATETIME(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`checkpoint_id`),
    UNIQUE KEY uq_discovery_checkpoints_endpoint (`workspace_id`, `endpoint_id`),
    KEY ix_discovery_checkpoints_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS dynamic_knowledge_extraction_cache (
    `cache_id` VARCHAR(120) NOT NULL,
    `content_hash` VARCHAR(64) NOT NULL,
    `model` VARCHAR(200) NOT NULL,
    `prompt_version` VARCHAR(100) NOT NULL,
    `schema_version` VARCHAR(100) NOT NULL,
    `extraction_payload` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`cache_id`),
    UNIQUE KEY uq_dynamic_knowledge_extraction_cache_fingerprint (`workspace_id`, `content_hash`, `model`, `prompt_version`, `schema_version`),
    KEY ix_dynamic_knowledge_extraction_cache_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS dynamic_knowledge_ingestion_jobs (
    `job_id` VARCHAR(120) NOT NULL,
    `document_id` VARCHAR(120),
    `version_id` VARCHAR(120),
    `status` VARCHAR(20) NOT NULL,
    `attempt_count` INTEGER NOT NULL DEFAULT 0,
    `locked_by` VARCHAR(200),
    `locked_until` DATETIME(6),
    `next_attempt_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `started_at` DATETIME(6),
    `finished_at` DATETIME(6),
    `metrics` JSON NOT NULL,
    `error_message` MEDIUMTEXT,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`job_id`),
    UNIQUE KEY uq_dynamic_knowledge_ingestion_jobs_version (`workspace_id`, `version_id`),
    KEY ix_dynamic_knowledge_ingestion_jobs_claim (`status`, `next_attempt_at`, `locked_until`),
    KEY ix_dynamic_knowledge_ingestion_jobs_document_id (`document_id`),
    KEY ix_dynamic_knowledge_ingestion_jobs_version_id (`version_id`),
    KEY ix_dynamic_knowledge_ingestion_jobs_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_semantic_cache (
    `cache_key` VARCHAR(64) NOT NULL,
    `purpose` VARCHAR(100) NOT NULL,
    `input_digest` VARCHAR(64) NOT NULL,
    `prompt_version` VARCHAR(100) NOT NULL,
    `model_name` VARCHAR(300) NOT NULL,
    `result_payload` JSON NOT NULL,
    `input_tokens` INTEGER NOT NULL,
    `output_tokens` INTEGER NOT NULL,
    `latency_ms` INTEGER NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`cache_key`),
    UNIQUE KEY uq_ecosystem_semantic_cache_identity (`purpose`, `input_digest`, `prompt_version`, `model_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_skill_candidate_evidence (
    `candidate_id` VARCHAR(100) NOT NULL,
    `evidence_id` VARCHAR(64) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`candidate_id`, `evidence_id`),
    KEY ix_ecosystem_skill_candidate_evidence_evidence (`evidence_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_skill_candidate_topics (
    `candidate_id` VARCHAR(100) NOT NULL,
    `topic_id` VARCHAR(100) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`candidate_id`, `topic_id`),
    KEY ix_ecosystem_skill_candidate_topics_topic (`topic_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_skill_candidates (
    `candidate_id` VARCHAR(100) NOT NULL,
    `capability_id` VARCHAR(150) NOT NULL,
    `normalized_name` VARCHAR(300) NOT NULL,
    `name` VARCHAR(300) NOT NULL,
    `category` VARCHAR(50) NOT NULL,
    `description` MEDIUMTEXT NOT NULL,
    `lifecycle_state` VARCHAR(20) NOT NULL,
    `status` VARCHAR(20) NOT NULL,
    `confidence` DECIMAL(7,6) NOT NULL,
    `independent_event_count` INTEGER NOT NULL,
    `source_count` INTEGER NOT NULL,
    `source_role_count` INTEGER NOT NULL,
    `entity_count` INTEGER NOT NULL,
    `practice_source_count` INTEGER NOT NULL,
    `evidence_count` INTEGER NOT NULL,
    `aliases` JSON NOT NULL DEFAULT ('[]'),
    `verification_reasons` JSON NOT NULL DEFAULT ('[]'),
    `first_seen_at` DATETIME(6) NOT NULL,
    `last_seen_at` DATETIME(6) NOT NULL,
    `verified_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`candidate_id`),
    UNIQUE KEY uq_ecosystem_skill_candidates_capability (`capability_id`),
    UNIQUE KEY uq_ecosystem_skill_candidates_normalized_name (`normalized_name`),
    KEY ix_ecosystem_skill_candidates_capability_status (`capability_id`, `status`),
    KEY ix_ecosystem_skill_candidates_status_confidence (`status`, `confidence`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_source_response_cache (
    `cache_key` VARCHAR(64) NOT NULL,
    `source_type` VARCHAR(30) NOT NULL,
    `request_url` MEDIUMTEXT NOT NULL,
    `final_url` MEDIUMTEXT NOT NULL,
    `status_code` INTEGER NOT NULL,
    `content_type` VARCHAR(200) NOT NULL,
    `body` LONGBLOB NOT NULL,
    `body_encoding` VARCHAR(20) NOT NULL DEFAULT 'zlib',
    `content_digest` VARCHAR(64) NOT NULL,
    `fetched_at` DATETIME(6) NOT NULL,
    `expires_at` DATETIME(6) NOT NULL,
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`cache_key`),
    KEY ix_ecosystem_source_cache_expires (`expires_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_trend_evidence (
    `evidence_id` VARCHAR(64) NOT NULL,
    `source_type` VARCHAR(30) NOT NULL,
    `source_role` VARCHAR(40) NOT NULL,
    `source_item_id` VARCHAR(500) NOT NULL,
    `url` MEDIUMTEXT NOT NULL,
    `canonical_url` MEDIUMTEXT NOT NULL,
    `title` MEDIUMTEXT NOT NULL,
    `raw_text` MEDIUMTEXT NOT NULL,
    `published_at` DATETIME(6),
    `collected_at` DATETIME(6) NOT NULL,
    `time_window` VARCHAR(20) NOT NULL,
    `rank` INTEGER,
    `metrics` JSON NOT NULL DEFAULT ('{}'),
    `canonical_entity` MEDIUMTEXT,
    `entity_type` VARCHAR(50),
    `tags` JSON NOT NULL DEFAULT ('[]'),
    `language` VARCHAR(100),
    `source_weight` DECIMAL(7,6) NOT NULL,
    `content_digest` VARCHAR(64) NOT NULL,
    `first_seen_at` DATETIME(6) NOT NULL,
    `last_seen_at` DATETIME(6) NOT NULL,
    PRIMARY KEY (`evidence_id`),
    KEY ix_ecosystem_evidence_source_published (`source_type`, `published_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_trend_evidence_semantics (
    `evidence_id` VARCHAR(64) NOT NULL,
    `schema_version` VARCHAR(100) NOT NULL,
    `entities` JSON NOT NULL,
    `concepts` JSON NOT NULL,
    `ecosystems` JSON NOT NULL,
    `categories` JSON NOT NULL,
    `use_cases` JSON NOT NULL,
    `embedding` JSON NOT NULL,
    `embedding_model` VARCHAR(200) NOT NULL,
    `resolution_state` VARCHAR(30) NOT NULL,
    `novelty_hint` DECIMAL(7,6) NOT NULL,
    `quality_score` DECIMAL(7,6) NOT NULL,
    `source_quality_score` DECIMAL(7,6) NOT NULL,
    `matched_topic_ids` JSON NOT NULL,
    `strong_singleton` BOOL NOT NULL DEFAULT 0,
    `reason_codes` JSON NOT NULL,
    `analyzed_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`evidence_id`),
    KEY ix_ecosystem_evidence_semantics_resolution (`resolution_state`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_trend_novelty_candidates (
    `candidate_id` VARCHAR(64) NOT NULL,
    `scan_run_id` VARCHAR(64) NOT NULL,
    `evidence_id` VARCHAR(64) NOT NULL,
    `cluster_id` VARCHAR(64),
    `status` VARCHAR(20) NOT NULL,
    `proposed_topic_id` VARCHAR(100),
    `confidence` DECIMAL(7,6) NOT NULL,
    `discovery_method` VARCHAR(40),
    `reason_codes` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`candidate_id`),
    UNIQUE KEY uq_ecosystem_novelty_scan_evidence (`scan_run_id`, `evidence_id`),
    KEY ix_ecosystem_novelty_cluster (`cluster_id`),
    KEY ix_ecosystem_novelty_status_created (`status`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_trend_scan_evidence (
    `scan_run_id` VARCHAR(64) NOT NULL,
    `evidence_id` VARCHAR(64) NOT NULL,
    PRIMARY KEY (`scan_run_id`, `evidence_id`),
    KEY ix_ecosystem_scan_evidence_evidence (`evidence_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_trend_scan_runs (
    `scan_run_id` VARCHAR(64) NOT NULL,
    `previous_scan_run_id` VARCHAR(64),
    `status` VARCHAR(20) NOT NULL,
    `taxonomy_version` VARCHAR(100) NOT NULL,
    `source_policy_version` VARCHAR(100) NOT NULL,
    `requested_sources` JSON NOT NULL DEFAULT ('[]'),
    `source_results` JSON NOT NULL DEFAULT ('[]'),
    `evidence_count` INTEGER NOT NULL DEFAULT 0,
    `matched_evidence_count` INTEGER NOT NULL DEFAULT 0,
    `topic_count` INTEGER NOT NULL DEFAULT 0,
    `novel_evidence_count` INTEGER NOT NULL DEFAULT 0,
    `ambiguous_evidence_count` INTEGER NOT NULL DEFAULT 0,
    `noise_evidence_count` INTEGER NOT NULL DEFAULT 0,
    `discovered_topic_count` INTEGER NOT NULL DEFAULT 0,
    `fetch_request_count` INTEGER NOT NULL DEFAULT 0,
    `web_request_count` INTEGER NOT NULL DEFAULT 0,
    `cache_hit_count` INTEGER NOT NULL DEFAULT 0,
    `llm_request_count` INTEGER NOT NULL DEFAULT 0,
    `llm_tokens` INTEGER NOT NULL DEFAULT 0,
    `duration_ms` INTEGER NOT NULL DEFAULT 0,
    `stage_timings_ms` JSON NOT NULL DEFAULT ('{}'),
    `error_code` VARCHAR(100),
    `error_message` MEDIUMTEXT,
    `started_at` DATETIME(6) NOT NULL,
    `finished_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`scan_run_id`),
    KEY ix_ecosystem_trend_scan_runs_status_finished (`status`, `finished_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_trend_topic_aliases (
    `alias_id` VARCHAR(64) NOT NULL,
    `topic_id` VARCHAR(100) NOT NULL,
    `alias` VARCHAR(300) NOT NULL,
    `normalized_alias` VARCHAR(300) NOT NULL,
    `alias_type` VARCHAR(40) NOT NULL,
    `source` VARCHAR(60) NOT NULL,
    `confidence` DECIMAL(7,6) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`alias_id`),
    UNIQUE KEY uq_ecosystem_topic_aliases_topic_alias (`topic_id`, `normalized_alias`),
    KEY ix_ecosystem_topic_aliases_normalized (`normalized_alias`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_trend_topic_evidence (
    `topic_snapshot_id` VARCHAR(64) NOT NULL,
    `evidence_id` VARCHAR(64) NOT NULL,
    PRIMARY KEY (`topic_snapshot_id`, `evidence_id`),
    KEY ix_ecosystem_topic_evidence_evidence (`evidence_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_trend_topic_snapshots (
    `topic_snapshot_id` VARCHAR(64) NOT NULL,
    `scan_run_id` VARCHAR(64) NOT NULL,
    `topic_id` VARCHAR(100) NOT NULL,
    `lifecycle_state` VARCHAR(20) NOT NULL,
    `confidence` DECIMAL(7,6) NOT NULL,
    `signal_payload` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`topic_snapshot_id`),
    UNIQUE KEY uq_ecosystem_topic_snapshots_run_topic (`scan_run_id`, `topic_id`),
    KEY ix_ecosystem_topic_snapshots_topic_created (`topic_id`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ecosystem_trend_topics (
    `topic_id` VARCHAR(100) NOT NULL,
    `canonical_name` VARCHAR(300) NOT NULL,
    `normalized_name` VARCHAR(300) NOT NULL,
    `display_name` VARCHAR(300) NOT NULL,
    `description` MEDIUMTEXT NOT NULL,
    `topic_type` VARCHAR(60) NOT NULL,
    `parent_topic_id` VARCHAR(100),
    `embedding` JSON NOT NULL DEFAULT ('[]'),
    `ecosystems` JSON NOT NULL DEFAULT ('[]'),
    `categories` JSON NOT NULL DEFAULT ('[]'),
    `concepts` JSON NOT NULL DEFAULT ('[]'),
    `use_cases` JSON NOT NULL DEFAULT ('[]'),
    `lifecycle_state` VARCHAR(20) NOT NULL,
    `confidence` DECIMAL(7,6) NOT NULL,
    `created_by` VARCHAR(60) NOT NULL,
    `discovery_method` VARCHAR(40) NOT NULL,
    `first_seen_at` DATETIME(6) NOT NULL,
    `last_seen_at` DATETIME(6) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`topic_id`),
    UNIQUE KEY uq_ecosystem_topics_parent_normalized_name (`normalized_name`, `parent_topic_id`),
    KEY ix_ecosystem_topics_lifecycle_last_seen (`lifecycle_state`, `last_seen_at`),
    KEY ix_ecosystem_topics_normalized_name (`normalized_name`),
    KEY ix_ecosystem_topics_parent (`parent_topic_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS evaluation_cases (
    `case_id` VARCHAR(64) NOT NULL,
    `dataset_id` VARCHAR(64) NOT NULL,
    `external_case_id` VARCHAR(100) NOT NULL,
    `input_summary` MEDIUMTEXT NOT NULL,
    `expected` JSON NOT NULL,
    `actual` JSON NOT NULL,
    `metadata` JSON NOT NULL DEFAULT ('{}'),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`case_id`),
    UNIQUE KEY uq_evaluation_cases_dataset_external (`workspace_id`, `dataset_id`, `external_case_id`),
    UNIQUE KEY uq_evaluation_cases_workspace_case (`workspace_id`, `case_id`),
    KEY ix_evaluation_cases_dataset (`workspace_id`, `dataset_id`, `external_case_id`),
    KEY ix_evaluation_cases_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS evaluation_failures (
    `failure_id` VARCHAR(64) NOT NULL,
    `run_id` VARCHAR(64) NOT NULL,
    `case_id` VARCHAR(64) NOT NULL,
    `input_summary` MEDIUMTEXT NOT NULL,
    `expected` JSON NOT NULL,
    `actual` JSON NOT NULL,
    `error_type` VARCHAR(100) NOT NULL,
    `note` MEDIUMTEXT,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`failure_id`),
    UNIQUE KEY uq_evaluation_failures_workspace_failure (`workspace_id`, `failure_id`),
    KEY ix_evaluation_failures_run_created (`workspace_id`, `run_id`, `created_at`),
    KEY ix_evaluation_failures_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS graph_snapshots (
    `snapshot_id` VARCHAR(128) NOT NULL,
    `label` VARCHAR(200),
    `job_count` INTEGER NOT NULL,
    `skill_count` INTEGER NOT NULL,
    `field_count` INTEGER NOT NULL,
    `evidence_count` INTEGER NOT NULL,
    `source_count` INTEGER NOT NULL,
    `edge_count` INTEGER NOT NULL,
    `payload` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `rebuild_started_at` DATETIME(6),
    `rebuild_completed_at` DATETIME(6),
    `status` VARCHAR(20) NOT NULL DEFAULT 'ready',
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`snapshot_id`),
    KEY ix_graph_snapshots_created_at (`created_at`),
    KEY ix_graph_snapshots_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_candidates (
    `candidate_id` VARCHAR(128) NOT NULL,
    `source_id` VARCHAR(128) NOT NULL,
    `endpoint_id` VARCHAR(128) NOT NULL,
    `crawl_run_id` VARCHAR(128) NOT NULL,
    `source_job_key` MEDIUMTEXT NOT NULL,
    `identity_kind` VARCHAR(30) NOT NULL,
    `external_job_id` MEDIUMTEXT,
    `observed_detail_url` MEDIUMTEXT,
    `observed_title` VARCHAR(300),
    `observed_location` VARCHAR(200),
    `observed_date_posted` DATETIME(6),
    `discovery_context_json` JSON NOT NULL DEFAULT ('{}'),
    `candidate_status` VARCHAR(30) NOT NULL,
    `import_task_id` VARCHAR(128),
    `attempt_count` INTEGER NOT NULL DEFAULT 0,
    `next_retry_at` DATETIME(6),
    `last_error` MEDIUMTEXT,
    `locked_by` VARCHAR(200),
    `locked_until` DATETIME(6),
    `first_discovered_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`candidate_id`),
    KEY ix_job_candidates_claim (`candidate_status`, `next_retry_at`, `locked_until`, `first_discovered_at`),
    KEY ix_job_candidates_unassigned_review_source (`workspace_id`, `source_id`, `crawl_run_id`),
    KEY ix_job_candidates_workspace_first_discovered (`workspace_id`, `first_discovered_at`, `candidate_id`),
    KEY ix_job_candidates_workspace_id (`workspace_id`),
    KEY ix_job_candidates_workspace_run_first (`workspace_id`, `crawl_run_id`, `first_discovered_at`, `candidate_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_discovery_occurrences (
    `occurrence_id` BIGINT NOT NULL AUTO_INCREMENT,
    `binding_id` VARCHAR(128) NOT NULL,
    `crawl_run_id` VARCHAR(128) NOT NULL,
    `endpoint_id` VARCHAR(128) NOT NULL,
    `listing_url` MEDIUMTEXT NOT NULL,
    `page_no` INTEGER,
    `cursor_token` MEDIUMTEXT,
    `item_index` INTEGER,
    `observed_detail_url` MEDIUMTEXT,
    `observed_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`occurrence_id`),
    KEY ix_job_discovery_occurrences_binding_observed (`workspace_id`, `binding_id`, `observed_at`),
    KEY ix_job_discovery_occurrences_retention (`observed_at`),
    KEY ix_job_discovery_occurrences_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_evolution_changes (
    `change_id` VARCHAR(64) NOT NULL,
    `evolution_id` VARCHAR(64) NOT NULL,
    `skill_id` VARCHAR(128) NOT NULL,
    `skill_name` VARCHAR(200) NOT NULL,
    `change_type` VARCHAR(20) NOT NULL,
    `confidence` DECIMAL(5,4) NOT NULL,
    `summary` MEDIUMTEXT NOT NULL,
    `evidence_ids` JSON NOT NULL,
    `evidence_raw_posting_ids` JSON NOT NULL,
    `early_count` INTEGER NOT NULL,
    `recent_count` INTEGER NOT NULL,
    `early_share` DECIMAL(5,4) NOT NULL,
    `recent_share` DECIMAL(5,4) NOT NULL,
    `z_score` DECIMAL(8,4) NOT NULL,
    `decision` VARCHAR(20) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`change_id`),
    KEY ix_job_evolution_changes_change_type (`change_type`),
    KEY ix_job_evolution_changes_evolution_id (`evolution_id`),
    KEY ix_job_evolution_changes_run (`evolution_id`),
    KEY ix_job_evolution_changes_skill_id (`skill_id`),
    KEY ix_job_evolution_changes_workspace_id (`workspace_id`),
    KEY ix_job_evolution_changes_workspace_run (`workspace_id`, `evolution_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_evolution_runs (
    `evolution_id` VARCHAR(64) NOT NULL,
    `job_id` VARCHAR(128) NOT NULL,
    `job_name` VARCHAR(300) NOT NULL,
    `base_job_version` INTEGER NOT NULL,
    `source_ids` JSON NOT NULL,
    `baseline_start` DATE NOT NULL,
    `baseline_end` DATE NOT NULL,
    `current_start` DATE NOT NULL,
    `current_end` DATE NOT NULL,
    `confidence_min` DECIMAL(5,4) NOT NULL,
    `status` VARCHAR(20) NOT NULL,
    `analysis_version` VARCHAR(100) NOT NULL,
    `input_digest` VARCHAR(64) NOT NULL,
    `readiness` JSON NOT NULL,
    `analysis_config` JSON NOT NULL DEFAULT ('{}'),
    `analysis_diagnostics` JSON NOT NULL DEFAULT ('{}'),
    `analysis_events` JSON NOT NULL DEFAULT ('[]'),
    `analysis_profile_hash` VARCHAR(64),
    `ready` BOOL NOT NULL DEFAULT 0,
    `baseline_posting_count` INTEGER NOT NULL,
    `current_posting_count` INTEGER NOT NULL,
    `skills_evaluated` INTEGER NOT NULL,
    `change_count` INTEGER NOT NULL,
    `applied_job_version` INTEGER,
    `applied_profile_version_id` VARCHAR(64),
    `reviewer` VARCHAR(200),
    `review_note` MEDIUMTEXT,
    `approval_digest` VARCHAR(64),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `approved_at` DATETIME(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`evolution_id`),
    UNIQUE KEY uq_job_evolution_runs_workspace_job_input (`workspace_id`, `job_id`, `input_digest`),
    KEY ix_job_evolution_runs_job_created (`job_id`, `created_at`),
    KEY ix_job_evolution_runs_job_id (`job_id`),
    KEY ix_job_evolution_runs_workspace_created (`workspace_id`, `created_at`),
    KEY ix_job_evolution_runs_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_locators (
    `locator_id` VARCHAR(128) NOT NULL,
    `binding_id` VARCHAR(128) NOT NULL,
    `locator_type` VARCHAR(30) NOT NULL,
    `locator_json` JSON NOT NULL,
    `locator_fingerprint` VARCHAR(64) NOT NULL,
    `priority` INTEGER NOT NULL,
    `health_score` DECIMAL(5,4) NOT NULL,
    `locator_status` VARCHAR(20) NOT NULL,
    `profile_id` VARCHAR(128),
    `last_success_at` DATETIME(6),
    `last_failure_at` DATETIME(6),
    `consecutive_failures` INTEGER NOT NULL DEFAULT 0,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`locator_id`),
    UNIQUE KEY uq_job_locators_binding_fingerprint (`workspace_id`, `binding_id`, `locator_type`, `locator_fingerprint`),
    KEY ix_job_locators_binding_rank (`workspace_id`, `binding_id`, `locator_status`, `priority`, `health_score`),
    KEY ix_job_locators_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_match_requirements (
    `requirement_id` VARCHAR(64) NOT NULL,
    `job_profile_run_id` VARCHAR(64) NOT NULL,
    `category` VARCHAR(30) NOT NULL,
    `necessity` VARCHAR(30) NOT NULL,
    `priority` INTEGER NOT NULL,
    `statement` MEDIUMTEXT NOT NULL,
    `canonical_skill_id` VARCHAR(128),
    `requirement_data` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`requirement_id`),
    KEY ix_job_match_requirements_profile_priority (`job_profile_run_id`, `necessity`, `priority`),
    KEY ix_job_match_requirements_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_source_bindings (
    `binding_id` VARCHAR(128) NOT NULL,
    `job_id` VARCHAR(128) NOT NULL,
    `source_id` VARCHAR(128) NOT NULL,
    `source_job_key` MEDIUMTEXT NOT NULL,
    `external_job_id` MEDIUMTEXT,
    `current_locator_id` VARCHAR(128),
    `first_discovered_at` DATETIME(6) NOT NULL,
    `last_observed_in_listing_at` DATETIME(6),
    `last_locator_verified_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`binding_id`),
    KEY ix_job_source_bindings_job (`workspace_id`, `job_id`),
    KEY ix_job_source_bindings_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS job_success_profile_build_runs (
    `job_profile_run_id` VARCHAR(64) NOT NULL,
    `job_id` VARCHAR(128) NOT NULL,
    `job_version_id` VARCHAR(128) NOT NULL,
    `status` VARCHAR(20) NOT NULL,
    `builder_version` VARCHAR(80) NOT NULL,
    `profile` JSON,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `finished_at` DATETIME(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`job_profile_run_id`),
    UNIQUE KEY uq_job_success_profile_version_builder (`workspace_id`, `job_version_id`, `builder_version`),
    KEY ix_job_success_profile_build_runs_job (`workspace_id`, `job_id`),
    KEY ix_job_success_profile_build_runs_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS knowledge_skill_candidates (
    `candidate_id` VARCHAR(120) NOT NULL,
    `normalized_name` VARCHAR(300) NOT NULL,
    `entity_id` VARCHAR(120),
    `first_seen_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `mention_count` INTEGER NOT NULL DEFAULT 1,
    `corroboration_score` DECIMAL(5,4) NOT NULL DEFAULT 0,
    `status` VARCHAR(20) NOT NULL,
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`candidate_id`),
    UNIQUE KEY uq_knowledge_skill_candidates_name (`workspace_id`, `normalized_name`),
    KEY ix_knowledge_skill_candidates_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS learning_path_progress_events (
    `event_id` VARCHAR(64) NOT NULL,
    `learning_path_id` VARCHAR(64) NOT NULL,
    `step_order` INTEGER NOT NULL,
    `status` VARCHAR(30) NOT NULL,
    `evidence_refs` JSON NOT NULL DEFAULT ('[]'),
    `note` MEDIUMTEXT,
    `assessment_match_id` VARCHAR(64),
    `observed_at` DATETIME(6) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`event_id`),
    UNIQUE KEY uq_learning_path_progress_events_workspace_event (`workspace_id`, `event_id`),
    KEY ix_learning_path_progress_events_path_observed (`workspace_id`, `learning_path_id`, `observed_at`, `created_at`, `event_id`),
    KEY ix_learning_path_progress_events_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS learning_path_steps (
    `learning_path_step_id` VARCHAR(64) NOT NULL,
    `learning_path_id` VARCHAR(64) NOT NULL,
    `match_id` VARCHAR(64) NOT NULL,
    `step_order` INTEGER NOT NULL,
    `title` VARCHAR(300) NOT NULL,
    `target_skills` JSON NOT NULL,
    `deliverable` MEDIUMTEXT NOT NULL,
    `resources` JSON,
    `planning_details` JSON NOT NULL DEFAULT ('{}'),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`learning_path_step_id`),
    KEY ix_learning_path_steps_match (`match_id`),
    KEY ix_learning_path_steps_path (`learning_path_id`, `step_order`),
    KEY ix_learning_path_steps_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS learning_paths (
    `learning_path_id` VARCHAR(64) NOT NULL,
    `match_id` VARCHAR(64) NOT NULL,
    `planning_metadata` JSON NOT NULL DEFAULT ('{}'),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`learning_path_id`),
    UNIQUE KEY uq_learning_paths_workspace_path (`workspace_id`, `learning_path_id`),
    KEY ix_learning_paths_match_created (`match_id`, `created_at`),
    KEY ix_learning_paths_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS local_password_credentials (
    `identity_id` VARCHAR(128) NOT NULL,
    `password_hash` MEDIUMTEXT NOT NULL,
    `bootstrap` BOOL NOT NULL DEFAULT 0,
    `bootstrap_expires_at` DATETIME(6),
    `bootstrap_consumed_at` DATETIME(6),
    `password_changed_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`identity_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS match_requirement_assessments (
    `assessment_id` VARCHAR(64) NOT NULL,
    `match_id` VARCHAR(64) NOT NULL,
    `requirement_id` VARCHAR(64) NOT NULL,
    `evidence_run_id` VARCHAR(64),
    `verdict` VARCHAR(30) NOT NULL,
    `confidence` DECIMAL(5,4) NOT NULL,
    `assessment_data` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`assessment_id`),
    UNIQUE KEY uq_match_requirement_assessments_match_requirement (`match_id`, `requirement_id`),
    KEY ix_match_requirement_assessments_match (`match_id`, `verdict`),
    KEY ix_match_requirement_assessments_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS organization_audit_logs (
    `audit_id` VARCHAR(128) NOT NULL,
    `organization_id` VARCHAR(128) NOT NULL,
    `actor_id` VARCHAR(128),
    `action` VARCHAR(100) NOT NULL,
    `before_data` JSON,
    `after_data` JSON,
    `request_id` VARCHAR(100),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`audit_id`),
    KEY ix_organization_audit_logs_actor_id (`actor_id`),
    KEY ix_organization_audit_logs_organization_created (`organization_id`, `created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS organization_creation_idempotency (
    `idempotency_id` VARCHAR(128) NOT NULL,
    `created_by_user_id` VARCHAR(128) NOT NULL,
    `idempotency_key` VARCHAR(200) NOT NULL,
    `request_digest` VARCHAR(64) NOT NULL,
    `organization_id` VARCHAR(128) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`idempotency_id`),
    UNIQUE KEY uq_organization_creation_idempotency_organization_id (`organization_id`),
    UNIQUE KEY uq_organization_creation_idempotency_request (`created_by_user_id`, `idempotency_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS organization_memberships (
    `organization_id` VARCHAR(128) NOT NULL,
    `user_id` VARCHAR(128) NOT NULL,
    `role` VARCHAR(30) NOT NULL DEFAULT 'member',
    `joined_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`organization_id`, `user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS recommendation_items (
    `recommendation_item_id` VARCHAR(64) NOT NULL,
    `recommendation_id` VARCHAR(64) NOT NULL,
    `match_id` VARCHAR(64) NOT NULL,
    `skill_id` VARCHAR(128),
    `title` VARCHAR(300) NOT NULL,
    `priority` VARCHAR(20) NOT NULL,
    `reason` MEDIUMTEXT NOT NULL,
    `evidence_ids` JSON NOT NULL,
    `suggested_actions` JSON NOT NULL,
    `planning_details` JSON NOT NULL DEFAULT ('{}'),
    `score` DECIMAL(5,4) NOT NULL,
    `sort_order` INTEGER NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`recommendation_item_id`),
    KEY ix_recommendation_items_match (`match_id`),
    KEY ix_recommendation_items_recommendation (`recommendation_id`, `sort_order`),
    KEY ix_recommendation_items_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS recommendations (
    `recommendation_id` VARCHAR(64) NOT NULL,
    `match_id` VARCHAR(64) NOT NULL,
    `planning_metadata` JSON NOT NULL DEFAULT ('{}'),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`recommendation_id`),
    UNIQUE KEY uq_recommendations_workspace_recommendation (`workspace_id`, `recommendation_id`),
    KEY ix_recommendations_match_created (`match_id`, `created_at`),
    KEY ix_recommendations_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS role_capability_candidates (
    `candidate_id` VARCHAR(64) NOT NULL,
    `evolution_id` VARCHAR(64) NOT NULL,
    `item_type` VARCHAR(30) NOT NULL,
    `item_id` VARCHAR(200) NOT NULL,
    `name` VARCHAR(300) NOT NULL,
    `requirement_level` VARCHAR(20) NOT NULL,
    `trend_state` VARCHAR(20) NOT NULL,
    `scope` VARCHAR(30) NOT NULL,
    `confidence` DECIMAL(7,6) NOT NULL,
    `publishable` BOOL NOT NULL,
    `decision` VARCHAR(20) NOT NULL DEFAULT 'pending',
    `payload` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`candidate_id`),
    UNIQUE KEY uq_role_capability_candidates_run_item (`evolution_id`, `item_type`, `item_id`),
    KEY ix_role_capability_candidates_workspace_id (`workspace_id`),
    KEY ix_role_capability_candidates_workspace_run (`workspace_id`, `evolution_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS role_capability_profile_items (
    `profile_item_id` VARCHAR(64) NOT NULL,
    `profile_version_id` VARCHAR(64) NOT NULL,
    `item_type` VARCHAR(30) NOT NULL,
    `item_id` VARCHAR(200) NOT NULL,
    `name` VARCHAR(300) NOT NULL,
    `requirement_level` VARCHAR(20) NOT NULL,
    `trend_state` VARCHAR(20) NOT NULL,
    `scope` VARCHAR(30) NOT NULL,
    `confidence` DECIMAL(7,6) NOT NULL,
    `payload` JSON NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`profile_item_id`),
    UNIQUE KEY uq_role_capability_profile_items_profile_item (`profile_version_id`, `item_type`, `item_id`),
    KEY ix_role_capability_profile_items_workspace_id (`workspace_id`),
    KEY ix_role_capability_profile_items_workspace_profile (`workspace_id`, `profile_version_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS role_capability_profile_versions (
    `profile_version_id` VARCHAR(64) NOT NULL,
    `job_id` VARCHAR(128) NOT NULL,
    `source_evolution_id` VARCHAR(64) NOT NULL,
    `previous_profile_version_id` VARCHAR(64),
    `version` INTEGER NOT NULL,
    `profile_hash` VARCHAR(64) NOT NULL,
    `algorithm_version` VARCHAR(100) NOT NULL,
    `status` VARCHAR(20) NOT NULL DEFAULT 'published',
    `published_by` VARCHAR(200) NOT NULL,
    `publish_note` MEDIUMTEXT,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `published_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`profile_version_id`),
    UNIQUE KEY uq_role_capability_profiles_workspace_evolution (`workspace_id`, `source_evolution_id`),
    UNIQUE KEY uq_role_capability_profiles_workspace_job_version (`workspace_id`, `job_id`, `version`),
    KEY ix_role_capability_profile_versions_workspace_id (`workspace_id`),
    KEY ix_role_capability_profiles_workspace_job_published (`workspace_id`, `job_id`, `published_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS role_capability_supplement_runs (
    `supplement_run_id` VARCHAR(64) NOT NULL,
    `source_evolution_id` VARCHAR(64) NOT NULL,
    `result_evolution_id` VARCHAR(64),
    `job_id` VARCHAR(128) NOT NULL,
    `job_name` VARCHAR(300) NOT NULL,
    `role_field` VARCHAR(64) NOT NULL,
    `role_level` VARCHAR(30) NOT NULL,
    `baseline_start` DATE NOT NULL,
    `baseline_end` DATE NOT NULL,
    `current_start` DATE NOT NULL,
    `current_end` DATE NOT NULL,
    `min_confidence` DECIMAL(5,4) NOT NULL,
    `target_cohort` JSON NOT NULL,
    `status` VARCHAR(30) NOT NULL DEFAULT 'pending',
    `dedupe_key` VARCHAR(64) NOT NULL,
    `trigger_reason_codes` JSON NOT NULL DEFAULT ('[]'),
    `trigger_diagnostics` JSON NOT NULL DEFAULT ('{}'),
    `search_log` JSON NOT NULL DEFAULT ('[]'),
    `result_ready` BOOL NOT NULL DEFAULT 0,
    `error_code` VARCHAR(100),
    `error_message` MEDIUMTEXT,
    `next_check_at` DATETIME(6),
    `locked_by` VARCHAR(200),
    `locked_until` DATETIME(6),
    `attempt_count` INTEGER NOT NULL DEFAULT 0,
    `failure_count` INTEGER NOT NULL DEFAULT 0,
    `started_at` DATETIME(6),
    `finished_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`supplement_run_id`),
    UNIQUE KEY uq_role_capability_supplement_runs_dedupe (`workspace_id`, `dedupe_key`),
    KEY ix_role_capability_supplement_runs_claim (`status`, `next_check_at`, `locked_until`, `created_at`),
    KEY ix_role_capability_supplement_runs_job_created (`workspace_id`, `job_id`, `created_at`),
    KEY ix_role_capability_supplement_runs_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS role_capability_web_retrievals (
    `retrieval_id` VARCHAR(64) NOT NULL,
    `supplement_run_id` VARCHAR(64) NOT NULL,
    `target_window` VARCHAR(20) NOT NULL,
    `observed_window` VARCHAR(20),
    `origin` VARCHAR(20) NOT NULL DEFAULT 'websearch',
    `query` VARCHAR(300) NOT NULL,
    `provider` VARCHAR(100) NOT NULL,
    `search_rank` INTEGER NOT NULL,
    `result_title` VARCHAR(300) NOT NULL,
    `result_snippet` VARCHAR(500) NOT NULL,
    `result_source` VARCHAR(100) NOT NULL,
    `requested_url` MEDIUMTEXT NOT NULL,
    `final_url` MEDIUMTEXT,
    `source_domain` VARCHAR(253) NOT NULL,
    `status` VARCHAR(30) NOT NULL DEFAULT 'discovered',
    `http_status_code` INTEGER,
    `content_type` VARCHAR(200),
    `content_digest` VARCHAR(80),
    `content_bytes` INTEGER,
    `observed_title` VARCHAR(300),
    `observed_company` VARCHAR(300),
    `observed_location` VARCHAR(300),
    `observed_published_at` DATETIME(6),
    `source_id` VARCHAR(128),
    `import_task_id` VARCHAR(128),
    `import_retry_count` INTEGER NOT NULL DEFAULT 0,
    `import_attempts` JSON NOT NULL DEFAULT ('[]'),
    `next_import_retry_at` DATETIME(6),
    `raw_posting_id` VARCHAR(128),
    `extraction_id` VARCHAR(128),
    `matched_job_id` VARCHAR(128),
    `job_version_id` VARCHAR(128),
    `fetch_mode` VARCHAR(20),
    `crawl4ai_used` BOOL NOT NULL DEFAULT 0,
    `duplicate_content` BOOL NOT NULL DEFAULT 0,
    `role_match_confidence` DECIMAL(7,6),
    `extraction_cohort` JSON,
    `decision_reason_codes` JSON NOT NULL DEFAULT ('[]'),
    `error_code` VARCHAR(100),
    `error_message` MEDIUMTEXT,
    `searched_at` DATETIME(6) NOT NULL,
    `fetched_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`retrieval_id`),
    KEY ix_role_capability_web_retrievals_extraction (`workspace_id`, `extraction_id`),
    KEY ix_role_capability_web_retrievals_run_status (`workspace_id`, `supplement_run_id`, `status`),
    KEY ix_role_capability_web_retrievals_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS role_taxonomy_relations (
    `relation_id` VARCHAR(64) NOT NULL,
    `parent_job_id` VARCHAR(128) NOT NULL,
    `child_job_id` VARCHAR(128) NOT NULL,
    `relation_type` VARCHAR(30) NOT NULL DEFAULT 'specialization',
    `confidence` DECIMAL(5,4) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`relation_id`),
    UNIQUE KEY uq_role_taxonomy_relations_parent_child (`workspace_id`, `parent_job_id`, `child_job_id`),
    KEY ix_role_taxonomy_relations_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS skill_profile_policies (
    `policy_id` VARCHAR(64) NOT NULL,
    `skill_id` VARCHAR(128) NOT NULL,
    `semantic_class` VARCHAR(30) NOT NULL,
    `generic_context` BOOL NOT NULL,
    `profile_eligible` BOOL NOT NULL,
    `requires_context_resolution` BOOL NOT NULL,
    `context_family` VARCHAR(100),
    `rule_version` VARCHAR(100) NOT NULL,
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `workspace_id` VARCHAR(128) NOT NULL,
    PRIMARY KEY (`policy_id`),
    UNIQUE KEY uq_skill_profile_policies_skill (`workspace_id`, `skill_id`),
    KEY ix_skill_profile_policies_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS sso_oauth_states (
    `state_id` VARCHAR(128) NOT NULL,
    `state_hash` VARCHAR(64) NOT NULL,
    `provider` VARCHAR(30) NOT NULL,
    `operation` VARCHAR(20) NOT NULL,
    `user_id` VARCHAR(128),
    `redirect_target` MEDIUMTEXT,
    `authorization_code_hash` VARCHAR(64),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `expires_at` DATETIME(6) NOT NULL,
    `consumed_at` DATETIME(6),
    PRIMARY KEY (`state_id`),
    UNIQUE KEY uq_sso_oauth_states_1 (`state_hash`),
    KEY ix_sso_oauth_states_expires_at (`expires_at`),
    KEY ix_sso_oauth_states_user_id (`user_id`),
    UNIQUE KEY uq_sso_oauth_states_provider_code (`provider`, `authorization_code_hash`, ((CASE WHEN authorization_code_hash IS NOT NULL THEN 1 END)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS user_avatars (
    `user_id` VARCHAR(128) NOT NULL,
    `content_type` VARCHAR(20) NOT NULL,
    `content` LONGBLOB NOT NULL,
    `size_bytes` INTEGER NOT NULL,
    `checksum_sha256` VARCHAR(64) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `updated_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS workspace_api_keys (
    `api_key_id` VARCHAR(128) NOT NULL,
    `workspace_id` VARCHAR(128) NOT NULL,
    `name` VARCHAR(200) NOT NULL,
    `token_prefix` VARCHAR(24) NOT NULL,
    `token_hash` VARCHAR(64) NOT NULL,
    `role` VARCHAR(30) NOT NULL,
    `created_by_user_id` VARCHAR(128) NOT NULL,
    `expires_at` DATETIME(6),
    `revoked_at` DATETIME(6),
    `last_used_at` DATETIME(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`api_key_id`),
    UNIQUE KEY uq_workspace_api_keys_1 (`token_hash`),
    KEY ix_workspace_api_keys_token_prefix (`token_prefix`),
    KEY ix_workspace_api_keys_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS workspace_creation_idempotency (
    `idempotency_id` VARCHAR(128) NOT NULL,
    `organization_id` VARCHAR(128) NOT NULL,
    `created_by_user_id` VARCHAR(128) NOT NULL,
    `idempotency_key` VARCHAR(200) NOT NULL,
    `request_digest` VARCHAR(64) NOT NULL,
    `workspace_id` VARCHAR(128) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`idempotency_id`),
    UNIQUE KEY uq_workspace_creation_idempotency_request (`organization_id`, `created_by_user_id`, `idempotency_key`),
    UNIQUE KEY uq_workspace_creation_idempotency_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS workspace_invitations (
    `invitation_id` VARCHAR(128) NOT NULL,
    `workspace_id` VARCHAR(128) NOT NULL,
    `email_normalized` VARCHAR(320) NOT NULL,
    `role` VARCHAR(30) NOT NULL,
    `token_hash` VARCHAR(64) NOT NULL,
    `invited_by_user_id` VARCHAR(128) NOT NULL,
    `expires_at` DATETIME(6) NOT NULL,
    `accepted_at` DATETIME(6),
    `revoked_at` DATETIME(6),
    `send_count` INTEGER NOT NULL DEFAULT 1,
    `last_sent_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`invitation_id`),
    UNIQUE KEY uq_workspace_invitations_1 (`token_hash`),
    UNIQUE KEY uq_workspace_invitations_workspace_email (`workspace_id`, `email_normalized`),
    KEY ix_workspace_invitations_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS workspace_invite_links (
    `invite_link_id` VARCHAR(128) NOT NULL,
    `workspace_id` VARCHAR(128) NOT NULL,
    `label` VARCHAR(200) NOT NULL,
    `code_hash` VARCHAR(64) NOT NULL,
    `code_prefix` VARCHAR(24) NOT NULL,
    `role` VARCHAR(30) NOT NULL,
    `max_uses` INTEGER,
    `used_count` INTEGER NOT NULL DEFAULT 0,
    `expires_at` DATETIME(6),
    `revoked_at` DATETIME(6),
    `last_used_at` DATETIME(6),
    `created_by_user_id` VARCHAR(128) NOT NULL,
    `created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`invite_link_id`),
    UNIQUE KEY uq_workspace_invite_links_1 (`code_hash`),
    KEY ix_workspace_invite_links_workspace_id (`workspace_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

DELIMITER //
CREATE PROCEDURE artifex_fix_job_discovery_occurrences_auto_increment()
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'job_discovery_occurrences'
          AND COLUMN_NAME = 'occurrence_id'
          AND EXTRA LIKE '%auto_increment%'
    ) THEN
        ALTER TABLE job_discovery_occurrences
            MODIFY COLUMN occurrence_id BIGINT NOT NULL AUTO_INCREMENT;
    END IF;
END//
DELIMITER ;
CALL artifex_fix_job_discovery_occurrences_auto_increment();
DROP PROCEDURE IF EXISTS artifex_fix_job_discovery_occurrences_auto_increment;

CREATE TABLE IF NOT EXISTS outbox_events (
    event_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    topic VARCHAR(128) NOT NULL,
    event_type VARCHAR(128) NOT NULL,
    aggregate_type VARCHAR(64) NOT NULL,
    aggregate_id VARCHAR(128) NOT NULL,
    payload JSON NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    retry_count INT NOT NULL DEFAULT 0,
    next_retry_at DATETIME(6) NULL,
    locked_by VARCHAR(128) NULL,
    locked_until DATETIME(6) NULL,
    last_error TEXT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    processed_at DATETIME(6) NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (event_id),
    KEY ix_outbox_pending_poll (status, next_retry_at, locked_until, created_at),
    KEY ix_outbox_ws_topic_created (workspace_id, topic, created_at DESC),
    KEY ix_outbox_aggregate (workspace_id, aggregate_type, aggregate_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS outbox_dlq_events (
    dlq_id VARCHAR(128) NOT NULL,
    event_id VARCHAR(128) NOT NULL,
    workspace_id VARCHAR(128) NOT NULL,
    source_topic VARCHAR(128) NOT NULL,
    dlq_topic VARCHAR(128) NOT NULL,
    event_type VARCHAR(128) NOT NULL,
    aggregate_id VARCHAR(128) NOT NULL,
    payload JSON NOT NULL,
    error_message TEXT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending_replay',
    replayed_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (dlq_id),
    KEY ix_outbox_dlq_status_created (status, created_at DESC),
    KEY ix_outbox_dlq_event_id (event_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS consumed_events (
    consumer_group VARCHAR(128) NOT NULL,
    event_id VARCHAR(128) NOT NULL,
    topic VARCHAR(128) NOT NULL,
    event_type VARCHAR(128) NOT NULL,
    consumed_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (consumer_group, event_id),
    KEY ix_consumed_events_topic_time (topic, consumed_at DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
