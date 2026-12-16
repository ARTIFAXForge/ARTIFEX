package com.artifex.domain.evaluation;

import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.artifex.common.context.WorkspaceContext;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicReference;

@Service
public class EvaluationService {

    private final JdbcTemplate jdbcTemplate;
    private final EvaluationConcurrencyGuard concurrencyGuard;
    private final ObjectMapper objectMapper;

    public EvaluationService(
            JdbcTemplate jdbcTemplate,
            EvaluationConcurrencyGuard concurrencyGuard,
            ObjectMapper objectMapper
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.concurrencyGuard = concurrencyGuard;
        this.objectMapper = objectMapper;
    }

    public record CreateRunRequest(
            String datasetId,
            String evaluationType,
            String modelVersion,
            Map<String, Object> thresholds,
            String notes
    ) {}

    public PageResult<Map<String, Object>> listDatasets(int page, int pageSize, String datasetType) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        StringBuilder where = new StringBuilder(" WHERE workspace_id = ? ");
        List<Object> params = new ArrayList<>();
        params.add(workspaceId);
        if (datasetType != null && !datasetType.isBlank()) {
            where.append(" AND evaluation_type = ? ");
            params.add(datasetType);
        }
        Long total = jdbcTemplate.queryForObject("SELECT COUNT(*) FROM evaluation_datasets " + where, Long.class, params.toArray());
        long safeTotal = total == null ? 0L : total;
        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT dataset_id, dataset_name, evaluation_type, dataset_version,
                       prediction_model_version, description, sample_count, status, created_at
                FROM evaluation_datasets
                """ + where + " ORDER BY created_at DESC, dataset_id ASC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );
        return PageResult.of(rows, page, pageSize, safeTotal);
    }

    public Map<String, Object> createRun(CreateRunRequest request, String idempotencyKey) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        if (request == null || request.datasetId() == null || request.datasetId().isBlank()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "dataset_id 不能为空");
        }

        AtomicReference<String> createdRunIdRef = new AtomicReference<>();
        return concurrencyGuard.executeIdempotent(
                workspaceId,
                idempotencyKey,
                createdRunIdRef::get,
                () -> {
                    List<Map<String, Object>> datasets = jdbcTemplate.queryForList(
                            """
                            SELECT dataset_id, evaluation_type, prediction_model_version, sample_count, status
                            FROM evaluation_datasets
                            WHERE workspace_id = ? AND dataset_id = ?
                            """,
                            workspaceId,
                            request.datasetId()
                    );
                    if (datasets.isEmpty()) {
                        throw new ApiException(HttpStatus.NOT_FOUND, "EVALUATION_DATASET_NOT_FOUND", "评测数据集不存在");
                    }
                    Map<String, Object> ds = datasets.getFirst();
                    if (!"ready".equals(ds.get("status"))) {
                        throw new ApiException(HttpStatus.CONFLICT, "EVALUATION_DATASET_ARCHIVED", "评测数据集已归档");
                    }

                    String runId = "evalrun_" + UUID.randomUUID().toString().replace("-", "");
                    EvaluationConcurrencyGuard.PermitStatus permit = concurrencyGuard.tryAcquire(workspaceId, runId);
                    if (!permit.acquired()) {
                        throw new ApiException(
                                HttpStatus.TOO_MANY_REQUESTS,
                                "EVALUATION_CONCURRENCY_LIMITED",
                                permit.reason(),
                                null,
                                Map.of("Retry-After", "5")
                        );
                    }

                    String evalType = (request.evaluationType() != null && !request.evaluationType().isBlank())
                            ? request.evaluationType()
                            : (String) ds.get("evaluation_type");
                    String modelVersion = (request.modelVersion() != null && !request.modelVersion().isBlank())
                            ? request.modelVersion()
                            : (String) ds.get("prediction_model_version");
                    int sampleCount = ((Number) ds.get("sample_count")).intValue();

                    try {
                        jdbcTemplate.update(
                                """
                                INSERT INTO evaluation_runs (
                                    run_id, workspace_id, dataset_id, evaluation_type, model_version,
                                    status, metrics, thresholds, primary_metric, metric_policy_version,
                                    sample_count, notes, started_at, created_at
                                ) VALUES (?, ?, ?, ?, ?, 'running', '{}'::jsonb, CAST(? AS jsonb), 'f1', 'v1', ?, ?, NOW(), NOW())
                                """,
                                runId,
                                workspaceId,
                                request.datasetId(),
                                evalType,
                                modelVersion,
                                toJson(request.thresholds() == null ? Map.of() : request.thresholds()),
                                sampleCount,
                                request.notes()
                        );
                    } catch (Exception ex) {
                        concurrencyGuard.release(runId);
                        throw ex;
                    }

                    createdRunIdRef.set(runId);
                    Map<String, Object> resp = new LinkedHashMap<>();
                    resp.put("run_id", runId);
                    resp.put("dataset_id", request.datasetId());
                    resp.put("evaluation_type", evalType);
                    resp.put("model_version", modelVersion);
                    resp.put("status", "running");
                    resp.put("sample_count", sampleCount);
                    resp.put("idempotent_replay", false);
                    resp.put("concurrency", concurrencyGuard.snapshot(workspaceId));
                    return resp;
                },
                existingRunId -> {
                    Map<String, Object> existing = new LinkedHashMap<>(getRun(existingRunId));
                    existing.put("idempotent_replay", true);
                    return existing;
                }
        );
    }

    public Map<String, Object> getRun(String runId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT run_id, evaluation_type, dataset_id, model_version, status,
                       metrics::text AS metrics, thresholds::text AS thresholds,
                       primary_metric, metric_policy_version, sample_count, passed,
                       error_message, started_at, finished_at, created_at
                FROM evaluation_runs
                WHERE workspace_id = ? AND run_id = ?
                """,
                workspaceId,
                runId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "EVALUATION_RUN_NOT_FOUND", "评测任务不存在");
        }
        Map<String, Object> row = new LinkedHashMap<>(rows.getFirst());
        row.put("failed_cases_url", "/api/v1/evaluation/runs/" + runId + "/failures");
        return row;
    }

    public Map<String, Object> cancelRun(String runId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        int updated = jdbcTemplate.update(
                """
                UPDATE evaluation_runs
                SET status = 'failed',
                    error_message = 'Cancelled by user request',
                    finished_at = NOW()
                WHERE workspace_id = ?
                  AND run_id = ?
                  AND status IN ('pending', 'running')
                """,
                workspaceId,
                runId
        );
        if (updated == 0) {
            Integer exists = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM evaluation_runs WHERE workspace_id = ? AND run_id = ?",
                    Integer.class,
                    workspaceId,
                    runId
            );
            if (exists == null || exists == 0) {
                throw new ApiException(HttpStatus.NOT_FOUND, "EVALUATION_RUN_NOT_FOUND", "评测任务不存在");
            }
            throw new ApiException(HttpStatus.CONFLICT, "EVALUATION_RUN_NOT_CANCELLABLE", "评测任务已结束，无法取消");
        }
        concurrencyGuard.release(runId);
        return Map.of(
                "run_id", runId,
                "status", "failed",
                "cancelled", true,
                "concurrency", concurrencyGuard.snapshot(workspaceId)
        );
    }

    public PageResult<Map<String, Object>> listAcceptanceRuns(int page, int pageSize) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Long total = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM evaluation_acceptance_runs WHERE workspace_id = ?",
                Long.class,
                workspaceId
        );
        long safeTotal = total == null ? 0L : total;
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT run_id, phase, status, concurrency, sample_limit,
                       total_cases, completed_cases, failed_cases, passed,
                       started_at, finished_at, created_at
                FROM evaluation_acceptance_runs
                WHERE workspace_id = ?
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                workspaceId,
                pageSize,
                (page - 1) * pageSize
        );
        return PageResult.of(rows, page, pageSize, safeTotal);
    }

    public Map<String, Object> concurrencySnapshot() {
        return concurrencyGuard.snapshot(WorkspaceContext.requireWorkspaceId());
    }

    private String toJson(Object obj) {
        try {
            return objectMapper.writeValueAsString(obj);
        } catch (Exception ex) {
            return "{}";
        }
    }
}
