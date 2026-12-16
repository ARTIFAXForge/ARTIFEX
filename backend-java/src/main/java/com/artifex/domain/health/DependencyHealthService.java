package com.artifex.domain.health;

import com.artifex.config.ArtifexProperties;
import org.apache.kafka.clients.admin.AdminClient;
import org.apache.kafka.clients.admin.AdminClientConfig;
import org.neo4j.driver.Driver;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.TimeUnit;

@Service
public class DependencyHealthService {

    private final JdbcTemplate jdbcTemplate;
    private final ObjectProvider<StringRedisTemplate> redisProvider;
    private final ObjectProvider<Driver> neo4jProvider;
    private final ArtifexProperties properties;
    private final String kafkaBootstrapServers;

    public DependencyHealthService(
            JdbcTemplate jdbcTemplate,
            ObjectProvider<StringRedisTemplate> redisProvider,
            ObjectProvider<Driver> neo4jProvider,
            ArtifexProperties properties,
            @Value("${spring.kafka.bootstrap-servers:127.0.0.1:9092}") String kafkaBootstrapServers
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.redisProvider = redisProvider;
        this.neo4jProvider = neo4jProvider;
        this.properties = properties;
        this.kafkaBootstrapServers = kafkaBootstrapServers;
    }

    public Map<String, Object> checkAll() {
        Map<String, Object> deps = new LinkedHashMap<>();
        boolean allHealthy = true;

        Map<String, Object> pg = checkPostgres();
        deps.put("postgres", pg);
        if (!"ok".equals(pg.get("status"))) {
            allHealthy = false;
        }

        Map<String, Object> redis = checkRedis();
        deps.put("redis", redis);
        if (properties.redis().enabled() && !"ok".equals(redis.get("status"))) {
            allHealthy = false;
        }

        Map<String, Object> kafka = checkKafka();
        deps.put("kafka", kafka);
        if (properties.kafka().enabled() && !"ok".equals(kafka.get("status"))) {
            allHealthy = false;
        }

        Map<String, Object> neo4j = checkNeo4j();
        deps.put("neo4j", neo4j);
        if (properties.neo4j().enabled() && !"ok".equals(neo4j.get("status"))) {
            allHealthy = false;
        }

        Map<String, Object> report = new LinkedHashMap<>();
        report.put("status", allHealthy ? "ok" : "degraded");
        report.put("service", "artifex-backend-java");
        report.put("version", "0.1.0");
        report.put("runtime", Map.of(
                "java_version", System.getProperty("java.version"),
                "virtual_threads", Thread.currentThread().isVirtual()
        ));
        report.put("dependencies", deps);
        return report;
    }

    private Map<String, Object> checkPostgres() {
        long start = System.nanoTime();
        try {
            Integer one = jdbcTemplate.queryForObject("SELECT 1", Integer.class);
            long latencyMs = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start);
            return Map.of("status", (one != null && one == 1) ? "ok" : "error", "latency_ms", latencyMs);
        } catch (Exception ex) {
            return Map.of("status", "error", "detail", ex.getMessage() == null ? "unreachable" : ex.getMessage());
        }
    }

    private Map<String, Object> checkRedis() {
        if (!properties.redis().enabled()) {
            return Map.of("status", "disabled");
        }
        StringRedisTemplate redis = redisProvider.getIfAvailable();
        if (redis == null || redis.getConnectionFactory() == null) {
            return Map.of("status", "error", "detail", "Redis template not initialized");
        }
        long start = System.nanoTime();
        try (var conn = redis.getConnectionFactory().getConnection()) {
            String pong = conn.ping();
            long latencyMs = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start);
            return Map.of("status", "PONG".equalsIgnoreCase(pong) ? "ok" : "error", "latency_ms", latencyMs);
        } catch (Exception ex) {
            return Map.of("status", "error", "detail", ex.getMessage() == null ? "unreachable" : ex.getMessage());
        }
    }

    private Map<String, Object> checkKafka() {
        if (!properties.kafka().enabled()) {
            return Map.of("status", "disabled");
        }
        long start = System.nanoTime();
        try (AdminClient admin = AdminClient.create(Map.of(
                AdminClientConfig.BOOTSTRAP_SERVERS_CONFIG, kafkaBootstrapServers,
                AdminClientConfig.REQUEST_TIMEOUT_MS_CONFIG, 3000,
                AdminClientConfig.DEFAULT_API_TIMEOUT_MS_CONFIG, 3000
        ))) {
            String clusterId = admin.describeCluster().clusterId().get(3, TimeUnit.SECONDS);
            long latencyMs = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start);
            return Map.of("status", "ok", "cluster_id", clusterId, "latency_ms", latencyMs);
        } catch (Exception ex) {
            return Map.of("status", "error", "detail", ex.getMessage() == null ? "unreachable" : ex.getMessage());
        }
    }

    private Map<String, Object> checkNeo4j() {
        if (!properties.neo4j().enabled()) {
            return Map.of("status", "disabled");
        }
        Driver driver = neo4jProvider.getIfAvailable();
        if (driver == null) {
            return Map.of("status", "error", "detail", "Neo4j driver not initialized");
        }
        long start = System.nanoTime();
        try {
            driver.verifyConnectivity();
            long latencyMs = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start);
            return Map.of("status", "ok", "latency_ms", latencyMs);
        } catch (Exception ex) {
            return Map.of("status", "error", "detail", ex.getMessage() == null ? "unreachable" : ex.getMessage());
        }
    }
}
