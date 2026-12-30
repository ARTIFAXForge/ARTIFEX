package com.artifex.cdc;

import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.config.ArtifexProperties;
import com.artifex.domain.graphs.Neo4jGraphRepository;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.concurrent.TimeUnit;

/**
 * Canal Binlog -> Kafka Incremental Aggregation & Graph Projection Engine.
 *
 * Replaces Transactional Outbox polling with zero-intrusion MySQL ROW Binlog CDC:
 * - Strict per-row idempotency via cdc_consumed_events (INSERT IGNORE).
 * - Atomic O(1) incremental delta maintenance on agg_workspace_summary,
 *   agg_field_job_stats, and agg_skill_demand_stats inside one MySQL transaction.
 * - Durable Kafka offset + MySQL binlog coordinate checkpointing in cdc_consumer_checkpoints.
 * - Coalesced Neo4j graph projection updates and targeted Redis cache invalidation.
 */
@Service
public class IncrementalAggregationService {

    private static final Logger log = LoggerFactory.getLogger(IncrementalAggregationService.class);

    private final CdcCheckpointRepository checkpointRepository;
    private final IncrementalAggregationRepository aggregationRepository;
    private final Neo4jGraphRepository neo4jGraphRepository;
    private final ArtifexCacheService cacheService;
    private final ArtifexProperties properties;
    private final Counter appliedCounter;
    private final Counter duplicateCounter;
    private final Timer aggregationTimer;

    public IncrementalAggregationService(
            CdcCheckpointRepository checkpointRepository,
            IncrementalAggregationRepository aggregationRepository,
            Neo4jGraphRepository neo4jGraphRepository,
            ArtifexCacheService cacheService,
            ArtifexProperties properties,
            MeterRegistry meterRegistry
    ) {
        this.checkpointRepository = checkpointRepository;
        this.aggregationRepository = aggregationRepository;
        this.neo4jGraphRepository = neo4jGraphRepository;
        this.cacheService = cacheService;
        this.properties = properties;
        this.appliedCounter = Counter.builder("artifex.cdc.events.applied").register(meterRegistry);
        this.duplicateCounter = Counter.builder("artifex.cdc.events.duplicates_skipped").register(meterRegistry);
        this.aggregationTimer = Timer.builder("artifex.cdc.aggregation.latency").register(meterRegistry);
    }

    public record ProcessResult(
            int appliedRows,
            int skippedDuplicates,
            String lastEventId
    ) {}

    /**
     * Applies one Canal FlatMessage atomically with idempotency and checkpoint persistence.
     */
    @Transactional
    public ProcessResult processMessage(
            CanalBinlogMessage message,
            String topic,
            int partitionId,
            long kafkaOffset
    ) {
        if (message == null || !message.isDml()) {
            return new ProcessResult(0, 0, null);
        }
        String targetDb = properties.cdc().targetDatabase();
        if (message.database() != null && !message.database().isBlank()
                && targetDb != null && !targetDb.isBlank()
                && !targetDb.equalsIgnoreCase(message.database())) {
            return new ProcessResult(0, 0, null);
        }

        List<Map<String, Object>> rows = message.data();
        if (rows == null || rows.isEmpty()) {
            return new ProcessResult(0, 0, null);
        }

        long startNs = System.nanoTime();
        String consumerGroup = properties.kafka().consumerGroup();
        String table = message.table() == null ? "" : message.table().toLowerCase();
        String op = message.normalizedType();
        List<Map<String, Object>> oldRows = message.old();

        int applied = 0;
        int duplicates = 0;
        String lastEventId = null;

        // Coalesce side effects (Neo4j projections & Redis invalidations) across rows in the same binlog batch
        Set<String> jobProjectionKeys = new HashSet<>();
        Set<String> jobDeleteKeys = new HashSet<>();
        Set<String> skillProjectionKeys = new HashSet<>();
        Set<String> workspacesToEvict = new HashSet<>();

        for (int i = 0; i < rows.size(); i++) {
            Map<String, Object> row = rows.get(i);
            Map<String, Object> oldRow = (oldRows != null && i < oldRows.size()) ? oldRows.get(i) : null;
            String eventId = message.deriveEventId(i, row);
            lastEventId = eventId;

            boolean newlyClaimed = checkpointRepository.tryMarkConsumed(
                    consumerGroup,
                    eventId,
                    table,
                    op,
                    message.logfileName(),
                    message.logfileOffset(),
                    message.gtid()
            );
            if (!newlyClaimed) {
                duplicates++;
                duplicateCounter.increment();
                continue;
            }

            String workspaceId = message.extractWorkspaceId(row);
            workspacesToEvict.add(workspaceId);

            switch (table) {
                case "jobs" -> applyJobDelta(
                        workspaceId, op, row, oldRow, message,
                        jobProjectionKeys, jobDeleteKeys
                );
                case "job_versions" -> {
                    String jobId = str(row.get("job_id"));
                    if (jobId != null) {
                        jobProjectionKeys.add(workspaceId + "|" + jobId);
                    }
                }
                case "job_version_skills" -> applyJobVersionSkillDelta(
                        workspaceId, op, row, oldRow, jobProjectionKeys
                );
                case "skills" -> applySkillDelta(
                        workspaceId, op, row, oldRow, message, skillProjectionKeys
                );
                case "occupation_fields" -> applyFieldDelta(
                        workspaceId, op, row, oldRow, message
                );
                case "import_tasks" -> applyImportTaskDelta(
                        workspaceId, op, row, oldRow, message
                );
                default -> log.debug("CDC ignoring untracked table={} op={}", table, op);
            }

            applied++;
            appliedCounter.increment();
        }

        if (applied > 0 || kafkaOffset >= 0) {
            checkpointRepository.upsertCheckpoint(
                    consumerGroup,
                    topic == null ? properties.kafka().catalogEventsTopic() : topic,
                    partitionId,
                    Math.max(0L, kafkaOffset),
                    message.logfileName(),
                    message.logfileOffset(),
                    message.gtid(),
                    lastEventId,
                    applied
            );
        }

        // Apply coalesced external projections (Neo4j) and cache invalidations (Redis)
        syncCoalescedNeo4jProjections(jobProjectionKeys, jobDeleteKeys, skillProjectionKeys);
        evictCoalescedCaches(jobProjectionKeys, workspacesToEvict);

        aggregationTimer.record(System.nanoTime() - startNs, TimeUnit.NANOSECONDS);
        return new ProcessResult(applied, duplicates, lastEventId);
    }

