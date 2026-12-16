package com.artifex.domain.evaluation;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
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

    public EvaluationController(EvaluationService evaluationService) {
        this.evaluationService = evaluationService;
    }

    @GetMapping("/datasets")
    public ApiEnvelope<PageResult<Map<String, Object>>> listDatasets(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(name = "dataset_type", required = false) String datasetType
    ) {
        return ApiEnvelope.ok(evaluationService.listDatasets(page, pageSize, datasetType));
    }

    @PostMapping("/runs")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createRun(
            @RequestBody EvaluationService.CreateRunRequest request,
            @RequestHeader(name = "Idempotency-Key", required = false) String idempotencyKey
    ) {
        Map<String, Object> result = evaluationService.createRun(request, idempotencyKey);
        HttpStatus status = Boolean.TRUE.equals(result.get("idempotent_replay"))
                ? HttpStatus.OK
                : HttpStatus.ACCEPTED;
        return ResponseEntity.status(status).body(ApiEnvelope.ok(result));
    }

    @GetMapping("/runs/{runId}")
    public ApiEnvelope<Map<String, Object>> getRun(@PathVariable String runId) {
        return ApiEnvelope.ok(evaluationService.getRun(runId));
    }

    @PostMapping("/runs/{runId}/cancel")
    public ApiEnvelope<Map<String, Object>> cancelRun(@PathVariable String runId) {
        return ApiEnvelope.ok(evaluationService.cancelRun(runId));
    }

    @GetMapping("/acceptance/runs")
    public ApiEnvelope<PageResult<Map<String, Object>>> listAcceptanceRuns(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize
    ) {
        return ApiEnvelope.ok(evaluationService.listAcceptanceRuns(page, pageSize));
    }

    @GetMapping("/concurrency")
    public ApiEnvelope<Map<String, Object>> concurrency() {
        return ApiEnvelope.ok(evaluationService.concurrencySnapshot());
    }
}
