package com.artifex.outbox;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.util.UUID;

@Component
public class DlqHandler {

    private static final Logger log = LoggerFactory.getLogger(DlqHandler.class);

    private final OutboxRepository outboxRepository;
    private final ObjectMapper objectMapper;

    public DlqHandler(OutboxRepository outboxRepository, ObjectMapper objectMapper) {
        this.outboxRepository = outboxRepository;
        this.objectMapper = objectMapper;
    }

    public String recordDeadLetter(
            String sourceTopic,
            String dlqTopic,
            String key,
            String rawValue,
            Exception cause
    ) {
        String eventId = "unknown_" + UUID.randomUUID().toString().substring(0, 8);
        String eventType = "unknown";
        String workspaceId = "ws_default";
        String aggregateType = "unknown";
        String aggregateId = key == null ? "unknown" : key;
        String payloadJson = rawValue == null ? "{}" : rawValue;

        try {
            OutboxEventRecord parsed = objectMapper.readValue(payloadJson, OutboxEventRecord.class);
            if (parsed.eventId() != null && !parsed.eventId().isBlank()) eventId = parsed.eventId();
            if (parsed.eventType() != null && !parsed.eventType().isBlank()) eventType = parsed.eventType();
            if (parsed.workspaceId() != null && !parsed.workspaceId().isBlank()) workspaceId = parsed.workspaceId();
            if (parsed.aggregateType() != null && !parsed.aggregateType().isBlank()) aggregateType = parsed.aggregateType();
            if (parsed.aggregateId() != null && !parsed.aggregateId().isBlank()) aggregateId = parsed.aggregateId();
        } catch (Exception ignored) {
            payloadJson = "{\"raw\": " + toJsonString(rawValue) + "}";
        }

        String dlqId = outboxRepository.insertDlqEvent(
                eventId,
                eventType,
                workspaceId,
                aggregateType,
                aggregateId,
                sourceTopic,
                dlqTopic,
                payloadJson,
                cause == null ? "unknown error" : cause.getMessage()
        );
        log.error("Recorded DLQ alert dlq_id={} event_id={} topic={}", dlqId, eventId, dlqTopic);
        return dlqId;
    }

    private String toJsonString(String s) {
        try {
            return objectMapper.writeValueAsString(s == null ? "" : s);
        } catch (Exception ex) {
            return "\"\"";
        }
    }
}
