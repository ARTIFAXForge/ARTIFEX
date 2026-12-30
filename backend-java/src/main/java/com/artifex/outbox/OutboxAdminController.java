package com.artifex.outbox;

import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.ApiException;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import com.artifex.domain.graphs.Neo4jGraphRepository;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.http.HttpStatus;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

@RestController
@RequestMapping({"/api/v1/admin/outbox", "/api/v1/admin/dlq"})
public class OutboxAdminController {

    private final OutboxRepository outboxRepository;
    private final OutboxRelayScheduler relayScheduler;
    private final OutboxDomainEventConsumer domainConsumer;
    private final WorkspaceProjectionRepository projectionRepository;
    private final Neo4jGraphRepository neo4jGraphRepository;
    private final ArtifexCacheService cacheService;
    private final ObjectProvider<KafkaTemplate<String, String>> kafkaTemplateProvider;
    private final ArtifexProperties properties;
    private final ObjectMapper objectMapper;

    public OutboxAdminController(
            OutboxRepository outboxRepository,
            OutboxRelayScheduler relayScheduler,
            OutboxDomainEventConsumer domainConsumer,
            WorkspaceProjectionRepository projectionRepository,
            Neo4jGraphRepository neo4jGraphRepository,
            ArtifexCacheService cacheService,
            ObjectProvider<KafkaTemplate<String, String>> kafkaTemplateProvider,
            ArtifexProperties properties,
            ObjectMapper objectMapper
    ) {
        this.outboxRepository = outboxRepository;
        this.relayScheduler = relayScheduler;
        this.domainConsumer = domainConsumer;
        this.projectionRepository = projectionRepository;
        this.neo4jGraphRepository = neo4jGraphRepository;
        this.cacheService = cacheService;
        this.kafkaTemplateProvider = kafkaTemplateProvider;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    public record ReplayRequest(List<String> dlqIds, Boolean directExecute) {}

    public record ReconcileRequest(String workspaceId, Boolean syncNeo4j) {}

    @GetMapping("/status")
    public ApiEnvelope<Map<String, Object>> status() {
        WorkspacePermissions.require(WorkspacePermissions.AUDIT_READ);
        Map<String, Object> out = new LinkedHashMap<>(outboxRepository.statusSummary());
        out.put("routing_mode", "canal_outbox_router");
        out.put("kafka_enabled", properties.kafka().enabled());
        out.put("consumer_group", properties.kafka().consumerGroup());
        out.put("topics", configuredTopics());
        return ApiEnvelope.ok(out);
    }

    @GetMapping("/topics")
    public ApiEnvelope<Map<String, Object>> topics() {
        WorkspacePermissions.require(WorkspacePermissions.AUDIT_READ);
        return ApiEnvelope.ok(configuredTopics());
    }

    @PostMapping("/relay-now")
    public ApiEnvelope<Map<String, Object>> relayNow() {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        int relayed = relayScheduler.relayBatchOnce();
        return ApiEnvelope.ok(Map.of("relayed_count", relayed));
    }

    @PostMapping("/reconcile")
    public ApiEnvelope<Map<String, Object>> reconcile(@RequestBody(required = false) ReconcileRequest request) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = (request != null && request.workspaceId() != null && !request.workspaceId().isBlank())
                ? request.workspaceId()
                : WorkspaceContext.requireWorkspaceId();
        boolean syncNeo4j = request != null && Boolean.TRUE.equals(request.syncNeo4j());
        return ApiEnvelope.ok(projectionRepository.reconcileWorkspaceFull(
                workspaceId, syncNeo4j, neo4jGraphRepository, cacheService
        ));
    }

    @GetMapping({"", "/dlq"})
    public ApiEnvelope<Map<String, Object>> listDlq(
            @RequestParam(required = false) String status,
            @RequestParam(defaultValue = "50") int limit
    ) {
        WorkspacePermissions.require(WorkspacePermissions.AUDIT_READ);
        List<Map<String, Object>> items = outboxRepository.listDlqEvents(status, Math.min(Math.max(limit, 1), 200));
        return ApiEnvelope.ok(Map.of("items", items, "total", items.size()));
    }

    @PostMapping({"/replay", "/dlq/replay"})
    public ApiEnvelope<Map<String, Object>> replay(@RequestBody(required = false) ReplayRequest request) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        List<Map<String, Object>> targets = new ArrayList<>();
        if (request != null && request.dlqIds() != null && !request.dlqIds().isEmpty()) {
            for (String dlqId : request.dlqIds()) {
                Map<String, Object> row = outboxRepository.findDlqById(dlqId)
                        .orElseThrow(() -> new ApiException(HttpStatus.NOT_FOUND, "DLQ_EVENT_NOT_FOUND", "死信记录不存在: " + dlqId));
                targets.add(row);
            }
        } else {
            targets.addAll(outboxRepository.listDlqEvents("pending_replay", 100));
        }

        boolean direct = request != null && Boolean.TRUE.equals(request.directExecute());
        KafkaTemplate<String, String> kafkaTemplate = kafkaTemplateProvider.getIfAvailable();

        int replayed = 0;
        List<Map<String, Object>> failures = new ArrayList<>();
        for (Map<String, Object> row : targets) {
            String dlqId = String.valueOf(row.get("dlq_id"));
            String payloadJson = String.valueOf(row.get("payload"));
            String sourceTopic = String.valueOf(row.get("source_topic"));
            String aggregateId = String.valueOf(row.get("aggregate_id"));
            try {
                if (direct || kafkaTemplate == null) {
                    OutboxEventRecord event = objectMapper.readValue(payloadJson, OutboxEventRecord.class);
                    domainConsumer.processEvent(event, sourceTopic);
                } else {
                    kafkaTemplate.send(sourceTopic, aggregateId, payloadJson).get(10, TimeUnit.SECONDS);
                }
                outboxRepository.markDlqReplayed(dlqId);
                replayed++;
            } catch (Exception ex) {
                failures.add(Map.of("dlq_id", dlqId, "error", ex.getMessage() == null ? "replay_failed" : ex.getMessage()));
            }
        }
        return ApiEnvelope.ok(Map.of(
                "requested", targets.size(),
                "replayed", replayed,
                "failed", failures.size(),
                "failures", failures
        ));
    }

    private Map<String, Object> configuredTopics() {
        var k = properties.kafka();
        Map<String, Object> topics = new LinkedHashMap<>();
        topics.put("catalog", k.catalogEventsTopic());
        topics.put("tasks", k.taskEventsTopic());
        topics.put("matching", k.matchingEventsTopic());
        topics.put("audit", k.auditEventsTopic());
        topics.put("dlq", k.dlqTopic());
        return topics;
    }
}
