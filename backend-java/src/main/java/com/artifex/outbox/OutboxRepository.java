package com.artifex.outbox;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

@Repository
public class OutboxRepository {

    public static final List<String> RELAYED_EVENT_TYPES = List.of(
            "job.published",
            "job.archived",
            "skill.published",
            "skill.archived",
            "skill.merged",
            "job.retrieval.updated",
            "job.retrieval.deleted",
            "skill.retrieval.updated",
            "skill.retrieval.deleted"
    );

    private final JdbcTemplate jdbcTemplate;
    private final ObjectMapper objectMapper;

    public OutboxRepository(JdbcTemplate jdbcTemplate, ObjectMapper objectMapper) {
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
    }

    @Transactional
    public List<OutboxEventRecord> claimPendingBatch(String workerId, int batchSize, long leaseSeconds) {
        String placeholders = String.join(",", Collections.nCopies(RELAYED_EVENT_TYPES.size(), "?"));
        String selectSql = """
                SELECT event_id, workspace_id, event_type, aggregate_type, aggregate_id,
                       payload::text AS payload_text, retry_count, attempt_count, created_at
                FROM outbox_events
                WHERE status = 'pending'
                  AND available_at <= NOW()
                  AND (locked_until IS NULL OR locked_until < NOW())
                  AND event_type IN (%s)
                ORDER BY created_at ASC, event_id ASC
                LIMIT ?
                FOR UPDATE SKIP LOCKED
                """.formatted(placeholders);

        List<Object> params = new ArrayList<>(RELAYED_EVENT_TYPES);
        params.add(batchSize);

        List<OutboxEventRecord> claimed = jdbcTemplate.query(selectSql, (rs, idx) -> {
            Map<String, Object> payload = parsePayload(rs.getString("payload_text"));
            Timestamp created = rs.getTimestamp("created_at");
            return new OutboxEventRecord(
                    rs.getString("event_id"),
                    rs.getString("workspace_id"),
                    rs.getString("event_type"),
                    rs.getString("aggregate_type"),
                    rs.getString("aggregate_id"),
                    payload,
                    rs.getInt("retry_count"),
                    rs.getInt("attempt_count") + 1,
                    created == null ? Instant.now() : created.toInstant()
            );
        }, params.toArray());

        if (claimed.isEmpty()) {
            return List.of();
        }

        Timestamp lockedUntil = Timestamp.from(Instant.now().plusSeconds(leaseSeconds));
        String updateSql = """
                UPDATE outbox_events
                SET locked_by = ?,
                    locked_until = ?,
                    attempt_count = attempt_count + 1
                WHERE event_id = ?
                """;
        for (OutboxEventRecord event : claimed) {
            jdbcTemplate.update(updateSql, workerId, lockedUntil, event.eventId());
        }
        return claimed;
    }

    public void markProcessed(String eventId) {
        jdbcTemplate.update(
                """
                UPDATE outbox_events
                SET status = 'processed',
                    processed_at = NOW(),
                    locked_by = NULL,
                    locked_until = NULL,
                    last_error = NULL
                WHERE event_id = ?
                """,
                eventId
        );
    }

    public void markRetryOrFailed(String eventId, int currentRetryCount, int maxRetries, String errorMessage) {
        int nextRetry = currentRetryCount + 1;
        boolean exhausted = nextRetry >= maxRetries;
        long delaySec = Math.min(300L, (long) Math.pow(2, Math.min(nextRetry, 8)));
        jdbcTemplate.update(
                """
                UPDATE outbox_events
                SET status = ?,
                    retry_count = ?,
                    available_at = ?,
                    locked_by = NULL,
                    locked_until = NULL,
                    last_error = ?
                WHERE event_id = ?
                """,
                exhausted ? "failed" : "pending",
                nextRetry,
                Timestamp.from(Instant.now().plusSeconds(delaySec)),
                truncate(errorMessage, 2000),
                eventId
        );
    }

