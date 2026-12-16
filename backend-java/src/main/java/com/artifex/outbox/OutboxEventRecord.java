package com.artifex.outbox;

import java.time.Instant;
import java.util.Map;

public record OutboxEventRecord(
        String eventId,
        String workspaceId,
        String eventType,
        String aggregateType,
        String aggregateId,
        Map<String, Object> payload,
        int retryCount,
        int attemptCount,
        Instant createdAt
) {}
