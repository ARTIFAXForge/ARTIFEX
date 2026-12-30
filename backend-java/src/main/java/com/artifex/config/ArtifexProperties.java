package com.artifex.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "artifex")
public record ArtifexProperties(
        AuthProperties auth,
        RedisProperties redis,
        Neo4jProperties neo4j,
        KafkaProperties kafka,
        CdcProperties cdc,
        OutboxProperties outbox,
        EvaluationProperties evaluation,
        PythonBackendProperties pythonBackend
) {
    public record AuthProperties(
            String mode,
            String sessionCookieName,
            String devWorkspaceId,
            String devOrganizationId,
            long sessionCacheTtlSeconds,
            boolean allowProxiedDevLogin
    ) {}

    public record RedisProperties(
            boolean enabled,
            String host,
            int port,
            String password,
            long defaultTtlSeconds,
            long nullTtlSeconds
    ) {}

    public record Neo4jProperties(
            boolean enabled,
            String uri,
            String username,
            String password,
            String database,
            String cypherDir
    ) {}

    /**
     * Unified 5-topic Kafka Event Bus fed by Canal Outbox Event Router:
     * - artifex.events.catalog
     * - artifex.events.tasks
     * - artifex.events.matching
     * - artifex.events.audit
     * - artifex.events.DLQ
     */
    public record KafkaProperties(
            boolean enabled,
            String catalogEventsTopic,
            String taskEventsTopic,
            String matchingEventsTopic,
            String auditEventsTopic,
            String dlqTopic,
            String consumerGroup
    ) {}

    public record CdcProperties(
            boolean enabled,
            String targetDatabase,
            int batchSize,
            int maxRetries,
            boolean reconcileOnStartup
    ) {}

    public record OutboxProperties(
            boolean relayEnabled,
            long pollIntervalMs,
            int batchSize,
            int leaseSeconds,
            int maxRetries
    ) {}

    public record EvaluationProperties(
            int globalMaxConcurrency,
            int workspaceMaxConcurrency,
            long idempotencyTtlSeconds
    ) {}

    public record PythonBackendProperties(
            String baseUrl,
            int connectTimeoutMs,
            int readTimeoutMs
    ) {}
}
