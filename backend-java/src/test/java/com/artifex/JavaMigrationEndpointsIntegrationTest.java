package com.artifex;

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
 * End-to-end integration tests against real MySQL 8.4 covering all P0 & P1
 * newly migrated Java endpoints:
 * - data-sources CRUD + archive/unarchive/delete
 * - fields / skills / jobs write lifecycle + evidence-quality + quality-reasons
 * - imports get/clear/rerun/retry-failed
 * - evaluation datasets create + failures + acceptance run detail
 * - matches unarchive
 * - graphs neighbors / facets / skill hub / freshness / snapshots CRUD & export ETag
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
class JavaMigrationEndpointsIntegrationTest {

    @Autowired
    private TestRestTemplate restTemplate;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Test
    void dataSourcesFullCrudAndLifecycle() {
        String ws = "ws_ds_it_" + UUID.randomUUID().toString().substring(0, 8);
        try {
            // Create
            ResponseEntity<Map<String, Object>> created = exchange(
                    "/api/v1/data-sources",
                    HttpMethod.POST,
                    ws,
                    Map.of(
                            "name", "Boss Test Source",
                            "source_type", "recruitment_site",
                            "base_url", "https://example.com/jobs",
                            "trust_level", "high",
                            "allowed_domains", List.of("example.com"),
                            "crawl_enabled", true,
                            "crawl_interval_seconds", 3600,
                            "endpoints", List.of(Map.of(
                                    "name", "Main Feed",
                                    "url", "https://example.com/jobs/list",
                                    "endpoint_type", "auto",
                                    "fetch_mode", "auto",
                                    "priority", 10,
                                    "enabled", true
                            ))
                    )
            );
            assertThat(created.getStatusCode()).isEqualTo(HttpStatus.CREATED);
            Map<String, Object> ds = dataMap(created);
            String sourceId = (String) ds.get("source_id");
            assertThat(sourceId).startsWith("src_");
            assertThat((List<?>) ds.get("endpoints")).hasSize(1);

            // List
            ResponseEntity<Map<String, Object>> listed = exchange("/api/v1/data-sources?page=1&page_size=20", HttpMethod.GET, ws, null);
            assertThat(listed.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(((Number) dataMap(listed).get("total")).longValue()).isEqualTo(1L);

            // Update
            ResponseEntity<Map<String, Object>> updated = exchange(
                    "/api/v1/data-sources/" + sourceId,
                    HttpMethod.PUT,
                    ws,
                    Map.of(
                            "name", "Boss Test Source Updated",
                            "source_type", "recruitment_site",
                            "trust_level", "medium",
                            "allowed_domains", List.of("example.com"),
                            "crawl_enabled", false,
                            "crawl_interval_seconds", 7200,
                            "endpoints", List.of()
                    )
            );
            assertThat(updated.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(updated).get("name")).isEqualTo("Boss Test Source Updated");

            // Archive -> Unarchive -> Conflict on second unarchive
            ResponseEntity<Map<String, Object>> archived = exchange("/api/v1/data-sources/" + sourceId + "/archive", HttpMethod.POST, ws, null);
            assertThat(archived.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(archived).get("status")).isEqualTo("archived");

            ResponseEntity<Map<String, Object>> unarchived = exchange("/api/v1/data-sources/" + sourceId + "/unarchive", HttpMethod.POST, ws, null);
            assertThat(unarchived.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(unarchived).get("status")).isEqualTo("active");

            ResponseEntity<Map<String, Object>> conflict = exchange("/api/v1/data-sources/" + sourceId + "/unarchive", HttpMethod.POST, ws, null);
            assertThat(conflict.getStatusCode()).isEqualTo(HttpStatus.CONFLICT);

            // Delete
            ResponseEntity<Void> deleted = restTemplate.exchange(
                    "/api/v1/data-sources/" + sourceId,
                    HttpMethod.DELETE,
                    new HttpEntity<>(headers(ws)),
                    Void.class
            );
            assertThat(deleted.getStatusCode()).isEqualTo(HttpStatus.NO_CONTENT);
        } finally {
            jdbcTemplate.update("DELETE FROM data_source_endpoints WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM data_sources WHERE workspace_id = ?", ws);
        }
    }

    @Test
    void catalogWritesAndGraphExplorationAndSnapshotsEndToEnd() {
        String ws = "ws_cat_it_" + UUID.randomUUID().toString().substring(0, 8);
        String fieldCode = "ai_platform_" + UUID.randomUUID().toString().substring(0, 4);
        try {
            // 1. Field CRUD + archive/unarchive
            ResponseEntity<Map<String, Object>> createField = exchange(
                    "/api/v1/fields",
                    HttpMethod.POST,
                    ws,
                    Map.of("code", fieldCode, "display_name", "AI 平台工程", "description", "平台与推理")
            );
            assertThat(createField.getStatusCode()).isEqualTo(HttpStatus.CREATED);

            ResponseEntity<Map<String, Object>> patchField = exchange(
                    "/api/v1/fields/" + fieldCode,
                    HttpMethod.PATCH,
                    ws,
                    Map.of("display_name", "AI 平台与基础设施")
            );
            assertThat(patchField.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(patchField).get("display_name")).isEqualTo("AI 平台与基础设施");

            assertThat(exchange("/api/v1/fields/" + fieldCode + "/archive", HttpMethod.POST, ws, null).getStatusCode())
                    .isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/fields/" + fieldCode + "/unarchive", HttpMethod.POST, ws, null).getStatusCode())
                    .isEqualTo(HttpStatus.OK);

            // 2. Skill create + conflict + archive/unarchive
            ResponseEntity<Map<String, Object>> s1 = exchange(
                    "/api/v1/skills",
                    HttpMethod.POST,
                    ws,
                    Map.of("skill_name", "Java 21", "category", "software_development", "aliases", List.of("JDK 21"))
            );
            assertThat(s1.getStatusCode()).isEqualTo(HttpStatus.CREATED);
            String skill1 = (String) dataMap(s1).get("skill_id");

            ResponseEntity<Map<String, Object>> s2 = exchange(
                    "/api/v1/skills",
                    HttpMethod.POST,
                    ws,
                    Map.of("skill_name", "Kafka", "category", "infrastructure_network", "aliases", List.of("Apache Kafka"))
            );
            assertThat(s2.getStatusCode()).isEqualTo(HttpStatus.CREATED);
            String skill2 = (String) dataMap(s2).get("skill_id");

            ResponseEntity<Map<String, Object>> dupSkill = exchange(
                    "/api/v1/skills",
                    HttpMethod.POST,
                    ws,
                    Map.of("skill_name", "JDK 21", "category", "software_development")
            );
            assertThat(dupSkill.getStatusCode()).isEqualTo(HttpStatus.CONFLICT);

            assertThat(exchange("/api/v1/skills/" + skill2 + "/archive", HttpMethod.POST, ws, null).getStatusCode())
                    .isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/skills/" + skill2 + "/unarchive", HttpMethod.POST, ws, null).getStatusCode())
                    .isEqualTo(HttpStatus.OK);

            // 3. Job create + patch note + archive/unarchive + evidence-quality + quality-reasons
            ResponseEntity<Map<String, Object>> createJob = exchange(
                    "/api/v1/jobs",
                    HttpMethod.POST,
                    ws,
                    Map.of(
                            "job_name", "高级后端架构师",
                            "field", fieldCode,
                            "level", "senior",
                            "definition", "负责高并发业务中台与 CDC 架构设计",
                            "note", "初始备注",
                            "required_skills", List.of(Map.of("skill_id", skill1, "weight", 0.9, "confidence", 0.95)),
                            "preferred_skills", List.of(Map.of("skill_id", skill2, "weight", 0.7, "confidence", 0.9)),
                            "core_responsibilities", List.of("设计 Canal + Kafka 实时聚合链路"),
                            "application_scenarios", List.of("多租户知识图谱平台")
                    )
            );
            assertThat(createJob.getStatusCode()).isEqualTo(HttpStatus.CREATED);
            String jobId = (String) dataMap(createJob).get("job_id");
            assertThat((String) dataMap(createJob).get("job_number")).startsWith("JOB-");

            ResponseEntity<Map<String, Object>> patchJob = exchange(
                    "/api/v1/jobs/" + jobId,
                    HttpMethod.PATCH,
                    ws,
                    Map.of("note", "已更新备注")
            );
            assertThat(patchJob.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(patchJob).get("note")).isEqualTo("已更新备注");

            ResponseEntity<Map<String, Object>> evQuality = exchange("/api/v1/jobs/" + jobId + "/evidence-quality", HttpMethod.GET, ws, null);
            assertThat(evQuality.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(evQuality).get("report_mode")).isEqualTo("server_audit");

            ResponseEntity<Map<String, Object>> qReasons = exchange("/api/v1/jobs/" + jobId + "/quality-reasons", HttpMethod.GET, ws, null);
            assertThat(qReasons.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(qReasons).get("available")).isEqualTo(false);

            assertThat(exchange("/api/v1/jobs/" + jobId + "/archive", HttpMethod.POST, ws, null).getStatusCode())
                    .isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/jobs/" + jobId + "/unarchive", HttpMethod.POST, ws, null).getStatusCode())
                    .isEqualTo(HttpStatus.OK);

            // 4. Graphs: neighbors, facets, skill hub, freshness, snapshots CRUD + export ETag 304
            ResponseEntity<Map<String, Object>> neighbors = exchange(
                    "/api/v1/graphs/nodes/job:" + jobId + "/neighbors?hops=1&limit=20",
                    HttpMethod.GET,
                    ws,
                    null
            );
            assertThat(neighbors.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat((List<?>) dataMap(neighbors).get("nodes")).hasSizeGreaterThanOrEqualTo(3);

            ResponseEntity<Map<String, Object>> facets = exchange("/api/v1/graphs/facets", HttpMethod.GET, ws, null);
            assertThat(facets.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat((List<?>) dataMap(facets).get("node_kind")).isNotEmpty();
            assertThat((List<?>) dataMap(facets).get("rel_type")).isNotEmpty();

            ResponseEntity<Map<String, Object>> skillHub = exchange(
                    "/api/v1/graphs/skills/" + skill1 + "?include_evidence=true",
                    HttpMethod.GET,
                    ws,
                    null
            );
            assertThat(skillHub.getStatusCode()).isEqualTo(HttpStatus.OK);
            @SuppressWarnings("unchecked")
            Map<String, Object> demand = (Map<String, Object>) dataMap(skillHub).get("demand");
            assertThat(((Number) demand.get("job_count")).longValue()).isEqualTo(1L);

            ResponseEntity<Map<String, Object>> freshness = exchange("/api/v1/graphs/freshness?include_failures=true", HttpMethod.GET, ws, null);
            assertThat(freshness.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(freshness)).containsKeys("overall", "synced_count", "pending_count", "failed_count");

            ResponseEntity<Map<String, Object>> snapCreate = exchange(
                    "/api/v1/graphs/snapshots",
                    HttpMethod.POST,
                    ws,
                    Map.of("rebuild", false, "label", "it-snapshot")
            );
            assertThat(snapCreate.getStatusCode()).isEqualTo(HttpStatus.CREATED);
            String snapshotId = (String) dataMap(snapCreate).get("snapshot_id");

            ResponseEntity<Map<String, Object>> snapList = exchange("/api/v1/graphs/snapshots?label_contains=it-snap", HttpMethod.GET, ws, null);
            assertThat(snapList.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(((Number) dataMap(snapList).get("total")).longValue()).isEqualTo(1L);

            ResponseEntity<Map<String, Object>> snapDetail = exchange("/api/v1/graphs/snapshots/" + snapshotId, HttpMethod.GET, ws, null);
            assertThat(snapDetail.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(snapDetail.getHeaders().getETag()).isNotNull();

            ResponseEntity<Map<String, Object>> snapExport = exchange(
                    "/api/v1/graphs/snapshots/" + snapshotId + "/export?part=nodes&limit=10",
                    HttpMethod.GET,
                    ws,
                    null
            );
            assertThat(snapExport.getStatusCode()).isEqualTo(HttpStatus.OK);
            String exportEtag = snapExport.getHeaders().getETag();
            assertThat(exportEtag).isNotNull();

            HttpHeaders conditionalHeaders = headers(ws);
            conditionalHeaders.setIfNoneMatch(exportEtag);
            ResponseEntity<Void> notModified = restTemplate.exchange(
                    "/api/v1/graphs/snapshots/" + snapshotId + "/export?part=nodes&limit=10",
                    HttpMethod.GET,
                    new HttpEntity<>(conditionalHeaders),
                    Void.class
            );
            assertThat(notModified.getStatusCode()).isEqualTo(HttpStatus.NOT_MODIFIED);

            ResponseEntity<Void> snapDelete = restTemplate.exchange(
                    "/api/v1/graphs/snapshots/" + snapshotId,
                    HttpMethod.DELETE,
                    new HttpEntity<>(headers(ws)),
                    Void.class
            );
            assertThat(snapDelete.getStatusCode()).isEqualTo(HttpStatus.NO_CONTENT);
        } finally {
            jdbcTemplate.update("DELETE FROM audit_logs WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM graph_snapshots WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM job_skill_evidences WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM job_version_skills WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM job_responsibilities WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM job_scenarios WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM job_versions WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM jobs WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM skill_aliases WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM skills WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM occupation_fields WHERE workspace_id = ?", ws);
        }
    }

    @Test
    void importsEvaluationAndMatchesP0GapEndpointsWorkEndToEnd() {
        String ws = "ws_p0_it_" + UUID.randomUUID().toString().substring(0, 8);
        try {
            // Seed a data source for import task
            ResponseEntity<Map<String, Object>> dsResp = exchange(
                    "/api/v1/data-sources",
                    HttpMethod.POST,
                    ws,
                    Map.of("name", "Import Source", "source_type", "manual_upload")
            );
            String sourceId = (String) dataMap(dsResp).get("source_id");

            // Create import task -> getTask -> cancel -> rerun -> retry-failed -> clear
            ResponseEntity<Map<String, Object>> createdImport = exchange(
                    "/api/v1/imports/job-postings",
                    HttpMethod.POST,
                    ws,
                    Map.of(
                            "source_id", sourceId,
                            "items", List.of(Map.of(
                                    "external_id", "ext_001",
                                    "company", "Artifex",
                                    "raw_jd", "Java 21 Senior Engineer\nBuild high throughput services"
                            ))
                    )
            );
            assertThat(createdImport.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
            String taskId = (String) dataMap(createdImport).get("task_id");

            ResponseEntity<Map<String, Object>> getTask = exchange("/api/v1/imports/" + taskId, HttpMethod.GET, ws, null);
            assertThat(getTask.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(getTask).get("task_type")).isEqualTo("import_job_postings");

            // Cancel makes task cancelled & items failed so both rerun & retry-failed work
            assertThat(exchange("/api/v1/imports/" + taskId + "/cancel", HttpMethod.POST, ws, null).getStatusCode())
                    .isEqualTo(HttpStatus.OK);

            ResponseEntity<Map<String, Object>> rerun = exchange("/api/v1/imports/" + taskId + "/rerun", HttpMethod.POST, ws, null);
            assertThat(rerun.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
            assertThat(dataMap(rerun).get("accepted_count")).isEqualTo(1);

            ResponseEntity<Map<String, Object>> retryFailed = exchange("/api/v1/imports/" + taskId + "/retry-failed", HttpMethod.POST, ws, null);
            assertThat(retryFailed.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
            assertThat(dataMap(retryFailed).get("accepted_count")).isEqualTo(1);

            ResponseEntity<Map<String, Object>> cleared = exchange("/api/v1/imports", HttpMethod.DELETE, ws, null);
            assertThat(cleared.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(((Number) dataMap(cleared).get("deleted_count")).intValue()).isEqualTo(3);

            // Evaluation dataset create + run + failures
            ResponseEntity<Map<String, Object>> createDs = exchange(
                    "/api/v1/evaluation/datasets",
                    HttpMethod.POST,
                    ws,
                    Map.of(
                            "dataset_name", "jd-gold-it",
                            "evaluation_type", "jd_extraction",
                            "dataset_version", "v1",
                            "prediction_model_version", "qwen3.5",
                            "cases", List.of(Map.of(
                                    "case_id", "case_001",
                                    "input_summary", "Senior Java Engineer",
                                    "expected", Map.of("level", "senior"),
                                    "actual", Map.of("level", "senior")
                            ))
                    )
            );
            assertThat(createDs.getStatusCode()).isEqualTo(HttpStatus.CREATED);
            String evalDatasetId = (String) dataMap(createDs).get("dataset_id");

            // Duplicate dataset returns 409
            ResponseEntity<Map<String, Object>> dupDs = exchange(
                    "/api/v1/evaluation/datasets",
                    HttpMethod.POST,
                    ws,
                    Map.of(
                            "dataset_name", "jd-gold-it",
                            "evaluation_type", "jd_extraction",
                            "dataset_version", "v1",
                            "prediction_model_version", "qwen3.5",
                            "cases", List.of(Map.of(
                                    "case_id", "case_001",
                                    "input_summary", "Senior Java Engineer",
                                    "expected", Map.of("level", "senior"),
                                    "actual", Map.of("level", "senior")
                            ))
                    )
            );
            assertThat(dupDs.getStatusCode()).isEqualTo(HttpStatus.CONFLICT);

            ResponseEntity<Map<String, Object>> evalRun = exchange(
                    "/api/v1/evaluation/runs",
                    HttpMethod.POST,
                    ws,
                    Map.of("dataset_id", evalDatasetId)
            );
            assertThat(evalRun.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
            String evalRunId = (String) dataMap(evalRun).get("run_id");

            ResponseEntity<Map<String, Object>> failures = exchange(
                    "/api/v1/evaluation/runs/" + evalRunId + "/failures",
                    HttpMethod.GET,
                    ws,
                    null
            );
            assertThat(failures.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(((Number) dataMap(failures).get("total")).longValue()).isEqualTo(0L);

            // Cancel eval run to release permit
            assertThat(exchange("/api/v1/evaluation/runs/" + evalRunId + "/cancel", HttpMethod.POST, ws, null).getStatusCode())
                    .isEqualTo(HttpStatus.OK);

            // Seed acceptance run and verify detail endpoint
            String accRunId = "acc_" + UUID.randomUUID().toString().replace("-", "");
            jdbcTemplate.update(
                    """
                    INSERT INTO evaluation_acceptance_runs (
                        run_id, workspace_id, phase, status, concurrency, is_sampled,
                        total_cases, completed_cases, failed_cases, progress,
                        profile_scenario, dataset_id, dataset_version, taxonomy_sha256,
                        run_dir, primary_metric, metric_policy_version, metrics, thresholds,
                        prediction_sha256, llm_profile, attempt_count, created_at, updated_at
                    ) VALUES (?, ?, 'jd', 'succeeded', 4, 0, 10, 10, 0, CAST('{}' AS JSON),
                              'default', 'ds1', 'v1', 'abc', '/tmp', 'accuracy', 'v1',
                              CAST('{"accuracy":0.95}' AS JSON), CAST('{"accuracy":0.90}' AS JSON),
                              CAST('{}' AS JSON), CAST('{}' AS JSON), 1, NOW(), NOW())
                    """,
                    accRunId,
                    ws
            );
            ResponseEntity<Map<String, Object>> accDetail = exchange(
                    "/api/v1/evaluation/acceptance/runs/" + accRunId,
                    HttpMethod.GET,
                    ws,
                    null
            );
            assertThat(accDetail.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(accDetail).get("phase")).isEqualTo("jd");

            // Match archive & unarchive
            String matchId = "match_" + UUID.randomUUID().toString().replace("-", "");
            jdbcTemplate.update(
                    """
                    INSERT INTO match_results (
                        match_id, workspace_id, target_job_id, job_version_id,
                        candidate_name, overall_score, status, created_at, updated_at
                    ) VALUES (?, ?, 'job_x', 'jobv_x', 'Alice', 0.85, 'succeeded', NOW(), NOW())
                    """,
                    matchId,
                    ws
            );
            ResponseEntity<Map<String, Object>> mArch = exchange("/api/v1/matches/" + matchId + "/archive", HttpMethod.POST, ws, null);
            assertThat(mArch.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(mArch).get("status")).isEqualTo("archived");

            ResponseEntity<Map<String, Object>> mUnarch = exchange("/api/v1/matches/" + matchId + "/unarchive", HttpMethod.POST, ws, null);
            assertThat(mUnarch.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(mUnarch).get("status")).isEqualTo("active");
        } finally {
            jdbcTemplate.update("DELETE FROM match_results WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM evaluation_acceptance_runs WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM evaluation_failures WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM evaluation_runs WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM evaluation_cases WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM evaluation_datasets WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM import_task_items WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM import_tasks WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM raw_job_postings WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM data_source_endpoints WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM data_sources WHERE workspace_id = ?", ws);
        }
    }

    private HttpHeaders headers(String workspaceId) {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        headers.set("X-Workspace-ID", workspaceId);
        return headers;
    }

    private ResponseEntity<Map<String, Object>> exchange(
            String path,
            HttpMethod method,
            String workspaceId,
            Object body
    ) {
        HttpEntity<Object> entity = body == null
                ? new HttpEntity<>(headers(workspaceId))
                : new HttpEntity<>(body, headers(workspaceId));
        return restTemplate.exchange(path, method, entity, new ParameterizedTypeReference<>() {});
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> dataMap(ResponseEntity<Map<String, Object>> resp) {
        assertThat(resp.getBody()).isNotNull();
        assertThat(resp.getBody().get("success")).isEqualTo(true);
        return (Map<String, Object>) resp.getBody().get("data");
    }
}
