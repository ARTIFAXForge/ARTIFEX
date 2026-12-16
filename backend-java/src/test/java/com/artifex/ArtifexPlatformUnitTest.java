package com.artifex;

import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import com.artifex.domain.evaluation.EvaluationConcurrencyGuard;
import com.artifex.domain.graphs.Neo4jGraphRepository;
import com.artifex.domain.imports.ImportStateMachine;
import com.artifex.outbox.KafkaProjectionConsumer;
import com.artifex.outbox.OutboxEventRecord;
import com.artifex.outbox.OutboxRelayScheduler;
import com.artifex.outbox.OutboxRepository;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.ObjectProvider;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class ArtifexPlatformUnitTest {

    private static ArtifexProperties defaultProps(int globalMax, int wsMax) {
        return new ArtifexProperties(
                new ArtifexProperties.AuthProperties("dev_auto_login", "artifex_session", "ws_default", "org_default", 60, true),
                new ArtifexProperties.RedisProperties(false, "127.0.0.1", 6379, "", 300, 60),
                new ArtifexProperties.Neo4jProperties(false, "bolt://127.0.0.1:7687", "neo4j", "neo4j", "neo4j", "."),
                new ArtifexProperties.KafkaProperties(false, "artifex.graph.events", "artifex.retrieval.events", "artifex.graph.events.DLQ", "artifex-graph-projector"),
                new ArtifexProperties.OutboxProperties(false, 500, 100, 120),
                new ArtifexProperties.EvaluationProperties(globalMax, wsMax, 600),
                new ArtifexProperties.PythonBackendProperties("http://127.0.0.1:8000", 2000, 10000)
        );
    }

    @Test
    void workspaceContextRestoresNestedScopesAndBypass() {
        WorkspaceContext.clear();
        WorkspaceContext.setWorkspaceId("ws_alpha");
        assertThat(WorkspaceContext.requireWorkspaceId()).isEqualTo("ws_alpha");
        assertThat(WorkspaceContext.isBypass()).isFalse();

        String nested = WorkspaceContext.runWithWorkspace("ws_beta", WorkspaceContext::requireWorkspaceId);
        assertThat(nested).isEqualTo("ws_beta");
        assertThat(WorkspaceContext.requireWorkspaceId()).isEqualTo("ws_alpha");

        boolean bypassed = WorkspaceContext.runBypassed(WorkspaceContext::isBypass);
        assertThat(bypassed).isTrue();
        assertThat(WorkspaceContext.isBypass()).isFalse();
        assertThat(WorkspaceContext.requireWorkspaceId()).isEqualTo("ws_alpha");
        WorkspaceContext.clear();
    }

    @Test
    void importStateMachineEnforcesStrictTransitions() {
        assertThat(ImportStateMachine.canTransition("pending", "running")).isTrue();
        assertThat(ImportStateMachine.canTransition("pending", "cancelled")).isTrue();
        assertThat(ImportStateMachine.canTransition("running", "cancelled")).isTrue();
        assertThat(ImportStateMachine.canTransition("running", "succeeded")).isTrue();
        assertThat(ImportStateMachine.canTransition("succeeded", "cancelled")).isFalse();
        assertThat(ImportStateMachine.canTransition("failed", "cancelled")).isFalse();
        assertThat(ImportStateMachine.canTransition("cancelled", "running")).isFalse();
    }

    @Test
    void evaluationConcurrencyGuardLimits50ConcurrentVirtualThreadsAndDeduplicates() throws Exception {
        @SuppressWarnings("unchecked")
        ObjectProvider<org.redisson.api.RedissonClient> redissonProvider = mock(ObjectProvider.class);
        ArtifexCacheService cache = mock(ArtifexCacheService.class);
        EvaluationConcurrencyGuard guard = new EvaluationConcurrencyGuard(
                redissonProvider, cache, defaultProps(10, 4)
        );

        AtomicInteger acquired = new AtomicInteger();
        AtomicInteger rejected = new AtomicInteger();
        List<String> acquiredRunIds = java.util.Collections.synchronizedList(new ArrayList<>());

        try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            List<Callable<Void>> tasks = new ArrayList<>();
            for (int i = 0; i < 50; i++) {
                final String runId = "evalrun_" + i;
                tasks.add(() -> {
                    var status = guard.tryAcquire("ws_default", runId);
                    if (status.acquired()) {
                        acquired.incrementAndGet();
                        acquiredRunIds.add(runId);
                    } else {
                        rejected.incrementAndGet();
                    }
                    return null;
                });
            }
            List<Future<Void>> futures = executor.invokeAll(tasks);
            for (Future<Void> f : futures) {
                f.get();
            }
        }

        // Workspace cap is 4; exactly 4 succeed and 46 are rate-limited.
        assertThat(acquired.get()).isEqualTo(4);
        assertThat(rejected.get()).isEqualTo(46);

        // Releasing permits frees capacity immediately.
        for (String runId : acquiredRunIds) {
            guard.release(runId);
        }
        assertThat(guard.tryAcquire("ws_default", "evalrun_after_release").acquired()).isTrue();
        guard.release("evalrun_after_release");

        // Idempotency-Key deduplication across 10 concurrent callers creates only 1 run.
        AtomicInteger creations = new AtomicInteger();
        try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            List<Callable<String>> idemTasks = new ArrayList<>();
            for (int i = 0; i < 10; i++) {
                idemTasks.add(() -> guard.executeIdempotent(
                        "ws_default",
                        "idem-key-001",
                        () -> "evalrun_fixed",
                        () -> {
                            creations.incrementAndGet();
                            return "evalrun_fixed";
                        },
                        existingId -> existingId
                ));
            }
            for (Future<String> f : executor.invokeAll(idemTasks)) {
                assertThat(f.get()).isEqualTo("evalrun_fixed");
            }
        }
        assertThat(creations.get()).isEqualTo(1);
    }

    @Test
    void kafkaProjectionConsumerEnforcesStrictIdempotencyOnRedelivery() {
        OutboxRepository outboxRepo = mock(OutboxRepository.class);
        Neo4jGraphRepository neo4jRepo = mock(Neo4jGraphRepository.class);
        ArtifexCacheService cache = mock(ArtifexCacheService.class);
        ArtifexProperties props = defaultProps(12, 4);

        KafkaProjectionConsumer consumer = new KafkaProjectionConsumer(
                outboxRepo, neo4jRepo, cache, props, new ObjectMapper(), new SimpleMeterRegistry()
        );

        OutboxEventRecord event = new OutboxEventRecord(
                "evt_idem_1",
                "ws_default",
                "job.published",
                "job",
                "job_123",
                Map.of("job_id", "job_123", "job_version_id", "jobv_123"),
                0,
                1,
                Instant.now()
        );

        when(outboxRepo.isAlreadyConsumed("artifex-graph-projector", "evt_idem_1"))
                .thenReturn(false, true, true);
        when(outboxRepo.loadPublishedJobProjection("ws_default", "jobv_123"))
                .thenReturn(Optional.of(Map.of("job_id", "job_123")));
        when(outboxRepo.tryMarkConsumed("artifex-graph-projector", "evt_idem_1", "job.published"))
                .thenReturn(true);

        // Redeliver the exact same event_id 3 times
        assertThat(consumer.processEvent(event)).isTrue();
        assertThat(consumer.processEvent(event)).isFalse();
        assertThat(consumer.processEvent(event)).isFalse();

        // Neo4j write and cache eviction executed strictly ONCE
        verify(neo4jRepo, times(1)).replaceJobProjectionsBatch(any());
        verify(cache, times(1)).evictJobCaches("ws_default", "job_123");
    }

    @Test
    void outboxRelayRoutesGraphAndRetrievalTopicsCorrectly() {
        OutboxRepository repo = mock(OutboxRepository.class);
        @SuppressWarnings("unchecked")
        ObjectProvider<org.springframework.kafka.core.KafkaTemplate<String, String>> kt = mock(ObjectProvider.class);
        OutboxRelayScheduler relay = new OutboxRelayScheduler(
                repo, kt, defaultProps(12, 4), new ObjectMapper(), new SimpleMeterRegistry()
        );
        assertThat(relay.resolveTopic("job.published")).isEqualTo("artifex.graph.events");
        assertThat(relay.resolveTopic("skill.merged")).isEqualTo("artifex.graph.events");
        assertThat(relay.resolveTopic("job.retrieval.updated")).isEqualTo("artifex.retrieval.events");
    }
}
