package com.artifex.domain.imports;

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

    public ImportController(ImportService importService) {
        this.importService = importService;
    }

    public record BatchCancelRequest(List<String> taskIds) {}

    @GetMapping
    public ApiEnvelope<PageResult<Map<String, Object>>> listTasks(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String status,
            @RequestParam(name = "source_id", required = false) String sourceId
    ) {
        return ApiEnvelope.ok(importService.listTasks(page, pageSize, status, sourceId));
    }

    @PostMapping("/job-postings")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createImportTask(
            @RequestBody ImportService.CreateImportRequest request
    ) {
        return ResponseEntity.status(HttpStatus.ACCEPTED)
                .body(ApiEnvelope.ok(importService.createImportTask(request)));
    }

    @PostMapping("/{taskId}/cancel")
    public ApiEnvelope<Map<String, Object>> cancelTask(@PathVariable String taskId) {
        return ApiEnvelope.ok(importService.cancelTask(taskId));
    }

    @PostMapping("/cancel")
    public ApiEnvelope<Map<String, Object>> cancelTasks(@RequestBody BatchCancelRequest request) {
        return ApiEnvelope.ok(importService.cancelTasksBatch(request == null ? List.of() : request.taskIds()));
    }

    @GetMapping("/{taskId}/items")
    public ApiEnvelope<PageResult<Map<String, Object>>> listItems(
            @PathVariable String taskId,
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String status
    ) {
        return ApiEnvelope.ok(importService.listTaskItems(taskId, page, pageSize, status));
    }
}