    public boolean isAlreadyConsumed(String consumerGroup, String eventId) {
        Integer count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM consumed_events WHERE consumer_group = ? AND event_id = ?",
                Integer.class,
                consumerGroup,
                eventId
        );
        return count != null && count > 0;
    }

    public boolean tryMarkConsumed(String consumerGroup, String eventId, String eventType) {
        int inserted = jdbcTemplate.update(
                """
                INSERT INTO consumed_events (consumer_group, event_id, event_type, consumed_at)
                VALUES (?, ?, ?, NOW())
                ON CONFLICT (consumer_group, event_id) DO NOTHING
                """,
                consumerGroup,
                eventId,
                eventType
        );
        return inserted > 0;
    }

    public Optional<Map<String, Object>> loadPublishedJobProjection(String workspaceId, String jobVersionId) {
        List<Map<String, Object>> jobRows = jdbcTemplate.queryForList(
                """
                SELECT j.workspace_id,
                       j.job_id,
                       jv.job_version_id,
                       jv.version,
                       j.normalized_name,
                       jv.job_name AS name,
                       jv.definition,
                       j.field,
                       j.level,
                       j.status,
                       jv.confidence,
                       jv.published_at
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                WHERE j.workspace_id = ?
                  AND jv.job_version_id = ?
                  AND j.status = 'published'
                LIMIT 1
                """,
                workspaceId,
                jobVersionId
        );
        if (jobRows.isEmpty()) {
            return Optional.empty();
        }
        Map<String, Object> job = new LinkedHashMap<>(jobRows.getFirst());
        Object pubAt = job.get("published_at");
        if (pubAt instanceof Timestamp ts) {
            job.put("published_at", ts.toInstant().toString());
        }
        job.put("projection_revision", job.get("version"));

        List<Map<String, Object>> skills = jdbcTemplate.query(
                """
                SELECT jvs.job_version_skill_id AS edge_id,
                       jvs.skill_id,
                       s.name,
                       s.normalized_name,
                       s.category,
                       COALESCE(s.description, '') AS description,
                       s.status,
                       jvs.requirement_type,
                       jvs.weight,
                       jvs.confidence
                FROM job_version_skills jvs
                JOIN skills s
                  ON s.workspace_id = jvs.workspace_id
                 AND s.skill_id = jvs.skill_id
                WHERE jvs.workspace_id = ? AND jvs.job_version_id = ?
                """,
                (rs, idx) -> {
                    Map<String, Object> s = new LinkedHashMap<>();
                    s.put("edge_id", rs.getString("edge_id"));
                    s.put("skill_id", rs.getString("skill_id"));
                    s.put("name", rs.getString("name"));
                    s.put("normalized_name", rs.getString("normalized_name"));
                    s.put("category", rs.getString("category"));
                    s.put("description", rs.getString("description"));
                    s.put("status", rs.getString("status"));
                    s.put("requirement_type", rs.getString("requirement_type"));
                    s.put("weight", rs.getBigDecimal("weight").doubleValue());
                    s.put("confidence", rs.getBigDecimal("confidence").doubleValue());
                    s.put("evidence_ids", List.of());
                    s.put("evidences", List.of());
                    return s;
                },
                workspaceId,
                jobVersionId
        );
        job.put("skills", skills);
        return Optional.of(job);
    }

    public List<String> listPublishedJobVersionIdsForSkill(String workspaceId, String skillId) {
        return jdbcTemplate.queryForList(
                """
                SELECT DISTINCT jv.job_version_id
                FROM job_version_skills jvs
                JOIN job_versions jv
                  ON jv.workspace_id = jvs.workspace_id
                 AND jv.job_version_id = jvs.job_version_id
                JOIN jobs j
                  ON j.workspace_id = jv.workspace_id
                 AND j.job_id = jv.job_id
                 AND jv.version = j.published_version
                WHERE jvs.workspace_id = ?
                  AND jvs.skill_id = ?
                  AND j.status = 'published'
                """,
                String.class,
                workspaceId,
                skillId
        );
    }

    public String insertDlqEvent(
            String eventId,
            String eventType,
            String workspaceId,
            String aggregateType,
            String aggregateId,
            String sourceTopic,
            String dlqTopic,
            String payloadJson,
            String errorMessage
    ) {
        String dlqId = "dlq_" + UUID.randomUUID().toString().replace("-", "");
        jdbcTemplate.update(
                """
                INSERT INTO outbox_dlq_events (
                    dlq_id, event_id, event_type, workspace_id, aggregate_type, aggregate_id,
                    source_topic, dlq_topic, payload, error_message, status, replay_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, CAST(? AS jsonb), ?, 'pending_replay', 0, NOW())
                """,
                dlqId,
                eventId,
                eventType,
                workspaceId,
                aggregateType,
                aggregateId,
                sourceTopic,
                dlqTopic,
                payloadJson,
                truncate(errorMessage, 2000)
        );
        return dlqId;
    }

    public List<Map<String, Object>> listDlqEvents(String status, int limit) {
        if (status != null && !status.isBlank()) {
            return jdbcTemplate.queryForList(
                    """
                    SELECT dlq_id, event_id, event_type, workspace_id, aggregate_type, aggregate_id,
                           source_topic, dlq_topic, payload::text AS payload, error_message,
                           status, replay_count, created_at, replayed_at
                    FROM outbox_dlq_events
                    WHERE status = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    status,
                    limit
            );
        }
        return jdbcTemplate.queryForList(
                """
                SELECT dlq_id, event_id, event_type, workspace_id, aggregate_type, aggregate_id,
                       source_topic, dlq_topic, payload::text AS payload, error_message,
                       status, replay_count, created_at, replayed_at
                FROM outbox_dlq_events
                ORDER BY created_at DESC
                LIMIT ?
                """,
                limit
        );
    }

    public Optional<Map<String, Object>> findDlqById(String dlqId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT dlq_id, event_id, event_type, workspace_id, aggregate_type, aggregate_id,
                       source_topic, dlq_topic, payload::text AS payload, error_message, status, replay_count
                FROM outbox_dlq_events
                WHERE dlq_id = ?
                """,
                dlqId
        );
        return rows.stream().findFirst();
    }

    public void markDlqReplayed(String dlqId) {
        jdbcTemplate.update(
                """
                UPDATE outbox_dlq_events
                SET status = 'replayed',
                    replay_count = replay_count + 1,
                    replayed_at = NOW()
                WHERE dlq_id = ?
                """,
                dlqId
        );
    }

    private Map<String, Object> parsePayload(String json) {
        if (json == null || json.isBlank()) {
            return Map.of();
        }
        try {
            return objectMapper.readValue(json, new TypeReference<>() {});
        } catch (Exception ex) {
            return Map.of("raw", json);
        }
    }

    private static String truncate(String s, int maxLen) {
        if (s == null) return null;
        return s.length() <= maxLen ? s : s.substring(0, maxLen);
    }
}
