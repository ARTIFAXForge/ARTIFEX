package com.artifex.outbox;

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

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * Kafka Projection Consumer (replaces Python GraphSyncWorker):
 * - Manual ACK (AckMode.MANUAL_IMMEDIATE).
 * - Strict idempotency via consumed_events (consumer_group, event_id).
 * - Projects PostgreSQL truth into Neo4j via Cypher and invalidates Redis caches.
 */
@Component
public class KafkaProjectionConsumer {

    private static final Logger log = LoggerFactory.getLogger(KafkaProjectionConsumer.class);

    private final OutboxRepository outboxRepository;
    private final Neo4jGraphRepository neo4jGraphRepository;
    private final ArtifexCacheService cacheService;
    private final ArtifexProperties properties;
    private final ObjectMapper objectMapper;
    private final Counter consumedCounter;
    private final Counter duplicateCounter;

    public KafkaProjectionConsumer(
            OutboxRepository outboxRepository,
            Neo4jGraphRepository neo4jGraphRepository,
            ArtifexCacheService cacheService,
            ArtifexProperties properties,
            ObjectMapper objectMapper,
            MeterRegistry meterRegistry
    ) {
        this.outboxRepository = outboxRepository;
        this.neo4jGraphRepository = neo4jGraphRepository;
        this.cacheService = cacheService;
        this.properties = properties;
        this.objectMapper = objectMapper;
        this.consumedCounter = Counter.builder("artifex.kafka.projection.consumed").register(meterRegistry);
        this.duplicateCounter = Counter.builder("artifex.kafka.projection.duplicates_skipped").register(meterRegistry);
    }

    @KafkaListener(
            topics = "${artifex.kafka.graph-events-topic:artifex.graph.events}",
            groupId = "${artifex.kafka.consumer-group:artifex-graph-projector}",
            autoStartup = "${artifex.kafka.enabled:false}"
    )
    public void onGraphEvent(ConsumerRecord<String, String> record, Acknowledgment ack) throws Exception {
        OutboxEventRecord event = objectMapper.readValue(record.value(), OutboxEventRecord.class);
        processEvent(event);
        ack.acknowledge();
    }

    /**
     * Processes one graph event idempotently. Returns true if newly applied, false if skipped as duplicate.
     */
    public boolean processEvent(OutboxEventRecord event) {
        String consumerGroup = properties.kafka().consumerGroup();
        if (outboxRepository.isAlreadyConsumed(consumerGroup, event.eventId())) {
            duplicateCounter.increment();
            log.debug("Skipping duplicate outbox event_id={} in group={}", event.eventId(), consumerGroup);
            return false;
        }

        applyGraphProjection(event);

        boolean inserted = outboxRepository.tryMarkConsumed(consumerGroup, event.eventId(), event.eventType());
        if (!inserted) {
            duplicateCounter.increment();
            return false;
        }

        invalidateRelatedCaches(event);
        consumedCounter.increment();
        log.info("Projected event_id={} type={} aggregate={}", event.eventId(), event.eventType(), event.aggregateId());
        return true;
    }

    private void applyGraphProjection(OutboxEventRecord event) {
        String workspaceId = event.workspaceId();
        Map<String, Object> payload = event.payload();
        switch (event.eventType()) {
            case "job.published" -> {
                String jobVersionId = requiredString(payload, "job_version_id");
                Optional<Map<String, Object>> projection = outboxRepository.loadPublishedJobProjection(workspaceId, jobVersionId);
                projection.ifPresent(p -> neo4jGraphRepository.replaceJobProjectionsBatch(List.of(p)));
            }
            case "job.archived" -> {
                String jobId = requiredString(payload, "job_id");
                String jobVersionId = requiredString(payload, "job_version_id");
                neo4jGraphRepository.deleteJobProjection(workspaceId, jobId, jobVersionId);
            }
            case "skill.published", "skill.archived" -> {
                String skillId = requiredString(payload, "skill_id");
                projectAllJobsForSkill(workspaceId, skillId);
            }
            case "skill.merged" -> {
                String targetSkillId = requiredString(payload, "target_skill_id");
                projectAllJobsForSkill(workspaceId, targetSkillId);
                List<String> mergedIds = stringList(payload.get("merged_skill_ids"));
                if (!mergedIds.isEmpty()) {
                    neo4jGraphRepository.deleteMergedSkills(workspaceId, mergedIds);
                }
            }
            default -> log.info("Ignoring non-graph event type={} event_id={}", event.eventType(), event.eventId());
        }
    }

    private void projectAllJobsForSkill(String workspaceId, String skillId) {
        List<String> jvIds = outboxRepository.listPublishedJobVersionIdsForSkill(workspaceId, skillId);
        List<Map<String, Object>> projections = new ArrayList<>();
        for (String jvId : jvIds) {
            outboxRepository.loadPublishedJobProjection(workspaceId, jvId).ifPresent(projections::add);
        }
        if (!projections.isEmpty()) {
            neo4jGraphRepository.replaceJobProjectionsBatch(projections);
        }
    }

    private void invalidateRelatedCaches(OutboxEventRecord event) {
        String workspaceId = event.workspaceId();
        if ("job".equals(event.aggregateType())) {
            cacheService.evictJobCaches(workspaceId, event.aggregateId());
        } else {
            cacheService.evictWorkspaceGraphCaches(workspaceId);
        }
    }

    private static String requiredString(Map<String, Object> payload, String key) {
        Object val = payload == null ? null : payload.get(key);
        if (!(val instanceof String s) || s.isBlank()) {
            throw new IllegalArgumentException("Outbox event payload missing required string: " + key);
        }
        return s;
    }

    private static List<String> stringList(Object raw) {
        if (!(raw instanceof List<?> list)) {
            return List.of();
        }
        List<String> result = new ArrayList<>();
        for (Object item : list) {
            if (item instanceof String s && !s.isBlank()) {
                result.add(s);
            }
        }
        return result;
    }
}
