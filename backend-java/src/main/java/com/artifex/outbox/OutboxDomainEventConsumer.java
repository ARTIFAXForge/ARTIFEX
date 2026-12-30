package com.artifex.outbox;

import com.artifex.cdc.CdcCheckpointRepository;
import com.artifex.cdc.IncrementalAggregationRepository;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.config.ArtifexProperties;
import com.artifex.domain.graphs.Neo4jGraphRepository;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.kafka.support.Acknowledgment;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * Unified Java Kafka Event Consumer for the Canal Outbox Event Router bus:
 * - artifex.events.catalog  -> Redis cache eviction, Neo4j graph projection sync, workspace agg refresh
 * - artifex.events.tasks    -> Task/dashboard cache invalidation & metrics
 * - artifex.events.matching -> Match cache invalidation & metrics
 * - artifex.events.audit    -> Audit metrics & workspace/snapshot cache invalidation
 *
 * Guarantees strict idempotency via consumed_events (INSERT IGNORE) and
 * MANUAL_IMMEDIATE Kafka offset acknowledgment. Exhausted failures route to
 * the single unified DLQ (artifex.events.DLQ + outbox_dlq_events).
 */
@Component
public class OutboxDomainEventConsumer {

    private static final Logger log = LoggerFactory.getLogger(OutboxDomainEventConsumer.class);

    private final OutboxRepository outboxRepository;
    private final IncrementalAggregationRepository aggregationRepository;
    private final CdcCheckpointRepository checkpointRepository;
    private final Neo4jGraphRepository neo4jGraphRepository;
    private final ArtifexCacheService cacheService;
    private final ArtifexProperties properties;
    private final ObjectMapper objectMapper;
    private final MeterRegistry meterRegistry;
    private final Counter duplicateCounter;

    public OutboxDomainEventConsumer(
            OutboxRepository outboxRepository,
            IncrementalAggregationRepository aggregationRepository,
            CdcCheckpointRepository checkpointRepository,
            Neo4jGraphRepository neo4jGraphRepository,
            ArtifexCacheService cacheService,
            ArtifexProperties properties,
            ObjectMapper objectMapper,
            MeterRegistry meterRegistry
    ) {
        this.outboxRepository = outboxRepository;
        this.aggregationRepository = aggregationRepository;
        this.checkpointRepository = checkpointRepository;
        this.neo4jGraphRepository = neo4jGraphRepository;
        this.cacheService = cacheService;
        this.properties = properties;
        this.objectMapper = objectMapper;
        this.meterRegistry = meterRegistry;
        this.duplicateCounter = Counter.builder("artifex.outbox.consumer.duplicates_skipped").register(meterRegistry);
    }

    @KafkaListener(
            topics = {
                    "${artifex.kafka.catalog-events-topic:artifex.events.catalog}",
                    "${artifex.kafka.task-events-topic:artifex.events.tasks}",
                    "${artifex.kafka.matching-events-topic:artifex.events.matching}",
                    "${artifex.kafka.audit-events-topic:artifex.events.audit}"
            },
            groupId = "${artifex.kafka.consumer-group:artifex-java-event-consumer}",
            autoStartup = "${artifex.kafka.enabled:false}"
    )
    public void onDomainEvent(ConsumerRecord<String, String> record, Acknowledgment ack) throws Exception {
        OutboxEventRecord event = objectMapper.readValue(record.value(), OutboxEventRecord.class);
        processEvent(event, record.topic());
        ack.acknowledge();
    }

