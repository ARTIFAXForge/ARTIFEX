package com.artifex;

import com.artifex.cdc.CanalBinlogMessage;
import com.artifex.cdc.CdcCheckpointRepository;
import com.artifex.cdc.CdcDlqHandler;
import com.artifex.cdc.IncrementalAggregationService;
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

/**
 * End-to-end integration test against real MySQL 8.4 (InnoDB + ROW Binlog):
 * - Verifies MySQL health + binlog_format=ROW
 * - Verifies MyBatis-Plus multi-tenant isolation on MySQL
 * - Verifies all migrated API endpoints (zero Outbox dependency)
 * - Verifies Canal FlatMessage CDC -> Incremental Aggregation -> Checkpoint ->
 *   Strict Idempotency -> DLQ Replay -> Drift Injection & Reconcile Fault Recovery
 */
@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "artifex.redis.enabled=false",
                "artifex.kafka.enabled=false",
                "artifex.cdc.target-database=artifex",
                "artifex.neo4j.enabled=false"
        }
)
class MysqlCanalCdcIntegrationTest {

    @Autowired
    private TestRestTemplate restTemplate;

    @Autowired
    private CdcCheckpointRepository checkpointRepository;

    @Autowired
    private IncrementalAggregationService aggregationService;

    @Autowired
    private CdcDlqHandler dlqHandler;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Test
    void healthJavaEndpointReportsMysqlRowBinlogAndVirtualThreads() {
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
        assertThat(deps).containsKey("mysql").containsKey("cdc").doesNotContainKey("postgres");
        @SuppressWarnings("unchecked")
        Map<String, Object> mysql = (Map<String, Object>) deps.get("mysql");
        assertThat(mysql.get("status")).isEqualTo("ok");
        assertThat(mysql.get("binlog_format")).isEqualTo("ROW");
    }

