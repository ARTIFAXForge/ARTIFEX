package com.artifex;

import com.artifex.outbox.OutboxDomainEventConsumer;
import com.artifex.outbox.OutboxEventRecord;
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

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * End-to-end integration test against real MySQL 8.4 (InnoDB + ROW Binlog):
 * - Verifies MySQL health + binlog_format=ROW + Outbox health status
 * - Verifies MyBatis-Plus multi-tenant isolation on MySQL
 * - Verifies all migrated API endpoints and unified /api/v1/admin/outbox/* endpoints
 * - Verifies Outbox consumer idempotency, DLQ replay, projection drift detection & self-healing
 */
@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "artifex.redis.enabled=false",
                "artifex.kafka.enabled=false",
                "artifex.neo4j.enabled=false"
        }
)
class MysqlCanalCdcIntegrationTest {

    @Autowired
    private TestRestTemplate restTemplate;

    @Autowired
    private OutboxRepository outboxRepository;

    @Autowired
    private OutboxDomainEventConsumer domainEventConsumer;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Test
    void healthJavaEndpointReportsMysqlRowBinlogOutboxAndVirtualThreads() {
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

        @SuppressWarnings("unchecked")
        Map<String, Object> deps = (Map<String, Object>) data.get("dependencies");
        assertThat(deps).containsKey("mysql").containsKey("outbox").doesNotContainKey("postgres");
        @SuppressWarnings("unchecked")
        Map<String, Object> mysql = (Map<String, Object>) deps.get("mysql");
        assertThat(mysql.get("status")).isEqualTo("ok");
        assertThat(mysql.get("binlog_format")).isEqualTo("ROW");
        @SuppressWarnings("unchecked")
        Map<String, Object> outbox = (Map<String, Object>) deps.get("outbox");
        assertThat(outbox.get("mode")).isEqualTo("canal_outbox_router");
    }

    @Test
    void migratedReadEndpointsEnforceMysqlTenantIsolation() {
        ResponseEntity<Map<String, Object>> defaultFields = get("/api/v1/fields?page=1&page_size=20", "ws_default");
        assertThat(defaultFields.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(defaultFields.getBody()).isNotNull();
        assertThat(defaultFields.getBody().get("success")).isEqualTo(true);

        ResponseEntity<Map<String, Object>> otherFields = get("/api/v1/fields?page=1&page_size=20", "ws_isolated_tenant_test");
        assertThat(otherFields.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> otherData = (Map<String, Object>) otherFields.getBody().get("data");
        assertThat(((Number) otherData.get("total")).longValue()).isEqualTo(0L);
        assertThat((List<?>) otherData.get("items")).isEmpty();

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
                "/api/v1/admin/outbox/status",
                "/api/v1/admin/outbox/topics",
                "/api/v1/admin/outbox/dlq"
        )) {
            ResponseEntity<Map<String, Object>> resp = get(path, "ws_default");
            assertThat(resp.getStatusCode()).as("GET " + path).isEqualTo(HttpStatus.OK);
            assertThat(resp.getBody()).isNotNull();
            assertThat(resp.getBody().get("success")).as("success on " + path).isEqualTo(true);
            assertThat(resp.getBody().get("meta")).isNotNull();
        }
    }

