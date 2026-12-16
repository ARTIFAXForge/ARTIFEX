package com.artifex.common.cache;

import com.artifex.config.ArtifexProperties;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import org.redisson.api.RBloomFilter;
import org.redisson.api.RLock;
import org.redisson.api.RedissonClient;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;

import java.time.Duration;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;

/**
 * Redis + Redisson caching layer with:
 * - Null-sentinel short TTL (60s) + optional Bloom filter against cache penetration.
 * - Redisson RLock singleflight double-check against cache breakdown (hot-key stampede).
 * - Graceful pass-through fallback when Redis is disabled or temporarily unavailable.
 */
@Service
public class ArtifexCacheService {

    private static final Logger log = LoggerFactory.getLogger(ArtifexCacheService.class);
    private static final String NULL_SENTINEL = "__ARTIFEX_NULL__";

    private final ObjectProvider<StringRedisTemplate> redisProvider;
    private final ObjectProvider<RedissonClient> redissonProvider;
    private final ObjectMapper objectMapper;
    private final ArtifexProperties properties;
    private final Counter hitCounter;
    private final Counter missCounter;
    private final Counter nullHitCounter;

    public ArtifexCacheService(
            ObjectProvider<StringRedisTemplate> redisProvider,
            ObjectProvider<RedissonClient> redissonProvider,
            ObjectMapper objectMapper,
            ArtifexProperties properties,
            MeterRegistry meterRegistry
    ) {
        this.redisProvider = redisProvider;
        this.redissonProvider = redissonProvider;
        this.objectMapper = objectMapper;
        this.properties = properties;
        this.hitCounter = Counter.builder("artifex.cache.hits").register(meterRegistry);
        this.missCounter = Counter.builder("artifex.cache.misses").register(meterRegistry);
        this.nullHitCounter = Counter.builder("artifex.cache.null_hits").register(meterRegistry);
    }

    public boolean isRedisActive() {
        return properties.redis().enabled() && redisProvider.getIfAvailable() != null;
    }

    public <T> Optional<T> getOrLoad(
            String key,
            TypeReference<T> typeRef,
            Duration ttl,
            Supplier<Optional<T>> loader
    ) {
        if (!isRedisActive()) {
            return loader.get();
        }
        StringRedisTemplate redis = redisProvider.getIfAvailable();
        if (redis == null) {
            return loader.get();
        }

        try {
            String cached = redis.opsForValue().get(key);
            if (cached != null) {
                if (NULL_SENTINEL.equals(cached)) {
                    nullHitCounter.increment();
                    return Optional.empty();
                }
                hitCounter.increment();
                return Optional.of(objectMapper.readValue(cached, typeRef));
            }
        } catch (Exception ex) {
            log.warn("Redis read failed for key={}, falling back to DB: {}", key, ex.getMessage());
            return loader.get();
        }

        missCounter.increment();
        RedissonClient redisson = redissonProvider.getIfAvailable();
        if (redisson != null) {
            RLock lock = redisson.getLock("lock:" + key);
            boolean locked = false;
            try {
                locked = lock.tryLock(3, 15, TimeUnit.SECONDS);
                if (locked) {
                    String recheck = redis.opsForValue().get(key);
                    if (recheck != null) {
                        if (NULL_SENTINEL.equals(recheck)) {
                            nullHitCounter.increment();
                            return Optional.empty();
                        }
                        hitCounter.increment();
                        return Optional.of(objectMapper.readValue(recheck, typeRef));
                    }
                    return loadAndStore(redis, key, ttl, loader);
                }
            } catch (InterruptedException ie) {
                Thread.currentThread().interrupt();
            } catch (Exception ex) {
                log.warn("Redisson lock rebuild failed for key={}: {}", key, ex.getMessage());
            } finally {
                if (locked && lock.isHeldByCurrentThread()) {
                    lock.unlock();
                }
            }
        }
        return loadAndStore(redis, key, ttl, loader);
    }

    private <T> Optional<T> loadAndStore(
            StringRedisTemplate redis,
            String key,
            Duration ttl,
            Supplier<Optional<T>> loader
    ) {
        Optional<T> loaded = loader.get();
        try {
            if (loaded.isPresent()) {
                redis.opsForValue().set(key, objectMapper.writeValueAsString(loaded.get()), ttl);
            } else {
                long nullTtl = Math.max(10L, properties.redis().nullTtlSeconds());
                redis.opsForValue().set(key, NULL_SENTINEL, Duration.ofSeconds(nullTtl));
            }
        } catch (Exception ex) {
            log.warn("Redis write failed for key={}: {}", key, ex.getMessage());
        }
        return loaded;
    }