    @Test
    void migratedReadEndpointsEnforceMysqlTenantIsolationWithoutOutbox() {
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
                "/api/v1/admin/cdc/status",
                "/api/v1/admin/cdc/dlq"
        )) {
            ResponseEntity<Map<String, Object>> resp = get(path, "ws_default");
            assertThat(resp.getStatusCode()).as("GET " + path).isEqualTo(HttpStatus.OK);
            assertThat(resp.getBody()).isNotNull();
            assertThat(resp.getBody().get("success")).as("success on " + path).isEqualTo(true);
            assertThat(resp.getBody().get("meta")).isNotNull();
        }
    }

    @Test
    void canalCdcIncrementalAggregationIdempotencyDlqReplayAndFaultRecoveryEndToEnd() {
        // 1. Seeded ws_bench read check
        ResponseEntity<Map<String, Object>> jobDetail = get("/api/v1/jobs/job_bench_0001", "ws_bench");
        assertThat(jobDetail.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> jobData = (Map<String, Object>) jobDetail.getBody().get("data");
        assertThat(jobData.get("job_id")).isEqualTo("job_bench_0001");
        assertThat((List<?>) jobData.get("required_skills")).hasSize(5);
        assertThat((List<?>) jobData.get("preferred_skills")).hasSize(3);

        // 2. Reconcile ws_bench baseline into incremental aggregation tables
        ResponseEntity<Map<String, Object>> reconcileInit = post(
                "/api/v1/admin/cdc/reconcile",
                "ws_bench",
                Map.of("workspace_id", "ws_bench", "sync_neo4j", false),
                null
        );
        assertThat(reconcileInit.getStatusCode()).isEqualTo(HttpStatus.OK);

        // Dashboard summary must now read directly from canal_incremental_agg!
        ResponseEntity<Map<String, Object>> dashResp = get("/api/v1/dashboard/summary", "ws_bench");
        assertThat(dashResp.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> dashData = (Map<String, Object>) dashResp.getBody().get("data");
        assertThat(dashData.get("aggregation_source")).isEqualTo("canal_incremental_agg");
        assertThat(((Number) dashData.get("published_jobs")).longValue()).isEqualTo(500L);

        // 3. Apply a Canal FlatMessage INSERT incrementally + verify strict 3x redelivery idempotency
        long binlogPos = 900000L + (System.nanoTime() % 100000L);
        String testJobId = "job_cdc_it_" + UUID.randomUUID().toString().substring(0, 8);
        CanalBinlogMessage canalInsert = new CanalBinlogMessage(
                9001L,
                "artifex",
                "jobs",
                "INSERT",
                System.currentTimeMillis(),
                System.currentTimeMillis(),
                false,
                List.of("job_id"),
                List.of(Map.of(
                        "job_id", testJobId,
                        "workspace_id", "ws_bench",
                        "field", "bench_field_01",
                        "level", "senior",
                        "status", "published"
                )),
                null,
                "mysql-bin.000001",
                binlogPos,
                "gtid:it:" + binlogPos
        );

        var r1 = aggregationService.processMessage(canalInsert, "artifex.canal.binlog", 0, 500L);
        var r2 = aggregationService.processMessage(canalInsert, "artifex.canal.binlog", 0, 500L);
        var r3 = aggregationService.processMessage(canalInsert, "artifex.canal.binlog", 0, 500L);
        assertThat(r1.appliedRows()).isEqualTo(1);
        assertThat(r2.appliedRows()).isEqualTo(0);
        assertThat(r2.skippedDuplicates()).isEqualTo(1);
        assertThat(r3.skippedDuplicates()).isEqualTo(1);

        // Verify incremental counter incremented strictly once (500 -> 501)
        Long pubAfterInsert = jdbcTemplate.queryForObject(
                "SELECT published_jobs FROM agg_workspace_summary WHERE workspace_id = 'ws_bench'",
                Long.class
        );
        assertThat(pubAfterInsert).isEqualTo(501L);

        // 4. Simulate DLQ capture on downstream outage + replay via /api/v1/admin/cdc/dlq/replay
        long dlqPos = binlogPos + 128L;
        String dlqPayload = """
                {"id":9002,"database":"artifex","table":"jobs","type":"DELETE","es":1735290000000,"ts":1735290000010,"isDdl":false,"pkNames":["job_id"],"data":[{"job_id":"%s","workspace_id":"ws_bench","field":"bench_field_01","level":"senior","status":"published"}],"logfileName":"mysql-bin.000001","logfileOffset":%d}
                """.formatted(testJobId, dlqPos);
        String dlqId = dlqHandler.recordDeadLetter(
                "artifex.canal.binlog",
                "artifex.canal.binlog.DLQ",
                testJobId,
                dlqPayload,
                new RuntimeException("Simulated Neo4j transient disconnect")
        );
        ResponseEntity<Map<String, Object>> replayResp = post(
                "/api/v1/admin/cdc/dlq/replay",
                "ws_bench",
                Map.of("dlq_ids", List.of(dlqId), "direct_execute", true),
                null
        );
        assertThat(replayResp.getStatusCode()).isEqualTo(HttpStatus.OK);
        @SuppressWarnings("unchecked")
        Map<String, Object> replayData = (Map<String, Object>) replayResp.getBody().get("data");
        assertThat(((Number) replayData.get("replayed")).intValue()).isEqualTo(1);

        // After replaying DELETE, counter returns cleanly to 500
        Long pubAfterDelete = jdbcTemplate.queryForObject(
                "SELECT published_jobs FROM agg_workspace_summary WHERE workspace_id = 'ws_bench'",
                Long.class
        );
        assertThat(pubAfterDelete).isEqualTo(500L);

        // 5. Fault Recovery Test: intentionally corrupt agg_workspace_summary to simulate missed crash delta,
        //    then call /api/v1/admin/cdc/reconcile to prove drift detection & exact self-healing!
        jdbcTemplate.update("UPDATE agg_workspace_summary SET published_jobs = 123 WHERE workspace_id = 'ws_bench'");
        ResponseEntity<Map<String, Object>> healResp = post(
                "/api/v1/admin/cdc/reconcile",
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
        jdbcTemplate.update("DELETE FROM cdc_dlq_events WHERE dlq_id = ?", dlqId);
        jdbcTemplate.update("DELETE FROM cdc_consumed_events WHERE event_id IN (?, ?)",
                r1.lastEventId(), "cdc:artifex|jobs|DELETE|mysql-bin.000001:" + dlqPos + "|" + testJobId + "|0");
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
