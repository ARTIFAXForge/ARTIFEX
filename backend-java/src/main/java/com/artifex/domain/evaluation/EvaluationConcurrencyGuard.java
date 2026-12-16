package com.artifex.domain.evaluation;

import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.cache.CacheKeys;
import com.artifex.config.ArtifexProperties;
import com.fasterxml.jackson.core.type.TypeReference;
import org.redisson.api.RLock;
import org.redisson.api.RSemaphore;
import org.redisson.api.RedissonClient;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;

/**
 * Distributed concurrency control and idempotency guard for evaluation runs:
 * - Global & per-workspace Redisson RSemaphore (scales across multiple backend-java replicas).
 * - Redisson RLock + Idempotency-Key store to prevent duplicate submissions.
 * - Automatic in-JVM fallback when Redis is disabled in local/test runs.
 */
@Component
public class EvaluationConcurrencyGuard {

    private final ObjectProvider<RedissonClient> redissonProvider;
    private final ArtifexCacheService cacheService;
    private final ArtifexProperties properties;

    private final Semaphore localGlobalSemaphore;
    private final ConcurrentHashMap<String, Semaphore> localWorkspaceSemaphores = new ConcurrentHashMap<>();
    private final ConcurrentHashMap<String, String> localIdempotencyMap = new ConcurrentHashMap<>();
    private final ConcurrentHashMap<String, Object> localIdempotencyLocks = new ConcurrentHashMap<>();
    private final ConcurrentHashMap<String, String> activePermitWorkspaces = new ConcurrentHashMap<>();

    public EvaluationConcurrencyGuard(
            ObjectProvider<RedissonClient> redissonProvider,
            ArtifexCacheService cacheService,
            ArtifexProperties properties
    ) {
        this.redissonProvider = redissonProvider;
        this.cacheService = cacheService;
        this.properties = properties;
        this.localGlobalSemaphore = new Semaphore(Math.max(1, properties.evaluation().globalMaxConcurrency()), true);
    }

    public record PermitStatus(
            boolean acquired,
            int globalAvailable,
            int workspaceAvailable,
            String reason
    ) {}

    public PermitStatus tryAcquire(String workspaceId, String runId) {
        RedissonClient redisson = redissonProvider.getIfAvailable();
        if (properties.redis().enabled() && redisson != null) {
            return tryAcquireDistributed(redisson, workspaceId, runId);
        }
        return tryAcquireLocal(workspaceId, runId);
    }

    public void release(String runId) {
        String workspaceId = activePermitWorkspaces.remove(runId);
        if (workspaceId == null) {
            return;
        }
        RedissonClient redisson = redissonProvider.getIfAvailable();
        if (properties.redis().enabled() && redisson != null) {
            try {
                redisson.getSemaphore(CacheKeys.evalWorkspaceSemaphore(workspaceId)).release();
            } catch (Exception ignored) {
            }
            try {
                redisson.getSemaphore(CacheKeys.evalGlobalSemaphore()).release();
            } catch (Exception ignored) {
            }
            return;
        }
        Semaphore wsSem = localWorkspaceSemaphores.get(workspaceId);
        if (wsSem != null) {
            wsSem.release();
        }
        localGlobalSemaphore.release();
    }

    public <T> T executeIdempotent(
            String workspaceId,
            String idempotencyKey,
            Supplier<String> existingRunIdLoader,
            Supplier<T> creator,
            java.util.function.Function<String, T> replayByRunId
    ) {
        if (idempotencyKey == null || idempotencyKey.isBlank()) {
            return creator.get();
        }
        String cacheKey = CacheKeys.evalIdempotency(workspaceId, idempotencyKey.trim());
        RedissonClient redisson = redissonProvider.getIfAvailable();
        if (properties.redis().enabled() && redisson != null) {
            RLock lock = redisson.getLock("lock:" + cacheKey);
            boolean locked = false;
            try {
                locked = lock.tryLock(5, 30, TimeUnit.SECONDS);
                Optional<Map<String, String>> cached = cacheService.get(cacheKey, new TypeReference<>() {});
                if (cached.isPresent() && cached.get().containsKey("run_id")) {
                    return replayByRunId.apply(cached.get().get("run_id"));
                }
                T created = creator.get();
                String runId = existingRunIdLoader.get();
                if (runId != null) {
                    cacheService.put(
                            cacheKey,
                            Map.of("run_id", runId),
                            Duration.ofSeconds(Math.max(30L, properties.evaluation().idempotencyTtlSeconds()))
                    );
                }
                return created;
            } catch (InterruptedException ie) {
                Thread.currentThread().interrupt();
                throw new IllegalStateException("Interrupted acquiring idempotency lock");
            } finally {
                if (locked && lock.isHeldByCurrentThread()) {
                    lock.unlock();
                }
            }
        }

        Object monitor = localIdempotencyLocks.computeIfAbsent(cacheKey, k -> new Object());
        synchronized (monitor) {
            String existingId = localIdempotencyMap.get(cacheKey);
            if (existingId != null) {
                return replayByRunId.apply(existingId);
            }
            T created = creator.get();
            String runId = existingRunIdLoader.get();
            if (runId != null) {
                localIdempotencyMap.put(cacheKey, runId);
            }
            return created;
        }
    }