    public void put(String key, Object value, Duration ttl) {
        if (!isRedisActive()) {
            return;
        }
        StringRedisTemplate redis = redisProvider.getIfAvailable();
        if (redis == null) {
            return;
        }
        try {
            redis.opsForValue().set(key, objectMapper.writeValueAsString(value), ttl);
        } catch (Exception ex) {
            log.warn("Redis put failed for key={}: {}", key, ex.getMessage());
        }
    }

    public <T> Optional<T> get(String key, TypeReference<T> typeRef) {
        if (!isRedisActive()) {
            return Optional.empty();
        }
        StringRedisTemplate redis = redisProvider.getIfAvailable();
        if (redis == null) {
            return Optional.empty();
        }
        try {
            String raw = redis.opsForValue().get(key);
            if (raw == null || NULL_SENTINEL.equals(raw)) {
                return Optional.empty();
            }
            hitCounter.increment();
            return Optional.of(objectMapper.readValue(raw, typeRef));
        } catch (Exception ex) {
            log.warn("Redis get failed for key={}: {}", key, ex.getMessage());
            return Optional.empty();
        }
    }

    public void evict(String key) {
        if (!isRedisActive()) {
            return;
        }
        StringRedisTemplate redis = redisProvider.getIfAvailable();
        if (redis != null) {
            try {
                redis.delete(key);
            } catch (Exception ex) {
                log.warn("Redis delete failed for key={}: {}", key, ex.getMessage());
            }
        }
    }

    public void evictByPrefix(String prefix) {
        if (!isRedisActive()) {
            return;
        }
        StringRedisTemplate redis = redisProvider.getIfAvailable();
        if (redis != null) {
            try {
                Set<String> keys = redis.keys(prefix + "*");
                if (keys != null && !keys.isEmpty()) {
                    redis.delete(keys);
                }
            } catch (Exception ex) {
                log.warn("Redis prefix evict failed for prefix={}: {}", prefix, ex.getMessage());
            }
        }
    }

    public void evictJobCaches(String workspaceId, String jobId) {
        evict(CacheKeys.jobLatest(workspaceId, jobId));
        evict(CacheKeys.jobVersions(workspaceId, jobId));
        evict(CacheKeys.jobGraph(workspaceId, jobId));
        evictByPrefix("artifex:" + workspaceId + ":job:" + jobId + ":v");
        evictByPrefix("artifex:" + workspaceId + ":graph:dashboard:");
        evictByPrefix("artifex:" + workspaceId + ":dashboard:");
        evictByPrefix("artifex:" + workspaceId + ":panorama:");
    }

    public void evictWorkspaceGraphCaches(String workspaceId) {
        evictByPrefix("artifex:" + workspaceId + ":graph:");
        evictByPrefix("artifex:" + workspaceId + ":dashboard:");
        evictByPrefix("artifex:" + workspaceId + ":panorama:");
    }

    public void recordInBloomFilter(String bloomKey, String value) {
        if (!isRedisActive()) {
            return;
        }
        RedissonClient redisson = redissonProvider.getIfAvailable();
        if (redisson == null) {
            return;
        }
        try {
            RBloomFilter<String> filter = redisson.getBloomFilter(bloomKey);
            if (!filter.isExists()) {
                filter.tryInit(100_000L, 0.01);
            }
            filter.add(value);
        } catch (Exception ex) {
            log.debug("Bloom filter add skipped for {}: {}", bloomKey, ex.getMessage());
        }
    }

    public boolean mightExistInBloomFilter(String bloomKey, String value) {
        if (!isRedisActive()) {
            return true;
        }
        RedissonClient redisson = redissonProvider.getIfAvailable();
        if (redisson == null) {
            return true;
        }
        try {
            RBloomFilter<String> filter = redisson.getBloomFilter(bloomKey);
            if (!filter.isExists()) {
                return true;
            }
            return filter.contains(value);
        } catch (Exception ex) {
            return true;
        }
    }
}
