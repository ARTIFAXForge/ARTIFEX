package com.artifex.domain.evaluation;

import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
import com.artifex.common.client.PythonBackendProxyClient;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/evaluation")
public class EvaluationController {

    private final EvaluationService evaluationService;
    private final PythonBackendProxyClient pythonProxyClient;

    public EvaluationController(
            EvaluationService evaluationService,
            PythonBackendProxyClient pythonProxyClient
    ) {
        this.evaluationService = evaluationService;
        this.pythonProxyClient = pythonProxyClient;
    }

    @PostMapping("/datasets")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createDataset(
            @RequestBody EvaluationService.CreateDatasetRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(ApiEnvelope.ok(evaluationService.createDataset(request)));
    }

    @GetMapping("/datasets")
    public ApiEnvelope<PageResult<Map<String, Object>>> listDatasets(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(name = "dataset_type", required = false) String datasetType
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        return ApiEnvelope.ok(evaluationService.listDatasets(page, pageSize, datasetType));
    }

    @PostMapping("/runs")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createRun(
            @RequestBody EvaluationService.CreateRunRequest request,
            @RequestHeader(name = "Idempotency-Key", required = false) String idempotencyKey
    ) {
        WorkspacePermissions.require(WorkspacePermissions.ANALYSIS_RUN);
        Map<String, Object> result = evaluationService.createRun(request, idempotencyKey);
        HttpStatus status = Boolean.TRUE.equals(result.get("idempotent_replay"))
                ? HttpStatus.OK
                : HttpStatus.ACCEPTED;
        return ResponseEntity.status(status).body(ApiEnvelope.ok(result));
    }

    @GetMapping("/runs/{runId}")
    public ApiEnvelope<Map<String, Object>> getRun(@PathVariable String runId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        return ApiEnvelope.ok(evaluationService.getRun(runId));
    }

    @GetMapping("/runs/{runId}/failures")
    public ApiEnvelope<PageResult<Map<String, Object>>> listFailures(
            @PathVariable String runId,
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize
    ) {
        return ApiEnvelope.ok(evaluationService.listFailures(runId, page, pageSize));
    }

    @PostMapping("/runs/{runId}/cancel")
    public ApiEnvelope<Map<String, Object>> cancelRun(@PathVariable String runId) {
        WorkspacePermissions.require(WorkspacePermissions.ANALYSIS_RUN);
        return ApiEnvelope.ok(evaluationService.cancelRun(runId));
    }

    @GetMapping("/acceptance/capabilities")
    public ResponseEntity<String> getAcceptanceCapabilities(HttpServletRequest request) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        return pythonProxyClient.forwardGet("/api/v1/evaluation/acceptance/capabilities", request);
    }

    @PostMapping("/acceptance/runs")
    public ResponseEntity<String> createAcceptanceRun(
            @RequestBody Map<String, Object> body,
            HttpServletRequest request
    ) {
        WorkspacePermissions.require(WorkspacePermissions.ANALYSIS_RUN);
        return pythonProxyClient.forwardPost("/api/v1/evaluation/acceptance/runs", body, request);
    }

    @GetMapping("/acceptance/runs")
    public ApiEnvelope<PageResult<Map<String, Object>>> listAcceptanceRuns(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String phase
    ) {
        return ApiEnvelope.ok(evaluationService.listAcceptanceRuns(page, pageSize, phase));
    }

    @GetMapping("/acceptance/runs/{runId}")
    public ApiEnvelope<Map<String, Object>> getAcceptanceRun(@PathVariable String runId) {
        return ApiEnvelope.ok(evaluationService.getAcceptanceRunDetail(runId));
    }

    @GetMapping("/concurrency")
    public ApiEnvelope<Map<String, Object>> concurrency() {
        return ApiEnvelope.ok(evaluationService.concurrencySnapshot());
    }
}
