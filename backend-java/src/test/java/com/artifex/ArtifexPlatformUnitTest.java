package com.artifex;

import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import com.artifex.domain.evaluation.EvaluationConcurrencyGuard;
import com.artifex.domain.graphs.Neo4jGraphRepository;
import com.artifex.domain.imports.ImportStateMachine;
import com.artifex.outbox.OutboxDomainEventConsumer;
import com.artifex.outbox.OutboxEventRecord;
import com.artifex.outbox.OutboxRepository;
import com.artifex.outbox.WorkspaceProjectionRepository;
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
                new ArtifexProperties.KafkaProperties(
                        false,
                        "artifex.events.catalog",
                        "artifex.events.tasks",
                        "artifex.events.matching",
                        "artifex.events.audit",
                        "artifex.events.DLQ",
                        "artifex-java-event-consumer",
                        3
                ),
                new ArtifexProperties.OutboxProperties(100, 30, 5),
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

        assertThat(acquired.get()).isEqualTo(4);
        assertThat(rejected.get()).isEqualTo(46);

        for (String runId : acquiredRunIds) {
            guard.release(runId);
        }
        assertThat(guard.tryAcquire("ws_default", "evalrun_after_release").acquired()).isTrue();
        guard.release("evalrun_after_release");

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
    void outboxConsumerEnforcesStrictIdempotencyAndProjectionsOnRedelivery() {
        OutboxRepository outboxRepo = mock(OutboxRepository.class);
        WorkspaceProjectionRepository projectionRepo = mock(WorkspaceProjectionRepository.class);
        Neo4jGraphRepository neo4jRepo = mock(Neo4jGraphRepository.class);
        ArtifexCacheService cache = mock(ArtifexCacheService.class);
        ArtifexProperties props = defaultProps(12, 4);

        when(neo4jRepo.isAvailable()).thenReturn(true);
        when(outboxRepo.tryMarkConsumed(
                eq("artifex-java-event-consumer"),
                eq("evt_job_123"),
                eq("artifex.events.catalog"),
                eq("job.created")
        )).thenReturn(true, false, false);
        when(projectionRepo.loadPublishedJobProjectionByJobId("ws_default", "job_123"))
                .thenReturn(Optional.of(Map.of("job_id", "job_123")));

        OutboxDomainEventConsumer consumer = new OutboxDomainEventConsumer(
                outboxRepo, projectionRepo, neo4jRepo, cache, props, new ObjectMapper(), new SimpleMeterRegistry()
        );

        OutboxEventRecord event = new OutboxEventRecord(
                "evt_job_123",
                "ws_default",
                "artifex.events.catalog",
                "job.created",
                "job",
                "job_123",
                Map.of("job_id", "job_123"),
                0,
                Instant.now()
        );

        assertThat(consumer.processEvent(event, "artifex.events.catalog")).isTrue();
        assertThat(consumer.processEvent(event, "artifex.events.catalog")).isFalse();
        assertThat(consumer.processEvent(event, "artifex.events.catalog")).isFalse();

        verify(outboxRepo, times(1)).markProcessed("evt_job_123");
        verify(projectionRepo, times(1)).reconcileWorkspace("ws_default");
        verify(neo4jRepo, times(1)).replaceJobProjectionsBatch(any());
        verify(cache, times(1)).evictJobCaches("ws_default", "job_123");
    }

    @Test
    void outboxConsumerDeletesNeo4jProjectionOnJobDeletionAndEvictsMatchCache() {
        OutboxRepository outboxRepo = mock(OutboxRepository.class);
        WorkspaceProjectionRepository projectionRepo = mock(WorkspaceProjectionRepository.class);
        Neo4jGraphRepository neo4jRepo = mock(Neo4jGraphRepository.class);
        ArtifexCacheService cache = mock(ArtifexCacheService.class);
        ArtifexProperties props = defaultProps(12, 4);

        when(neo4jRepo.isAvailable()).thenReturn(true);
        when(outboxRepo.tryMarkConsumed(any(), any(), any(), any())).thenReturn(true);

        OutboxDomainEventConsumer consumer = new OutboxDomainEventConsumer(
                outboxRepo, projectionRepo, neo4jRepo, cache, props, new ObjectMapper(), new SimpleMeterRegistry()
        );

        OutboxEventRecord jobDeleted = new OutboxEventRecord(
                "evt_del_1", "ws_default", "artifex.events.catalog", "job.deleted", "job", "job_9", Map.of(), 0, Instant.now()
        );
        assertThat(consumer.processEvent(jobDeleted, "artifex.events.catalog")).isTrue();
        verify(neo4jRepo, times(1)).deleteJobProjection("ws_default", "job_9", null);
        verify(cache, times(1)).evictJobCaches("ws_default", "job_9");

        OutboxEventRecord matchCreated = new OutboxEventRecord(
                "evt_match_1", "ws_default", "artifex.events.matching", "match.created", "match", "m_1", Map.of(), 0, Instant.now()
        );
        assertThat(consumer.processEvent(matchCreated, "artifex.events.matching")).isTrue();
        verify(cache, times(1)).evictByPrefix("artifex:ws_default:match:");
    }
}
