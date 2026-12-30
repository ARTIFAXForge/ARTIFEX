package com.artifex.outbox;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

/**
 * MySQL 8.4 Transactional Outbox, DLQ, and Idempotency repository.
 * Uses FOR UPDATE SKIP LOCKED for lock-free concurrent relay workers.
 */
@Repository
public class OutboxRepository {

    private final JdbcTemplate jdbcTemplate;
    private final ObjectMapper objectMapper;

    public OutboxRepository(JdbcTemplate jdbcTemplate, ObjectMapper objectMapper) {
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
    }

    /**
     * Inserts one outbox event inside the caller's active MySQL transaction.
     */
    public String enqueue(
            String workspaceId,
            String topic,
            String eventType,
            String aggregateType,
            String aggregateId,
            Map<String, Object> payload
    ) {
        String eventId = "evt_" + UUID.randomUUID().toString().replace("-", "");
        jdbcTemplate.update(
                """
                INSERT INTO outbox_events (
                    event_id, workspace_id, topic, event_type, aggregate_type, aggregate_id,
                    payload, status, retry_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, CAST(? AS JSON), 'pending', 0, NOW(6), NOW(6))
                """,
                eventId,
                workspaceId == null || workspaceId.isBlank() ? "ws_default" : workspaceId,
                topic,
                eventType,
                aggregateType,
                aggregateId,
                toJson(payload == null ? Map.of() : payload)
        );
        return eventId;
    }

    @Transactional
    public List<OutboxEventRecord> claimPendingBatch(String workerId, int batchSize, int leaseSeconds) {
        List<OutboxEventRecord> rows = jdbcTemplate.query(
                """
                SELECT event_id, workspace_id, topic, event_type, aggregate_type, aggregate_id,
                       payload, retry_count, created_at
                FROM outbox_events
                WHERE status = 'pending'
                  AND (next_retry_at IS NULL OR next_retry_at <= NOW(6))
                  AND (locked_until IS NULL OR locked_until <= NOW(6))
                ORDER BY created_at ASC
                LIMIT ?
                FOR UPDATE SKIP LOCKED
                """,
                (rs, idx) -> new OutboxEventRecord(
                        rs.getString("event_id"),
                        rs.getString("workspace_id"),
                        rs.getString("topic"),
                        rs.getString("event_type"),
                        rs.getString("aggregate_type"),
                        rs.getString("aggregate_id"),
                        parseJsonMap(rs.getString("payload")),
                        rs.getInt("retry_count"),
                        rs.getTimestamp("created_at").toInstant()
                ),
                Math.max(1, batchSize)
        );
        if (rows.isEmpty()) {
            return List.of();
        }
        Instant leaseUntil = Instant.now().plusSeconds(Math.max(5, leaseSeconds));
        Timestamp leaseTs = Timestamp.from(leaseUntil);
        for (OutboxEventRecord row : rows) {
            jdbcTemplate.update(
                    """
                    UPDATE outbox_events
                    SET locked_by = ?, locked_until = ?, updated_at = NOW(6)
                    WHERE event_id = ?
                    """,
                    workerId,
                    leaseTs,
                    row.eventId()
            );
        }
        return rows;
    }

    public void markProcessed(String eventId) {
        jdbcTemplate.update(
                """
                UPDATE outbox_events
                SET status = 'processed',
                    locked_by = NULL,
                    locked_until = NULL,
                    last_error = NULL,
                    processed_at = NOW(6),
                    updated_at = NOW(6)
                WHERE event_id = ?
                """,
                eventId
        );
    }

    public boolean markRetryOrFailed(String eventId, int currentRetryCount, int maxRetries, String errorMessage) {
        int nextRetry = currentRetryCount + 1;
        String truncated = errorMessage == null ? "unknown error"
                : (errorMessage.length() > 2000 ? errorMessage.substring(0, 2000) : errorMessage);
        if (nextRetry >= Math.max(1, maxRetries)) {
            jdbcTemplate.update(
                    """
                    UPDATE outbox_events
                    SET status = 'failed',
                        retry_count = ?,
                        locked_by = NULL,
                        locked_until = NULL,
                        last_error = ?,
                        updated_at = NOW(6)
                    WHERE event_id = ?
                    """,
                    nextRetry,
                    truncated,
                    eventId
            );
            return true;
        }
        long backoffSeconds = Math.min(300L, (1L << Math.min(nextRetry, 8)));
        Instant nextRetryAt = Instant.now().plusSeconds(backoffSeconds);
        jdbcTemplate.update(
                """
                UPDATE outbox_events
                SET retry_count = ?,
                    next_retry_at = ?,
                    locked_by = NULL,
                    locked_until = NULL,
                    last_error = ?,
                    updated_at = NOW(6)
                WHERE event_id = ?
                """,
                nextRetry,
                Timestamp.from(nextRetryAt),
                truncated,
                eventId
        );
        return false;
    }