    @Test
    void outboxProjectionIdempotencyDlqReplayAndFaultRecoveryEndToEnd() {
        // 1. Seeded ws_bench read check
        ResponseEntity<Map<String, Object>> jobDetail = get("/api/v1/jobs/job_bench_0001", "ws_bench");
        assertThat(jobDetail.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> jobData = (Map<String, Object>) jobDetail.getBody().get("data");
        assertThat(jobData.get("job_id")).isEqualTo("job_bench_0001");
        assertThat((List<?>) jobData.get("required_skills")).hasSize(5);
        assertThat((List<?>) jobData.get("preferred_skills")).hasSize(3);

        // 2. Reconcile ws_bench baseline into materialized projection tables
        ResponseEntity<Map<String, Object>> reconcileInit = post(
                "/api/v1/admin/outbox/reconcile",
                "ws_bench",
                Map.of("workspace_id", "ws_bench", "sync_neo4j", false),
                null
        );
        assertThat(reconcileInit.getStatusCode()).isEqualTo(HttpStatus.OK);

        // Dashboard summary reads directly from outbox_projection!
        ResponseEntity<Map<String, Object>> dashResp = get("/api/v1/dashboard/summary", "ws_bench");
        assertThat(dashResp.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> dashData = (Map<String, Object>) dashResp.getBody().get("data");
        assertThat(dashData.get("aggregation_source")).isEqualTo("outbox_projection");
        assertThat(((Number) dashData.get("published_jobs")).longValue()).isEqualTo(500L);

        // 3. Process an Outbox catalog event 3x -> strictly idempotent via consumed_events
        String tag = UUID.randomUUID().toString().substring(0, 8);
        String eventId = "evt_it_" + tag;
        OutboxEventRecord catalogEvent = new OutboxEventRecord(
                eventId,
                "ws_bench",
                "artifex.events.catalog",
                "job.updated",
                "job",
                "job_bench_0001",
                Map.of("job_id", "job_bench_0001"),
                0,
                Instant.now()
        );
        assertThat(domainEventConsumer.processEvent(catalogEvent, "artifex.events.catalog")).isTrue();
        assertThat(domainEventConsumer.processEvent(catalogEvent, "artifex.events.catalog")).isFalse();
        assertThat(domainEventConsumer.processEvent(catalogEvent, "artifex.events.catalog")).isFalse();

        // 4. Simulate DLQ capture + replay via /api/v1/admin/outbox/dlq/replay
        String dlqEventId = "evt_dlq_it_" + tag;
        OutboxEventRecord dlqEvent = new OutboxEventRecord(
                dlqEventId,
                "ws_bench",
                "artifex.events.catalog",
                "skill.updated",
                "skill",
                "skill_bench_0001",
                Map.of("skill_id", "skill_bench_0001"),
                3,
                Instant.now()
        );
        String dlqId = outboxRepository.recordDlq(
                dlqEvent,
                "artifex.events.DLQ",
                "Simulated transient disconnect"
        );
        ResponseEntity<Map<String, Object>> replayResp = post(
                "/api/v1/admin/outbox/dlq/replay",
                "ws_bench",
                Map.of("dlq_ids", List.of(dlqId), "direct_execute", true),
                null
        );
        assertThat(replayResp.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> replayData = (Map<String, Object>) replayResp.getBody().get("data");
        assertThat(((Number) replayData.get("replayed")).intValue()).isEqualTo(1);

        // 5. Fault Recovery Test: intentionally corrupt agg_workspace_summary, then reconcile
        jdbcTemplate.update("UPDATE agg_workspace_summary SET published_jobs = 123 WHERE workspace_id = 'ws_bench'");
        ResponseEntity<Map<String, Object>> healResp = post(
                "/api/v1/admin/outbox/reconcile",
                "ws_bench",
                Map.of("workspace_id", "ws_bench", "sync_neo4j", false),
                null
        );
        assertThat(healResp.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> healData = (Map<String, Object>) healResp.getBody().get("data");
        assertThat(healData.get("drift_detected")).isEqualTo(true);
        @SuppressWarnings("unchecked")
        Map<String, Object> afterMap = (Map<String, Object>) healData.get("after");
        assertThat(((Number) afterMap.get("published_jobs")).longValue()).isEqualTo(500L);

        // 6. Evaluation run concurrency + Idempotency-Key + Matching on MySQL
        String idemKey = "it-mysql-idem-" + UUID.randomUUID();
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
        assertThat(post("/api/v1/evaluation/runs/" + runId1 + "/cancel", "ws_bench", Map.of(), null).getStatusCode())
                .isEqualTo(HttpStatus.OK);

        ResponseEntity<Map<String, Object>> matchCreate = post(
                "/api/v1/matches",
                "ws_bench",
                Map.of(
                        "target_job_id", "job_bench_0001",
                        "candidate_name", "MySQL Integration Candidate",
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
        jdbcTemplate.update("DELETE FROM outbox_events WHERE aggregate_id IN (?, ?)", runId1, matchId);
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
