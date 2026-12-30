package com.artifex.outbox;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;

import java.time.Instant;
import java.util.Map;

@JsonIgnoreProperties(ignoreUnknown = true)
public record OutboxEventRecord(
        String eventId,
        String workspaceId,
        String topic,
        String eventType,
        String aggregateType,
        String aggregateId,
        Map<String, Object> payload,
        int retryCount,
        Instant createdAt
) {}