    private void applyJobDelta(
            String workspaceId,
            String op,
            Map<String, Object> row,
            Map<String, Object> oldRow,
            CanalBinlogMessage msg,
            Set<String> jobProjectionKeys,
            Set<String> jobDeleteKeys
    ) {
        String jobId = str(row.get("job_id"));
        String newStatus = str(row.get("status"));
        String newField = str(row.get("field"));
        String newLevel = str(row.get("level"));

        boolean newPub = "published".equalsIgnoreCase(newStatus);

        if ("INSERT".equals(op)) {
            aggregationRepository.applyWorkspaceSummaryDelta(
                    workspaceId, newPub ? 1 : 0, 1, 0, 0, 0,
                    msg.logfileName(), msg.logfileOffset()
            );
            aggregationRepository.applyFieldJobStatsDelta(
                    workspaceId, newField, newLevel, newPub ? 1 : 0, 1
            );
            if (newPub && jobId != null) {
                jobProjectionKeys.add(workspaceId + "|" + jobId);
            }
        } else if ("DELETE".equals(op)) {
            aggregationRepository.applyWorkspaceSummaryDelta(
                    workspaceId, newPub ? -1 : 0, -1, 0, 0, 0,
                    msg.logfileName(), msg.logfileOffset()
            );
            aggregationRepository.applyFieldJobStatsDelta(
                    workspaceId, newField, newLevel, newPub ? -1 : 0, -1
            );
            if (jobId != null) {
                jobDeleteKeys.add(workspaceId + "|" + jobId);
            }
        } else if ("UPDATE".equals(op)) {
            String oldStatus = oldRow != null && oldRow.containsKey("status") ? str(oldRow.get("status")) : newStatus;
            String oldField = oldRow != null && oldRow.containsKey("field") ? str(oldRow.get("field")) : newField;
            String oldLevel = oldRow != null && oldRow.containsKey("level") ? str(oldRow.get("level")) : newLevel;
            boolean oldPub = "published".equalsIgnoreCase(oldStatus);

            long deltaPub = (newPub ? 1 : 0) - (oldPub ? 1 : 0);
            if (deltaPub != 0) {
                aggregationRepository.applyWorkspaceSummaryDelta(
                        workspaceId, deltaPub, 0, 0, 0, 0,
                        msg.logfileName(), msg.logfileOffset()
                );
            }
            if (!Objects.equals(oldField, newField) || !Objects.equals(oldLevel, newLevel)) {
                aggregationRepository.applyFieldJobStatsDelta(workspaceId, oldField, oldLevel, oldPub ? -1 : 0, -1);
                aggregationRepository.applyFieldJobStatsDelta(workspaceId, newField, newLevel, newPub ? 1 : 0, 1);
            } else if (deltaPub != 0) {
                aggregationRepository.applyFieldJobStatsDelta(workspaceId, newField, newLevel, deltaPub, 0);
            }

            if (jobId != null) {
                if (newPub) {
                    jobProjectionKeys.add(workspaceId + "|" + jobId);
                } else if (oldPub) {
                    jobDeleteKeys.add(workspaceId + "|" + jobId);
                }
            }
        }
    }

