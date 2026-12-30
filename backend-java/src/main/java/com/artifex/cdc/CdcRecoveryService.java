package com.artifex.cdc;

import com.artifex.common.api.ApiException;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.config.ArtifexProperties;
import com.artifex.domain.graphs.Neo4jGraphRepository;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.http.HttpStatus;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Service;

import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

/**
 * Fault Recovery & Consistency Repair Service for Canal + Kafka CDC pipeline:
 * 1. Dead-Letter Queue (DLQ) replay (direct idempotent execution or re-publish to Kafka).
 * 2. Full-workspace incremental aggregation drift detection & atomic snapshot rebuild.
 * 3. Optional Neo4j projection resync and Redis cache invalidation.
 */
@Service
public class CdcRecoveryService {

    private final CdcCheckpointRepository checkpointRepository;
    private final IncrementalAggregationRepository aggregationRepository;
    private final IncrementalAggregationService aggregationService;
    private final Neo4jGraphRepository neo4jGraphRepository;
    private final ArtifexCacheService cacheService;
    private final ObjectProvider<KafkaTemplate<String, String>> kafkaTemplateProvider;
    private final ArtifexProperties properties;
    private final ObjectMapper objectMapper;

    public CdcRecoveryService(
            CdcCheckpointRepository checkpointRepository,
            IncrementalAggregationRepository aggregationRepository,
            IncrementalAggregationService aggregationService,
            Neo4jGraphRepository neo4jGraphRepository,
            ArtifexCacheService cacheService,
            ObjectProvider<KafkaTemplate<String, String>> kafkaTemplateProvider,
            ArtifexProperties properties,
            ObjectMapper objectMapper
    ) {
        this.checkpointRepository = checkpointRepository;
        this.aggregationRepository = aggregationRepository;
        this.aggregationService = aggregationService;
        this.neo4jGraphRepository = neo4jGraphRepository;
        this.cacheService = cacheService;
        this.kafkaTemplateProvider = kafkaTemplateProvider;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    public Map<String, Object> getStatus() {
        String group = properties.kafka().consumerGroup();
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("mode", "canal_outbox_router");
        out.put("consumer_group", group);
        out.put("catalog_topic", properties.kafka().catalogEventsTopic());
        out.put("dlq_topic", properties.kafka().dlqTopic());
        out.put("consumed_events_total", checkpointRepository.countConsumedEvents(group));
        out.put("pending_dlq_events", checkpointRepository.countPendingDlq());
        out.put("checkpoints", checkpointRepository.listCheckpoints());
        out.put("as_of", Instant.now());
        return out;
    }

    public List<Map<String, Object>> listDlq(String status, int limit) {
        return checkpointRepository.listDlqEvents(status, Math.min(Math.max(limit, 1), 200));
    }

    public Map<String, Object> replayDlq(List<String> dlqIds, boolean directExecute) {
        List<Map<String, Object>> targets = new ArrayList<>();
        if (dlqIds != null && !dlqIds.isEmpty()) {
            for (String dlqId : dlqIds) {
                Map<String, Object> row = checkpointRepository.findDlqById(dlqId)
                        .orElseThrow(() -> new ApiException(HttpStatus.NOT_FOUND, "CDC_DLQ_NOT_FOUND", "CDC 死信记录不存在: " + dlqId));
                targets.add(row);
            }
        } else {
            targets.addAll(checkpointRepository.listDlqEvents("pending_replay", 100));
        }

        KafkaTemplate<String, String> kafkaTemplate = kafkaTemplateProvider.getIfAvailable();
        int replayed = 0;
        List<Map<String, Object>> failures = new ArrayList<>();

        for (Map<String, Object> row : targets) {
            String dlqId = (String) row.get("dlq_id");
            String payloadJson = row.get("payload") == null ? "{}" : row.get("payload").toString();
            String sourceTopic = (String) row.get("source_topic");
            String aggregateId = (String) row.get("aggregate_id");
            try {
                if (directExecute || kafkaTemplate == null) {
                    CanalBinlogMessage msg = objectMapper.readValue(payloadJson, CanalBinlogMessage.class);
                    aggregationService.processMessage(msg, sourceTopic, 0, -1L);
                } else {
                    kafkaTemplate.send(sourceTopic, aggregateId, payloadJson).get(10, TimeUnit.SECONDS);
                }
                checkpointRepository.markDlqReplayed(dlqId);
                replayed++;
            } catch (Exception ex) {
                Map<String, Object> fail = new LinkedHashMap<>();
                fail.put("dlq_id", dlqId);
                fail.put("error", ex.getMessage());
                failures.add(fail);
            }
        }

        return Map.of(
                "requested", targets.size(),
                "replayed", replayed,
                "failed", failures.size(),
                "failures", failures
        );
    }

    /**
     * Reconciles incremental aggregation tables against MySQL truth and repairs any drift.
     */
    public Map<String, Object> reconcileWorkspace(String workspaceId, boolean syncNeo4j) {
        Map<String, Object> report = aggregationRepository.reconcileWorkspace(workspaceId);
        int neo4jSynced = 0;
        if (syncNeo4j && neo4jGraphRepository.isAvailable()) {
            List<Map<String, Object>> projections = new ArrayList<>();
            for (String jobId : checkpointRepository.listPublishedJobIdsForWorkspace(workspaceId)) {
                checkpointRepository.loadPublishedJobProjectionByJobId(workspaceId, jobId).ifPresent(projections::add);
            }
            if (!projections.isEmpty()) {
                neo4jGraphRepository.replaceJobProjectionsBatch(projections);
                neo4jSynced = projections.size();
            }
        }
        cacheService.evictWorkspaceGraphCaches(workspaceId);
        report.put("neo4j_jobs_resynced", neo4jSynced);
        report.put("caches_invalidated", true);
        report.put("reconciled_at", Instant.now());
        return report;
    }
}
