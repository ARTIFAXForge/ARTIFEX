package com.artifex.outbox;

import com.artifex.config.ArtifexProperties;
import org.springframework.stereotype.Service;

import java.util.Map;

/**
 * Transactional domain event publisher. Every method writes into MySQL outbox_events
 * inside the caller's active transaction so DB state and Kafka events stay strictly atomic.
 */
@Service
public class OutboxPublisher {

    private final OutboxRepository repository;
    private final ArtifexProperties properties;

    public OutboxPublisher(OutboxRepository repository, ArtifexProperties properties) {
        this.repository = repository;
        this.properties = properties;
    }

    public String publishCatalog(
            String workspaceId,
            String eventType,
            String aggregateType,
            String aggregateId,
            Map<String, Object> payload
    ) {
        return repository.enqueue(
                workspaceId,
                properties.kafka().catalogEventsTopic(),
                eventType,
                aggregateType,
                aggregateId,
                payload
        );
    }

    public String publishTask(
            String workspaceId,
            String eventType,
            String aggregateType,
            String aggregateId,
            Map<String, Object> payload
    ) {
        return repository.enqueue(
                workspaceId,
                properties.kafka().taskEventsTopic(),
                eventType,
                aggregateType,
                aggregateId,
                payload
        );
    }

    public String publishMatching(
            String workspaceId,
            String eventType,
            String aggregateId,
            Map<String, Object> payload
    ) {
        return repository.enqueue(
                workspaceId,
                properties.kafka().matchingEventsTopic(),
                eventType,
                "match",
                aggregateId,
                payload
        );
    }

    public String publishAudit(
            String workspaceId,
            String eventType,
            String aggregateType,
            String aggregateId,
            Map<String, Object> payload
    ) {
        return repository.enqueue(
                workspaceId,
                properties.kafka().auditEventsTopic(),
                eventType,
                aggregateType,
                aggregateId,
                payload
        );
    }
}