    private void applyJobVersionSkillDelta(
            String workspaceId,
            String op,
            Map<String, Object> row,
            Map<String, Object> oldRow,
            Set<String> jobProjectionKeys
    ) {
        String skillId = str(row.get("skill_id"));
        String jobVersionId = str(row.get("job_version_id"));
        BigDecimal newWeight = toBigDecimal(row.get("weight"));
        if (skillId == null) {
            return;
        }
        Map<String, Object> meta = aggregationRepository.loadSkillMeta(workspaceId, skillId).orElse(Map.of());
        String skillName = str(meta.get("name"));
        String category = str(meta.get("category"));

        if ("INSERT".equals(op)) {
            aggregationRepository.applySkillDemandDelta(workspaceId, skillId, skillName, category, 1, newWeight, 1);
        } else if ("DELETE".equals(op)) {
            aggregationRepository.applySkillDemandDelta(workspaceId, skillId, skillName, category, -1, newWeight.negate(), -1);
        } else if ("UPDATE".equals(op) && oldRow != null && oldRow.containsKey("weight")) {
            BigDecimal oldWeight = toBigDecimal(oldRow.get("weight"));
            BigDecimal deltaW = newWeight.subtract(oldWeight);
            if (deltaW.compareTo(BigDecimal.ZERO) != 0) {
                aggregationRepository.applySkillDemandDelta(workspaceId, skillId, skillName, category, 0, deltaW, 0);
            }
        }

        if (jobVersionId != null) {
            jobProjectionKeys.add("jv|" + workspaceId + "|" + jobVersionId);
        }
    }

    private void applySkillDelta(
            String workspaceId,
            String op,
            Map<String, Object> row,
            Map<String, Object> oldRow,
            CanalBinlogMessage msg,
            Set<String> skillProjectionKeys
    ) {
        String skillId = str(row.get("skill_id"));
        String newStatus = str(row.get("status"));
        boolean newPub = "published".equalsIgnoreCase(newStatus);

        if ("INSERT".equals(op)) {
            if (newPub) {
                aggregationRepository.applyWorkspaceSummaryDelta(
                        workspaceId, 0, 0, 1, 0, 0, msg.logfileName(), msg.logfileOffset()
                );
            }
        } else if ("DELETE".equals(op)) {
            if (newPub) {
                aggregationRepository.applyWorkspaceSummaryDelta(
                        workspaceId, 0, 0, -1, 0, 0, msg.logfileName(), msg.logfileOffset()
                );
            }
        } else if ("UPDATE".equals(op)) {
            String oldStatus = oldRow != null && oldRow.containsKey("status") ? str(oldRow.get("status")) : newStatus;
            boolean oldPub = "published".equalsIgnoreCase(oldStatus);
            long deltaPub = (newPub ? 1 : 0) - (oldPub ? 1 : 0);
            if (deltaPub != 0) {
                aggregationRepository.applyWorkspaceSummaryDelta(
                        workspaceId, 0, 0, deltaPub, 0, 0, msg.logfileName(), msg.logfileOffset()
                );
            }
            if (skillId != null && (oldRow != null && (oldRow.containsKey("name") || oldRow.containsKey("category")))) {
                aggregationRepository.updateSkillMetadataInAgg(
                        workspaceId, skillId, str(row.get("name")), str(row.get("category"))
                );
            }
            if (skillId != null) {
                skillProjectionKeys.add(workspaceId + "|" + skillId);
            }
        }
    }

    private void applyFieldDelta(
            String workspaceId,
            String op,
            Map<String, Object> row,
            Map<String, Object> oldRow,
            CanalBinlogMessage msg
    ) {
        String newStatus = str(row.get("status"));
        boolean newPub = "published".equalsIgnoreCase(newStatus);
        if ("INSERT".equals(op) && newPub) {
            aggregationRepository.applyWorkspaceSummaryDelta(
                    workspaceId, 0, 0, 0, 1, 0, msg.logfileName(), msg.logfileOffset()
            );
        } else if ("DELETE".equals(op) && newPub) {
            aggregationRepository.applyWorkspaceSummaryDelta(
                    workspaceId, 0, 0, 0, -1, 0, msg.logfileName(), msg.logfileOffset()
            );
        } else if ("UPDATE".equals(op)) {
            String oldStatus = oldRow != null && oldRow.containsKey("status") ? str(oldRow.get("status")) : newStatus;
            boolean oldPub = "published".equalsIgnoreCase(oldStatus);
            long delta = (newPub ? 1 : 0) - (oldPub ? 1 : 0);
            if (delta != 0) {
                aggregationRepository.applyWorkspaceSummaryDelta(
                        workspaceId, 0, 0, 0, delta, 0, msg.logfileName(), msg.logfileOffset()
                );
            }
        }
    }

