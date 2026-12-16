package com.artifex.domain.imports;

import com.artifex.common.cache.CacheKeys;
import com.artifex.config.ArtifexProperties;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

import java.time.Instant;
import java.util.Map;

/**
 * Broadcasts import task cancellation events via Redis Pub/Sub so Python AI extraction
 * workers across any replica abort in-flight work immediately.
 */
@Component
public class ImportCancelBroadcaster {

    private static final Logger log = LoggerFactory.getLogger(ImportCancelBroadcaster.class);

    private final ObjectProvider<StringRedisTemplate> redisProvider;
    private final ArtifexProperties properties;
    private final ObjectMapper objectMapper;

    public ImportCancelBroadcaster(
            ObjectProvider<StringRedisTemplate> redisProvider,
            ArtifexProperties properties,
            ObjectMapper objectMapper
    ) {
        this.redisProvider = redisProvider;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    public boolean broadcastCancel(String workspaceId, String taskId, String actorId) {
        if (!properties.redis().enabled()) {
            log.info("Redis disabled; skipped Pub/Sub cancel broadcast for task_id={}", taskId);
            return false;
        }
        StringRedisTemplate redis = redisProvider.getIfAvailable();
        if (redis == null) {
            return false;
        }
        try {
            String message = objectMapper.writeValueAsString(Map.of(
                    "event", "import.task.cancelled",
                    "workspace_id", workspaceId,
                    "task_id", taskId,
                    "actor_id", actorId == null ? "system" : actorId,
                    "timestamp", Instant.now().toString()
            ));
            redis.convertAndSend(CacheKeys.importCancelChannel(), message);
            log.info("Published cancel signal to Redis channel={} task_id={}", CacheKeys.importCancelChannel(), taskId);
            return true;
        } catch (Exception ex) {
            log.warn("Failed to publish cancel signal for task_id={}: {}", taskId, ex.getMessage());
            return false;
        }
    }
}
