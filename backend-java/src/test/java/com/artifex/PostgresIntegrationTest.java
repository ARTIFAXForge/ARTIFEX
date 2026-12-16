package com.artifex;

import com.artifex.outbox.DlqHandler;
import com.artifex.outbox.OutboxRepository;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "artifex.redis.enabled=false",
                "artifex.kafka.enabled=false",
                "artifex.neo4j.enabled=false",
                "artifex.outbox.relay-enabled=false"
        }
)
class PostgresIntegrationTest {

    @Autowired
    private TestRestTemplate restTemplate;

    @Autowired
    private OutboxRepository outboxRepository;

    @Autowired
    private DlqHandler dlqHandler;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Test
    void healthJavaEndpointReportsPostgresOkAndVirtualThreads() {
        ResponseEntity<Map<String, Object>> resp = restTemplate.exchange(
                "/api/v1/health/java",
                HttpMethod.GET,
                HttpEntity.EMPTY,
                new ParameterizedTypeReference<>() {}
        );
        assertThat(resp.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(resp.getBody()).isNotNull();
        assertThat(resp.getBody().get("success")).isEqualTo(true);

        @SuppressWarnings("unchecked")
        Map<String, Object> data = (Map<String, Object>) resp.getBody().get("data");
        assertThat(data.get("status")).isEqualTo("ok");
        @SuppressWarnings("unchecked")
        Map<String, Object> runtime = (Map<String, Object>) data.get("runtime");
        assertThat(runtime.get("virtual_threads")).isEqualTo(true);
    }

    @Test
    void migratedReadEndpointsReturnOpenApiEnvelopeAndEnforceWorkspaceIsolation() {
        // Default workspace has 31 seeded occupation_fields in local artifex DB
        ResponseEntity<Map<String, Object>> defaultFields = get("/api/v1/fields?page=1&page_size=20", "ws_default");
        assertThat(defaultFields.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(defaultFields.getBody()).isNotNull();
        assertThat(defaultFields.getBody().get("success")).isEqualTo(true);

        // A different tenant workspace must see 0 rows from ws_default (MyBatis-Plus TenantLineInnerInterceptor)
        ResponseEntity<Map<String, Object>> otherFields = get("/api/v1/fields?page=1&page_size=20", "ws_isolated_tenant_test");
        assertThat(otherFields.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> otherData = (Map<String, Object>) otherFields.getBody().get("data");
        assertThat(((Number) otherData.get("total")).longValue()).isEqualTo(0L);
        assertThat((List<?>) otherData.get("items")).isEmpty();

        // Verify all remaining migrated read endpoints return 200 OK with ARTIFEX envelope
        for (String path : List.of(
                "/api/v1/jobs?page=1&page_size=10",
                "/api/v1/skills?page=1&page_size=10",
                "/api/v1/graphs/dashboard",
                "/api/v1/graphs/nodes?page=1&page_size=10",
                "/api/v1/dashboard/summary",
                "/api/v1/dashboard/quality-summary",
                "/api/v1/dashboard/evaluation-summary",
                "/api/v1/panorama/overview",
                "/api/v1/panorama/jobs?page=1&page_size=10",
                "/api/v1/panorama/skills?page=1&page_size=10",
                "/api/v1/audit-logs?page=1&page_size=10",
                "/api/v1/imports?page=1&page_size=10",
                "/api/v1/evaluation/datasets?page=1&page_size=10",
                "/api/v1/evaluation/concurrency",
                "/api/v1/matches?page=1&page_size=10",
                "/api/v1/admin/dlq"
        )) {
            ResponseEntity<Map<String, Object>> resp = get(path, "ws_default");
            assertThat(resp.getStatusCode()).as("GET " + path).isEqualTo(HttpStatus.OK);
            assertThat(resp.getBody()).isNotNull();
            assertThat(resp.getBody().get("success")).as("success on " + path).isEqualTo(true);
            assertThat(resp.getBody().get("meta")).isNotNull();
        }
    }

    @Test
    void phase1To3EndToEndJobsOutboxIdempotencyEvaluationAndMatching() {
        // Phase 1: Job detail, versions, and job graph on seeded ws_bench
        ResponseEntity<Map<String, Object>> jobDetail = get("/api/v1/jobs/job_bench_0001", "ws_bench");
        assertThat(jobDetail.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> jobData = (Map<String, Object>) jobDetail.getBody().get("data");
        assertThat(jobData.get("job_id")).isEqualTo("job_bench_0001");
        assertThat((List<?>) jobData.get("required_skills")).hasSize(5);
        assertThat((List<?>) jobData.get("preferred_skills")).hasSize(3);

        ResponseEntity<Map<String, Object>> jobVersions = get("/api/v1/jobs/job_bench_0001/versions", "ws_bench");
        assertThat(jobVersions.getStatusCode()).isEqualTo(HttpStatus.OK);

        ResponseEntity<Map<String, Object>> jobGraph = get("/api/v1/graphs/jobs/job_bench_0001", "ws_bench");
        assertThat(jobGraph.getStatusCode()).isEqualTo(HttpStatus.OK);

        // Phase 2: Real PostgreSQL consumed_events strict idempotency + DLQ record/replay
        String eventId = "evt_it_" + UUID.randomUUID().toString().replace("-", "");
        assertThat(outboxRepository.tryMarkConsumed("artifex-graph-projector", eventId, "job.published")).isTrue();
        assertThat(outboxRepository.tryMarkConsumed("artifex-graph-projector", eventId, "job.published")).isFalse();
        assertThat(outboxRepository.tryMarkConsumed("artifex-graph-projector", eventId, "job.published")).isFalse();

        String dlqEventId = "evt_dlq_" + UUID.randomUUID().toString().replace("-", "");
        String dlqPayload = """
                {"event_id":"%s","workspace_id":"ws_bench","event_type":"job.published","aggregate_type":"job","aggregate_id":"job_bench_0001","payload":{"job_id":"job_bench_0001","job_version_id":"jobv_bench_0001"},"retry_count":3,"attempt_count":4,"created_at":"2026-12-16T00:00:00Z"}
                """.formatted(dlqEventId);
        String dlqId = dlqHandler.recordDeadLetter(
                "artifex.graph.events",
                "artifex.graph.events.DLQ",
                "job_bench_0001",
                dlqPayload,
                new RuntimeException("Simulated Neo4j outage")
        );
        ResponseEntity<Map<String, Object>> replayResp = post(
                "/api/v1/admin/dlq/replay",
                "ws_bench",
                Map.of("dlq_ids", List.of(dlqId), "direct_execute", true),
                null
        );
        assertThat(replayResp.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> replayData = (Map<String, Object>) replayResp.getBody().get("data");
        assertThat(((Number) replayData.get("replayed")).intValue()).isEqualTo(1);

        // Phase 3: Evaluation run creation + Idempotency-Key deduplication + cancel release
        String idemKey = "it-idem-" + UUID.randomUUID();
        Map<String, Object> evalReq = Map.of(
                "dataset_id", "ds_bench_001",
                "evaluation_type", "jd_parsing",
                "model_version", "bench-model-v1"
        );
        ResponseEntity<Map<String, Object>> eval1 = post("/api/v1/evaluation/runs", "ws_bench", evalReq, idemKey);
        assertThat(eval1.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
        @SuppressWarnings("unchecked")
        String runId1 = (String) ((Map<String, Object>) eval1.getBody().get("data")).get("run_id");

        ResponseEntity<Map<String, Object>> eval2 = post("/api/v1/evaluation/runs", "ws_bench", evalReq, idemKey);
        assertThat(eval2.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> eval2Data = (Map<String, Object>) eval2.getBody().get("data");
        assertThat(eval2Data.get("run_id")).isEqualTo(runId1);
        assertThat(eval2Data.get("idempotent_replay")).isEqualTo(true);

        ResponseEntity<Map<String, Object>> evalCancel = post("/api/v1/evaluation/runs/" + runId1 + "/cancel", "ws_bench", Map.of(), null);
        assertThat(evalCancel.getStatusCode()).isEqualTo(HttpStatus.OK);

        // Phase 3: Matching orchestration + persistence + archive
        ResponseEntity<Map<String, Object>> matchCreate = post(
                "/api/v1/matches",
                "ws_bench",
                Map.of(
                        "target_job_id", "job_bench_0001",
                        "candidate_name", "Integration Candidate",
                        "candidate_skills", List.of(
                                Map.of("skill_name", "Skill-21"),
                                Map.of("skill_name", "Skill-34")
                        )
                ),
                null
        );
        assertThat(matchCreate.getStatusCode()).isEqualTo(HttpStatus.CREATED);
        @SuppressWarnings("unchecked")
        String matchId = (String) ((Map<String, Object>) matchCreate.getBody().get("data")).get("match_id");
        assertThat(get("/api/v1/matches/" + matchId, "ws_bench").getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(post("/api/v1/matches/" + matchId + "/archive", "ws_bench", Map.of(), null).getStatusCode()).isEqualTo(HttpStatus.OK);

        // Clean up test rows
        jdbcTemplate.update("DELETE FROM match_results WHERE match_id = ?", matchId);
        jdbcTemplate.update("DELETE FROM evaluation_runs WHERE run_id = ?", runId1);
        jdbcTemplate.update("DELETE FROM outbox_dlq_events WHERE dlq_id = ?", dlqId);
        jdbcTemplate.update("DELETE FROM consumed_events WHERE event_id IN (?, ?)", eventId, dlqEventId);
    }

    private ResponseEntity<Map<String, Object>> get(String uri, String workspaceId) {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Workspace-ID", workspaceId);
        return restTemplate.exchange(
                uri,
                HttpMethod.GET,
                new HttpEntity<>(headers),
                new ParameterizedTypeReference<>() {}
        );
    }

    private ResponseEntity<Map<String, Object>> post(
            String uri,
            String workspaceId,
            Map<String, Object> body,
            String idempotencyKey
    ) {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Workspace-ID", workspaceId);
        headers.setContentType(MediaType.APPLICATION_JSON);
        if (idempotencyKey != null) {
            headers.set("Idempotency-Key", idempotencyKey);
        }
        return restTemplate.exchange(
                uri,
                HttpMethod.POST,
                new HttpEntity<>(body, headers),
                new ParameterizedTypeReference<>() {}
        );
    }
}
