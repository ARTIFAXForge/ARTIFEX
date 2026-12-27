package com.artifex.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "artifex")
public record ArtifexProperties(
        AuthProperties auth,
        RedisProperties redis,
        Neo4jProperties neo4j,
        KafkaProperties kafka,
        CdcProperties cdc,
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

    public record KafkaProperties(
            boolean enabled,
            String binlogTopic,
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
