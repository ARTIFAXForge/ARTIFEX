package com.artifex.cdc;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.util.Map;
import java.util.UUID;

/**
 * Persists exhausted Canal CDC records to MySQL cdc_dlq_events for alerting & replay.
 */
@Component
public class CdcDlqHandler {

    private static final Logger log = LoggerFactory.getLogger(CdcDlqHandler.class);

    private final CdcCheckpointRepository checkpointRepository;
    private final ObjectMapper objectMapper;

    public CdcDlqHandler(CdcCheckpointRepository checkpointRepository, ObjectMapper objectMapper) {
        this.checkpointRepository = checkpointRepository;
        this.objectMapper = objectMapper;
    }

    public String recordDeadLetter(
            String sourceTopic,
            String dlqTopic,
            String key,
            String rawValue,
            Exception cause
    ) {
        String eventId = "cdc_unknown_" + UUID.randomUUID().toString().substring(0, 8);
        String tableName = "unknown";
        String eventType = "UNKNOWN";
        String workspaceId = "ws_default";
        String aggregateId = key == null ? "unknown" : key;
        String binlogFile = null;
        Long binlogOffset = null;
        String payloadJson = rawValue == null ? "{}" : rawValue;

        try {
            CanalBinlogMessage msg = objectMapper.readValue(payloadJson, CanalBinlogMessage.class);
            if (msg.table() != null && !msg.table().isBlank()) tableName = msg.table();
            if (msg.type() != null && !msg.type().isBlank()) eventType = msg.normalizedType();
            binlogFile = msg.logfileName();
            binlogOffset = msg.logfileOffset();
            Map<String, Object> firstRow = (msg.data() != null && !msg.data().isEmpty()) ? msg.data().getFirst() : Map.of();
            eventId = msg.deriveEventId(0, firstRow);
            workspaceId = msg.extractWorkspaceId(firstRow);
            aggregateId = msg.extractPrimaryKey(firstRow);
        } catch (Exception ignored) {
            payloadJson = "{\"raw\": " + toJsonString(rawValue) + "}";
        }

        String dlqId = checkpointRepository.insertDlqEvent(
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
                cause == null ? "unknown error" : cause.getMessage()
        );
        log.error("Recorded CDC DLQ alert dlq_id={} event_id={} table={} topic={}", dlqId, eventId, tableName, dlqTopic);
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