    private void applyImportTaskDelta(
            String workspaceId,
            String op,
            Map<String, Object> row,
            Map<String, Object> oldRow,
            CanalBinlogMessage msg
    ) {
        boolean newActive = isImportActive(str(row.get("status")), row.get("deleted_at"));
        if ("INSERT".equals(op) && newActive) {
            aggregationRepository.applyWorkspaceSummaryDelta(
                    workspaceId, 0, 0, 0, 0, 1, msg.logfileName(), msg.logfileOffset()
            );
        } else if ("DELETE".equals(op) && newActive) {
            aggregationRepository.applyWorkspaceSummaryDelta(
                    workspaceId, 0, 0, 0, 0, -1, msg.logfileName(), msg.logfileOffset()
            );
        } else if ("UPDATE".equals(op)) {
            String oldStatus = oldRow != null && oldRow.containsKey("status") ? str(oldRow.get("status")) : str(row.get("status"));
            Object oldDeleted = oldRow != null && oldRow.containsKey("deleted_at") ? oldRow.get("deleted_at") : row.get("deleted_at");
            boolean oldActive = isImportActive(oldStatus, oldDeleted);
            long delta = (newActive ? 1 : 0) - (oldActive ? 1 : 0);
            if (delta != 0) {
                aggregationRepository.applyWorkspaceSummaryDelta(
                        workspaceId, 0, 0, 0, 0, delta, msg.logfileName(), msg.logfileOffset()
                );
            }
        }
    }

    private void syncCoalescedNeo4jProjections(
            Set<String> jobProjectionKeys,
            Set<String> jobDeleteKeys,
            Set<String> skillProjectionKeys
    ) {
        if (!neo4jGraphRepository.isAvailable()) {
            return;
        }
        List<Map<String, Object>> batch = new ArrayList<>();
        for (String key : jobProjectionKeys) {
            String[] parts = key.split("\\|");
            if (parts.length == 2) {
                checkpointRepository.loadPublishedJobProjectionByJobId(parts[0], parts[1]).ifPresent(batch::add);
            } else if (parts.length == 3 && "jv".equals(parts[0])) {
                checkpointRepository.loadPublishedJobProjectionByVersionId(parts[1], parts[2]).ifPresent(batch::add);
            }
        }
        for (String key : skillProjectionKeys) {
            String[] parts = key.split("\\|");
            if (parts.length == 2) {
                for (String jvId : checkpointRepository.listPublishedJobVersionIdsForSkill(parts[0], parts[1])) {
                    checkpointRepository.loadPublishedJobProjectionByVersionId(parts[0], jvId).ifPresent(batch::add);
                }
            }
        }
        if (!batch.isEmpty()) {
            neo4jGraphRepository.replaceJobProjectionsBatch(batch);
        }
        for (String delKey : jobDeleteKeys) {
            String[] parts = delKey.split("\\|");
            if (parts.length == 2) {
                neo4jGraphRepository.deleteJobProjection(parts[0], parts[1], null);
            }
        }
    }

    private void evictCoalescedCaches(Set<String> jobProjectionKeys, Set<String> workspacesToEvict) {
        for (String key : jobProjectionKeys) {
            String[] parts = key.split("\\|");
            if (parts.length == 2) {
                cacheService.evictJobCaches(parts[0], parts[1]);
            }
        }
        for (String ws : workspacesToEvict) {
            cacheService.evictWorkspaceGraphCaches(ws);
        }
    }

    private static boolean isImportActive(String status, Object deletedAt) {
        if (deletedAt != null && !deletedAt.toString().isBlank()) {
            return false;
        }
        return "pending".equalsIgnoreCase(status) || "running".equalsIgnoreCase(status);
    }

    private static String str(Object v) {
        if (v == null) return null;
        String s = v.toString();
        return s.isBlank() ? null : s;
    }

    private static BigDecimal toBigDecimal(Object v) {
        if (v == null) return BigDecimal.ZERO;
        if (v instanceof BigDecimal bd) return bd;
        try {
            return new BigDecimal(v.toString());
        } catch (Exception ex) {
            return BigDecimal.ZERO;
        }
    }
}