    @Transactional
    public boolean processEvent(OutboxEventRecord event, String topic) {
        String effectiveTopic = (topic == null || topic.isBlank()) ? event.topic() : topic;
        String consumerGroup = properties.kafka().consumerGroup();
        boolean claimed = outboxRepository.tryMarkConsumed(
                consumerGroup,
                event.eventId(),
                effectiveTopic,
                event.eventType()
        );
        if (!claimed) {
            duplicateCounter.increment();
            return false;
        }

        // Mark outbox row processed (safe: Canal Outbox Router ignores UPDATE DMLs)
        outboxRepository.markProcessed(event.eventId());

        String workspaceId = (event.workspaceId() == null || event.workspaceId().isBlank())
                ? "ws_default"
                : event.workspaceId();
        String aggType = event.aggregateType() == null ? "" : event.aggregateType().toLowerCase();
        String eventType = event.eventType() == null ? "" : event.eventType().toLowerCase();

        if (effectiveTopic.equals(properties.kafka().catalogEventsTopic())) {
            handleCatalogEvent(workspaceId, aggType, event.aggregateId(), eventType);
        } else if (effectiveTopic.equals(properties.kafka().taskEventsTopic())) {
            cacheService.evictWorkspaceGraphCaches(workspaceId);
            if ("import_task".equals(aggType)) {
                aggregationRepository.reconcileWorkspace(workspaceId);
            }
        } else if (effectiveTopic.equals(properties.kafka().matchingEventsTopic())) {
            cacheService.evictByPrefix("artifex:" + workspaceId + ":match:");
        } else if (effectiveTopic.equals(properties.kafka().auditEventsTopic())) {
            if ("graph_snapshot".equals(aggType) || "workspace".equals(aggType)) {
                cacheService.evictWorkspaceGraphCaches(workspaceId);
            }
        }

        meterRegistry.counter(
                "artifex.outbox.consumer.processed",
                "topic", effectiveTopic,
                "event_type", event.eventType()
        ).increment();

        log.debug(
                "Outbox event processed: topic={} type={} workspace={} aggregate={}:{}",
                effectiveTopic,
                event.eventType(),
                workspaceId,
                event.aggregateType(),
                event.aggregateId()
        );
        return true;
    }

    private void handleCatalogEvent(
            String workspaceId,
            String aggregateType,
            String aggregateId,
            String eventType
    ) {
        if ("job".equals(aggregateType) || "job_version".equals(aggregateType)) {
            if (aggregateId != null && !aggregateId.isBlank()) {
                cacheService.evictJobCaches(workspaceId, aggregateId);
            }
            cacheService.evictWorkspaceGraphCaches(workspaceId);
            aggregationRepository.reconcileWorkspace(workspaceId);
            syncJobToNeo4j(workspaceId, aggregateId, eventType);
        } else if ("skill".equals(aggregateType)) {
            cacheService.evictWorkspaceGraphCaches(workspaceId);
            aggregationRepository.reconcileWorkspace(workspaceId);
            syncSkillJobsToNeo4j(workspaceId, aggregateId);
        } else if ("occupation_field".equals(aggregateType)) {
            cacheService.evictWorkspaceGraphCaches(workspaceId);
            aggregationRepository.reconcileWorkspace(workspaceId);
        } else {
            cacheService.evictWorkspaceGraphCaches(workspaceId);
        }
    }

    private void syncJobToNeo4j(String workspaceId, String jobId, String eventType) {
        if (!neo4jGraphRepository.isAvailable() || jobId == null || jobId.isBlank()) {
            return;
        }
        if (eventType.endsWith(".deleted") || eventType.endsWith(".archived")) {
            neo4jGraphRepository.deleteJobProjection(workspaceId, jobId, null);
            return;
        }
        checkpointRepository.loadPublishedJobProjectionByJobId(workspaceId, jobId)
                .ifPresentOrElse(
                        proj -> neo4jGraphRepository.replaceJobProjectionsBatch(List.of(proj)),
                        () -> neo4jGraphRepository.deleteJobProjection(workspaceId, jobId, null)
                );
    }

    private void syncSkillJobsToNeo4j(String workspaceId, String skillId) {
        if (!neo4jGraphRepository.isAvailable() || skillId == null || skillId.isBlank()) {
            return;
        }
        List<Map<String, Object>> batch = new ArrayList<>();
        for (String jvId : checkpointRepository.listPublishedJobVersionIdsForSkill(workspaceId, skillId)) {
            checkpointRepository.loadPublishedJobProjectionByVersionId(workspaceId, jvId).ifPresent(batch::add);
        }
        if (!batch.isEmpty()) {
            neo4jGraphRepository.replaceJobProjectionsBatch(batch);
        }
    }
}
