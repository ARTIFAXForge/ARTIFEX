package com.artifex;

import com.artifex.cdc.CanalBinlogMessage;
import com.artifex.cdc.CdcCheckpointRepository;
import com.artifex.cdc.IncrementalAggregationRepository;
import com.artifex.cdc.IncrementalAggregationService;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import com.artifex.domain.evaluation.EvaluationConcurrencyGuard;
import com.artifex.domain.graphs.Neo4jGraphRepository;
import com.artifex.domain.imports.ImportStateMachine;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.ObjectProvider;

import java.math.BigDecimal;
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
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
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
                        "artifex-java-event-consumer"
                ),
                new ArtifexProperties.CdcProperties(true, "artifex", 200, 3, false),
                new ArtifexProperties.OutboxProperties(false, 500, 100, 30, 5),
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
    void canalIncrementalAggregationEnforcesStrictIdempotencyOnRedelivery() {
        CdcCheckpointRepository checkpointRepo = mock(CdcCheckpointRepository.class);
        IncrementalAggregationRepository aggRepo = mock(IncrementalAggregationRepository.class);
        Neo4jGraphRepository neo4jRepo = mock(Neo4jGraphRepository.class);
        ArtifexCacheService cache = mock(ArtifexCacheService.class);
        ArtifexProperties props = defaultProps(12, 4);

        when(neo4jRepo.isAvailable()).thenReturn(true);
        when(checkpointRepo.tryMarkConsumed(
                eq("artifex-java-event-consumer"),
                anyString(),
                eq("jobs"),
                eq("INSERT"),
                eq("mysql-bin.000001"),
                eq(4096L),
                any()
        )).thenReturn(true, false, false);
        when(checkpointRepo.loadPublishedJobProjectionByJobId("ws_default", "job_123"))
                .thenReturn(Optional.of(Map.of("job_id", "job_123")));

        IncrementalAggregationService service = new IncrementalAggregationService(
                checkpointRepo, aggRepo, neo4jRepo, cache, props, new SimpleMeterRegistry()
        );

        CanalBinlogMessage msg = new CanalBinlogMessage(
                101L,
                "artifex",
                "jobs",
                "INSERT",
                1735290000000L,
                1735290000050L,
                false,
                List.of("job_id"),
                List.of(Map.of(
                        "job_id", "job_123",
                        "workspace_id", "ws_default",
                        "field", "backend_engineering",
                        "level", "senior",
                        "status", "published"
                )),
                null,
                "mysql-bin.000001",
                4096L,
                "uuid:101"
        );

        // Redeliver the exact same Canal binlog message 3 times
        var r1 = service.processMessage(msg, "artifex.canal.binlog", 0, 10L);
        var r2 = service.processMessage(msg, "artifex.canal.binlog", 0, 10L);
        var r3 = service.processMessage(msg, "artifex.canal.binlog", 0, 10L);

        assertThat(r1.appliedRows()).isEqualTo(1);
        assertThat(r2.appliedRows()).isEqualTo(0);
        assertThat(r2.skippedDuplicates()).isEqualTo(1);
        assertThat(r3.skippedDuplicates()).isEqualTo(1);

        // Delta applied and Neo4j projection synced strictly ONCE
        verify(aggRepo, times(1)).applyWorkspaceSummaryDelta(
                "ws_default", 1, 1, 0, 0, 0, "mysql-bin.000001", 4096L
        );
        verify(aggRepo, times(1)).applyFieldJobStatsDelta(
                "ws_default", "backend_engineering", "senior", 1, 1
        );
        verify(neo4jRepo, times(1)).replaceJobProjectionsBatch(any());
        verify(cache, times(1)).evictJobCaches("ws_default", "job_123");
    }

    @Test
    void canalJobUpdateAndSkillWeightDeltaComputedAccurately() {
        CdcCheckpointRepository checkpointRepo = mock(CdcCheckpointRepository.class);
        IncrementalAggregationRepository aggRepo = mock(IncrementalAggregationRepository.class);
        Neo4jGraphRepository neo4jRepo = mock(Neo4jGraphRepository.class);
        ArtifexCacheService cache = mock(ArtifexCacheService.class);
        ArtifexProperties props = defaultProps(12, 4);

        when(checkpointRepo.tryMarkConsumed(anyString(), anyString(), anyString(), anyString(), any(), any(), any()))
                .thenReturn(true);
        when(aggRepo.loadSkillMeta("ws_default", "skill_java"))
                .thenReturn(Optional.of(Map.of("name", "Java 21", "category", "software_development")));

        IncrementalAggregationService service = new IncrementalAggregationService(
                checkpointRepo, aggRepo, neo4jRepo, cache, props, new SimpleMeterRegistry()
        );

        // Job status transition draft -> published and field change
        CanalBinlogMessage jobUpdate = new CanalBinlogMessage(
                102L, "artifex", "jobs", "UPDATE", 1735290001000L, 1735290001010L, false,
                List.of("job_id"),
                List.of(Map.of("job_id", "job_200", "workspace_id", "ws_default", "field", "ai_ml_engineering", "level", "senior", "status", "published")),
                List.of(Map.of("field", "backend_engineering", "status", "draft")),
                "mysql-bin.000001", 8192L, "uuid:102"
        );
        service.processMessage(jobUpdate, "artifex.canal.binlog", 0, 11L);

        verify(aggRepo).applyWorkspaceSummaryDelta("ws_default", 1, 0, 0, 0, 0, "mysql-bin.000001", 8192L);
        verify(aggRepo).applyFieldJobStatsDelta("ws_default", "backend_engineering", "senior", 0, -1);
        verify(aggRepo).applyFieldJobStatsDelta("ws_default", "ai_ml_engineering", "senior", 1, 1);

        // Skill edge weight update 0.6000 -> 0.8500 => delta +0.2500
        CanalBinlogMessage skillUpdate = new CanalBinlogMessage(
                103L, "artifex", "job_version_skills", "UPDATE", 1735290002000L, 1735290002010L, false,
                List.of("job_version_skill_id"),
                List.of(Map.of("job_version_skill_id", "jvs_1", "workspace_id", "ws_default", "job_version_id", "jobv_200", "skill_id", "skill_java", "weight", "0.8500")),
                List.of(Map.of("weight", "0.6000")),
                "mysql-bin.000001", 9000L, "uuid:103"
        );
        service.processMessage(skillUpdate, "artifex.canal.binlog", 0, 12L);

        verify(aggRepo).applySkillDemandDelta(
                eq("ws_default"), eq("skill_java"), eq("Java 21"), eq("software_development"),
                eq(0L), eq(new BigDecimal("0.2500")), eq(0L)
        );
        verify(checkpointRepo, times(2)).upsertCheckpoint(
                anyString(), anyString(), anyInt(), anyLong(), any(), any(), any(), any(), eq(1)
        );
    }
}
