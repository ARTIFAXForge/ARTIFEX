package com.artifex.cdc;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

import java.sql.Timestamp;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

/**
 * MySQL 8.4 repository for Canal CDC idempotency (cdc_consumed_events),
 * durable Kafka+Binlog checkpoints (cdc_consumer_checkpoints),
 * dead-letter events (cdc_dlq_events), and Neo4j projection source reads.
 */
@Repository
public class CdcCheckpointRepository {

    private final JdbcTemplate jdbcTemplate;

    public CdcCheckpointRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    public boolean isAlreadyConsumed(String consumerGroup, String eventId) {
        Integer count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM cdc_consumed_events WHERE consumer_group = ? AND event_id = ?",
                Integer.class,
                consumerGroup,
                eventId
        );
        return count != null && count > 0;
    }

    /**
     * Atomically marks a CDC event as consumed using MySQL INSERT IGNORE.
     * Returns true iff this invocation inserted the idempotency row.
     */
    public boolean tryMarkConsumed(
            String consumerGroup,
            String eventId,
            String tableName,
            String eventType,
            String binlogFile,
            Long binlogOffset,
            String gtid
    ) {
        int inserted = jdbcTemplate.update(
                """
                INSERT IGNORE INTO cdc_consumed_events (
                    consumer_group, event_id, table_name, event_type,
                    binlog_file, binlog_offset, gtid, consumed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NOW(6))
                """,
                consumerGroup,
                eventId,
                tableName,
                eventType,
                binlogFile,
                binlogOffset,
                gtid
        );
        return inserted > 0;
    }

    public void upsertCheckpoint(
            String consumerGroup,
            String topic,
            int partitionId,
            long kafkaOffset,
            String binlogFile,
            Long binlogOffset,
            String gtid,
            String lastEventId,
            int processedDelta
    ) {
        jdbcTemplate.update(
                """
                INSERT INTO cdc_consumer_checkpoints (
                    consumer_group, topic, partition_id, kafka_offset,
                    binlog_file, binlog_offset, gtid, last_event_id,
                    processed_events, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NOW(6))
                ON DUPLICATE KEY UPDATE
                    kafka_offset = GREATEST(kafka_offset, VALUES(kafka_offset)),
                    binlog_file = COALESCE(VALUES(binlog_file), binlog_file),
                    binlog_offset = COALESCE(VALUES(binlog_offset), binlog_offset),
                    gtid = COALESCE(VALUES(gtid), gtid),
                    last_event_id = VALUES(last_event_id),
                    processed_events = processed_events + VALUES(processed_events),
                    updated_at = NOW(6)
                """,
                consumerGroup,
                topic,
                partitionId,
                kafkaOffset,
                binlogFile,
                binlogOffset,
                gtid,
                lastEventId,
                processedDelta
        );
    }

    public List<Map<String, Object>> listCheckpoints() {
        return jdbcTemplate.queryForList(
                """
                SELECT consumer_group, topic, partition_id, kafka_offset,
                       binlog_file, binlog_offset, gtid, last_event_id,
                       processed_events, updated_at
                FROM cdc_consumer_checkpoints
                ORDER BY consumer_group ASC, topic ASC, partition_id ASC
                """
        );
    }

    public long countConsumedEvents(String consumerGroup) {
        Long count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM cdc_consumed_events WHERE consumer_group = ?",
                Long.class,
                consumerGroup
        );
        return count == null ? 0L : count;
    }

    public String insertDlqEvent(
            String eventId,
            String sourceTopic,
            String dlqTopic,
            String tableName,
            String eventType,
            String workspaceId,
            String aggregateId,
            String binlogFile,
            Long binlogOffset,
            String payloadJson,
            String errorMessage
    ) {
        String dlqId = "cdcdlq_" + UUID.randomUUID().toString().replace("-", "");
        jdbcTemplate.update(
                """
                INSERT INTO cdc_dlq_events (
                    dlq_id, event_id, source_topic, dlq_topic, table_name, event_type,
                    workspace_id, aggregate_id, binlog_file, binlog_offset,
                    payload, error_message, status, replay_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CAST(? AS JSON), ?, 'pending_replay', 0, NOW(6))
                """,
                dlqId,
                eventId,
                sourceTopic,
                dlqTopic,
                tableName,
                eventType,
                workspaceId,
                aggregateId,
                binlogFile,
                binlogOffset,
                payloadJson,
                truncate(errorMessage, 2000)
        );
        return dlqId;
    }

    public List<Map<String, Object>> listDlqEvents(String status, int limit) {
        if (status != null && !status.isBlank()) {
            return jdbcTemplate.queryForList(
                    """
                    SELECT dlq_id, event_id, source_topic, dlq_topic, table_name, event_type,
                           workspace_id, aggregate_id, binlog_file, binlog_offset,
                           payload, error_message, status, replay_count, created_at, replayed_at
                    FROM cdc_dlq_events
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
                SELECT dlq_id, event_id, source_topic, dlq_topic, table_name, event_type,
                       workspace_id, aggregate_id, binlog_file, binlog_offset,
                       payload, error_message, status, replay_count, created_at, replayed_at
                FROM cdc_dlq_events
                ORDER BY created_at DESC
                LIMIT ?
                """,
                limit
        );
    }

    public Optional<Map<String, Object>> findDlqById(String dlqId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT dlq_id, event_id, source_topic, dlq_topic, table_name, event_type,
                       workspace_id, aggregate_id, binlog_file, binlog_offset,
                       payload, error_message, status, replay_count
                FROM cdc_dlq_events
                WHERE dlq_id = ?
                """,
                dlqId
        );
        return rows.stream().findFirst();
    }

    public void markDlqReplayed(String dlqId) {
        jdbcTemplate.update(
                """
                UPDATE cdc_dlq_events
                SET status = 'replayed',
                    replay_count = replay_count + 1,
                    replayed_at = NOW(6)
                WHERE dlq_id = ?
                """,
                dlqId
        );
    }

    public long countPendingDlq() {
        Long count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM cdc_dlq_events WHERE status = 'pending_replay'",
                Long.class
        );
        return count == null ? 0L : count;
    }

    public Optional<Map<String, Object>> loadPublishedJobProjectionByJobId(String workspaceId, String jobId) {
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
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                WHERE j.workspace_id = ?
                  AND j.job_id = ?
                  AND j.status = 'published'
                LIMIT 1
                """,
                workspaceId,
                jobId
        );
        if (jobRows.isEmpty()) {
            return Optional.empty();
        }
        return Optional.of(hydrateProjectionSkills(workspaceId, new LinkedHashMap<>(jobRows.getFirst())));
    }

    public Optional<Map<String, Object>> loadPublishedJobProjectionByVersionId(String workspaceId, String jobVersionId) {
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
        return Optional.of(hydrateProjectionSkills(workspaceId, new LinkedHashMap<>(jobRows.getFirst())));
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
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                WHERE jvs.workspace_id = ?
                  AND jvs.skill_id = ?
                  AND j.status = 'published'
                """,
                String.class,
                workspaceId,
                skillId
        );
    }

    public List<String> listPublishedJobIdsForWorkspace(String workspaceId) {
        return jdbcTemplate.queryForList(
                "SELECT job_id FROM jobs WHERE workspace_id = ? AND status = 'published'",
                String.class,
                workspaceId
        );
    }

    private Map<String, Object> hydrateProjectionSkills(String workspaceId, Map<String, Object> job) {
        String jobVersionId = (String) job.get("job_version_id");
        Object pubAt = job.get("published_at");
        if (pubAt instanceof Timestamp ts) {
            job.put("published_at", ts.toInstant().toString());
        } else if (pubAt instanceof java.time.LocalDateTime ldt) {
            job.put("published_at", ldt.toInstant(java.time.ZoneOffset.UTC).toString());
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
        return job;
    }

    private static String truncate(String s, int maxLen) {
        if (s == null) return null;
        return s.length() <= maxLen ? s : s.substring(0, maxLen);
    }
}