    public boolean tryMarkConsumed(String consumerGroup, String eventId, String topic, String eventType) {
        int inserted = jdbcTemplate.update(
                """
                INSERT IGNORE INTO consumed_events (consumer_group, event_id, topic, event_type, consumed_at)
                VALUES (?, ?, ?, ?, NOW(6))
                """,
                consumerGroup,
                eventId,
                topic,
                eventType
        );
        return inserted > 0;
    }

    public String recordDlq(
            OutboxEventRecord event,
            String dlqTopic,
            String errorMessage
    ) {
        String dlqId = "odlq_" + UUID.randomUUID().toString().replace("-", "");
        jdbcTemplate.update(
                """
                INSERT INTO outbox_dlq_events (
                    dlq_id, event_id, workspace_id, source_topic, dlq_topic,
                    event_type, aggregate_id, payload, error_message, status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, CAST(? AS JSON), ?, 'pending_replay', NOW(6), NOW(6))
                """,
                dlqId,
                event.eventId(),
                event.workspaceId(),
                event.topic(),
                dlqTopic,
                event.eventType(),
                event.aggregateId(),
                toJson(event),
                errorMessage
        );
        return dlqId;
    }

    public List<Map<String, Object>> listDlqEvents(String status, int limit) {
        StringBuilder sql = new StringBuilder("""
                SELECT dlq_id, event_id, workspace_id, source_topic, dlq_topic,
                       event_type, aggregate_id, payload, error_message, status,
                       replayed_at, created_at
                FROM outbox_dlq_events
                """);
        List<Object> params = new ArrayList<>();
        if (status != null && !status.isBlank()) {
            sql.append(" WHERE status = ? ");
            params.add(status.trim());
        }
        sql.append(" ORDER BY created_at DESC LIMIT ? ");
        params.add(limit);
        return jdbcTemplate.queryForList(sql.toString(), params.toArray());
    }

    public Optional<Map<String, Object>> findDlqById(String dlqId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT dlq_id, event_id, workspace_id, source_topic, dlq_topic,
                       event_type, aggregate_id, payload, error_message, status,
                       replayed_at, created_at
                FROM outbox_dlq_events
                WHERE dlq_id = ?
                LIMIT 1
                """,
                dlqId
        );
        return rows.stream().findFirst();
    }

    public void markDlqReplayed(String dlqId) {
        jdbcTemplate.update(
                """
                UPDATE outbox_dlq_events
                SET status = 'replayed', replayed_at = NOW(6), updated_at = NOW(6)
                WHERE dlq_id = ?
                """,
                dlqId
        );
    }

    public Map<String, Object> statusSummary() {
        Map<String, Object> counts = jdbcTemplate.queryForMap(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0) AS pending_count,
                    COALESCE(SUM(CASE WHEN status = 'processed' THEN 1 ELSE 0 END), 0) AS processed_count,
                    COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_count
                FROM outbox_events
                """
        );
        List<Map<String, Object>> byTopic = jdbcTemplate.queryForList(
                """
                SELECT topic,
                       COALESCE(SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0) AS pending,
                       COALESCE(SUM(CASE WHEN status = 'processed' THEN 1 ELSE 0 END), 0) AS processed,
                       COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
                FROM outbox_events
                GROUP BY topic
                ORDER BY topic ASC
                """
        );
        Long pendingDlq = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM outbox_dlq_events WHERE status = 'pending_replay'",
                Long.class
        );
        Long consumedTotal = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM consumed_events",
                Long.class
        );

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("pending_count", counts.get("pending_count"));
        out.put("processed_count", counts.get("processed_count"));
        out.put("failed_count", counts.get("failed_count"));
        out.put("pending_dlq_count", pendingDlq == null ? 0L : pendingDlq);
        out.put("consumed_events_total", consumedTotal == null ? 0L : consumedTotal);
        out.put("by_topic", byTopic);
        return out;
    }

    private Map<String, Object> parseJsonMap(String raw) {
        if (raw == null || raw.isBlank()) {
            return Map.of();
        }
        try {
            return objectMapper.readValue(raw, new TypeReference<>() {});
        } catch (Exception ex) {
            return Map.of();
        }
    }

    private String toJson(Object value) {
        try {
            return objectMapper.writeValueAsString(value);
        } catch (Exception ex) {
            return "{}";
        }
    }
}
