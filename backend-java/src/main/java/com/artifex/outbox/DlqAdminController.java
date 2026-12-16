package com.artifex.outbox;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.ApiException;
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
@RequestMapping("/api/v1/admin/dlq")
public class DlqAdminController {

    private final OutboxRepository outboxRepository;
    private final KafkaProjectionConsumer projectionConsumer;
    private final ObjectProvider<KafkaTemplate<String, String>> kafkaTemplateProvider;
    private final ObjectMapper objectMapper;

    public DlqAdminController(
            OutboxRepository outboxRepository,
            KafkaProjectionConsumer projectionConsumer,
            ObjectProvider<KafkaTemplate<String, String>> kafkaTemplateProvider,
            ObjectMapper objectMapper
    ) {
        this.outboxRepository = outboxRepository;
        this.projectionConsumer = projectionConsumer;
        this.kafkaTemplateProvider = kafkaTemplateProvider;
        this.objectMapper = objectMapper;
    }

    public record ReplayRequest(
            List<String> dlqIds,
            Boolean directExecute
    ) {}

    @GetMapping
    public ApiEnvelope<Map<String, Object>> listDlq(
            @RequestParam(required = false) String status,
            @RequestParam(defaultValue = "50") int limit
    ) {
        List<Map<String, Object>> items = outboxRepository.listDlqEvents(status, Math.min(Math.max(limit, 1), 200));
        return ApiEnvelope.ok(Map.of(
                "items", items,
                "total", items.size()
        ));
    }

    @PostMapping("/replay")
    public ApiEnvelope<Map<String, Object>> replay(@RequestBody(required = false) ReplayRequest request) {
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
            String dlqId = (String) row.get("dlq_id");
            String payloadJson = (String) row.get("payload");
            String sourceTopic = (String) row.get("source_topic");
            String aggregateId = (String) row.get("aggregate_id");
            try {
                if (direct || kafkaTemplate == null) {
                    OutboxEventRecord event = objectMapper.readValue(payloadJson, OutboxEventRecord.class);
                    projectionConsumer.processEvent(event);
                } else {
                    kafkaTemplate.send(sourceTopic, aggregateId, payloadJson).get(10, TimeUnit.SECONDS);
                }
                outboxRepository.markDlqReplayed(dlqId);
                replayed++;
            } catch (Exception ex) {
                Map<String, Object> fail = new LinkedHashMap<>();
                fail.put("dlq_id", dlqId);
                fail.put("error", ex.getMessage());
                failures.add(fail);
            }
        }

        return ApiEnvelope.ok(Map.of(
                "requested", targets.size(),
                "replayed", replayed,
                "failed", failures.size(),
                "failures", failures
        ));
    }
}