    public Map<String, Object> snapshot(String workspaceId) {
        RedissonClient redisson = redissonProvider.getIfAvailable();
        if (properties.redis().enabled() && redisson != null) {
            RSemaphore global = initDistributedSemaphore(redisson, CacheKeys.evalGlobalSemaphore(), properties.evaluation().globalMaxConcurrency());
            RSemaphore ws = initDistributedSemaphore(redisson, CacheKeys.evalWorkspaceSemaphore(workspaceId), properties.evaluation().workspaceMaxConcurrency());
            return Map.of(
                    "mode", "redisson_distributed",
                    "global_limit", properties.evaluation().globalMaxConcurrency(),
                    "global_available", global.availablePermits(),
                    "workspace_limit", properties.evaluation().workspaceMaxConcurrency(),
                    "workspace_available", ws.availablePermits(),
                    "active_local_runs", activePermitWorkspaces.size()
            );
        }
        Semaphore wsSem = localWorkspaceSemaphores.computeIfAbsent(
                workspaceId,
                k -> new Semaphore(Math.max(1, properties.evaluation().workspaceMaxConcurrency()), true)
        );
        return Map.of(
                "mode", "local_semaphore",
                "global_limit", properties.evaluation().globalMaxConcurrency(),
                "global_available", localGlobalSemaphore.availablePermits(),
                "workspace_limit", properties.evaluation().workspaceMaxConcurrency(),
                "workspace_available", wsSem.availablePermits(),
                "active_local_runs", activePermitWorkspaces.size()
        );
    }

    private PermitStatus tryAcquireDistributed(RedissonClient redisson, String workspaceId, String runId) {
        RSemaphore global = initDistributedSemaphore(
                redisson,
                CacheKeys.evalGlobalSemaphore(),
                properties.evaluation().globalMaxConcurrency()
        );
        RSemaphore ws = initDistributedSemaphore(
                redisson,
                CacheKeys.evalWorkspaceSemaphore(workspaceId),
                properties.evaluation().workspaceMaxConcurrency()
        );
        if (!global.tryAcquire()) {
            return new PermitStatus(false, global.availablePermits(), ws.availablePermits(), "全局评测并发配额已满");
        }
        if (!ws.tryAcquire()) {
            global.release();
            return new PermitStatus(false, global.availablePermits(), ws.availablePermits(), "当前 Workspace 评测并发配额已满");
        }
        activePermitWorkspaces.put(runId, workspaceId);
        return new PermitStatus(true, global.availablePermits(), ws.availablePermits(), null);
    }

    private PermitStatus tryAcquireLocal(String workspaceId, String runId) {
        Semaphore ws = localWorkspaceSemaphores.computeIfAbsent(
                workspaceId,
                k -> new Semaphore(Math.max(1, properties.evaluation().workspaceMaxConcurrency()), true)
        );
        if (!localGlobalSemaphore.tryAcquire()) {
            return new PermitStatus(false, localGlobalSemaphore.availablePermits(), ws.availablePermits(), "全局评测并发配额已满");
        }
        if (!ws.tryAcquire()) {
            localGlobalSemaphore.release();
            return new PermitStatus(false, localGlobalSemaphore.availablePermits(), ws.availablePermits(), "当前 Workspace 评测并发配额已满");
        }
        activePermitWorkspaces.put(runId, workspaceId);
        return new PermitStatus(true, localGlobalSemaphore.availablePermits(), ws.availablePermits(), null);
    }

    private static RSemaphore initDistributedSemaphore(RedissonClient redisson, String key, int permits) {
        RSemaphore sem = redisson.getSemaphore(key);
        if (!sem.isExists()) {
            sem.trySetPermits(Math.max(1, permits));
        }
        return sem;
    }
}
