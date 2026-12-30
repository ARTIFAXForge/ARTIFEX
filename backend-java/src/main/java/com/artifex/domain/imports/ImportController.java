package com.artifex.domain.imports;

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
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/imports")
public class ImportController {

    private final ImportService importService;
    private final PythonBackendProxyClient pythonProxyClient;

    public ImportController(
            ImportService importService,
            PythonBackendProxyClient pythonProxyClient
    ) {
        this.importService = importService;
        this.pythonProxyClient = pythonProxyClient;
    }

    public record BatchCancelRequest(List<String> taskIds) {}

    @GetMapping
    public ApiEnvelope<PageResult<Map<String, Object>>> listTasks(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String status,
            @RequestParam(name = "source_id", required = false) String sourceId
    ) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_READ);
        return ApiEnvelope.ok(importService.listTasks(page, pageSize, status, sourceId));
    }

    @DeleteMapping
    public ApiEnvelope<Map<String, Object>> clearTaskHistory() {
        return ApiEnvelope.ok(importService.clearTaskHistory());
    }

    @GetMapping("/{taskId}")
    public ApiEnvelope<Map<String, Object>> getTask(@PathVariable String taskId) {
        return ApiEnvelope.ok(importService.getTask(taskId));
    }

    @PostMapping("/job-postings")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createImportTask(
            @RequestBody ImportService.CreateImportRequest request
    ) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        return ResponseEntity.status(HttpStatus.ACCEPTED)
                .body(ApiEnvelope.ok(importService.createImportTask(request)));
    }

    @PostMapping("/{taskId}/cancel")
    public ApiEnvelope<Map<String, Object>> cancelTask(@PathVariable String taskId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        return ApiEnvelope.ok(importService.cancelTask(taskId));
    }

    @PostMapping("/cancel")
    public ApiEnvelope<Map<String, Object>> cancelTasks(@RequestBody BatchCancelRequest request) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        return ApiEnvelope.ok(importService.cancelTasksBatch(request == null ? List.of() : request.taskIds()));
    }

    @GetMapping("/{taskId}/items")
    public ApiEnvelope<PageResult<Map<String, Object>>> listItems(
            @PathVariable String taskId,
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String status
    ) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_READ);
        return ApiEnvelope.ok(importService.listTaskItems(taskId, page, pageSize, status));
    }

    @PostMapping("/{taskId}/rerun")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> rerunTask(@PathVariable String taskId) {
        return ResponseEntity.status(HttpStatus.ACCEPTED)
                .body(ApiEnvelope.ok(importService.rerunTask(taskId)));
    }

    @PostMapping("/{taskId}/retry-failed")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> retryFailedTask(@PathVariable String taskId) {
        return ResponseEntity.status(HttpStatus.ACCEPTED)
                .body(ApiEnvelope.ok(importService.retryFailedTask(taskId)));
    }

    @PostMapping("/{taskId}/review")
    public ResponseEntity<String> reviewDiscoveryImportTask(
            @PathVariable String taskId,
            @RequestBody Map<String, Object> body,
            HttpServletRequest request
    ) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        return pythonProxyClient.forwardPost("/api/v1/imports/" + taskId + "/review", body, request);
    }
}
