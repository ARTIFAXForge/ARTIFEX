package com.artifex.domain.datasources;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/data-sources")
public class DataSourceController {

    private final DataSourceService dataSourceService;

    public DataSourceController(DataSourceService dataSourceService) {
        this.dataSourceService = dataSourceService;
    }

    @GetMapping
    public ApiEnvelope<PageResult<Map<String, Object>>> listDataSources(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(name = "source_type", required = false) String sourceType
    ) {
        return ApiEnvelope.ok(dataSourceService.list(page, pageSize, sourceType));
    }

    @PostMapping
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createDataSource(
            @RequestBody DataSourceService.UpsertDataSourceRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(ApiEnvelope.ok(dataSourceService.create(request)));
    }

    @PutMapping("/{sourceId}")
    public ApiEnvelope<Map<String, Object>> updateDataSource(
            @PathVariable String sourceId,
            @RequestBody DataSourceService.UpsertDataSourceRequest request
    ) {
        return ApiEnvelope.ok(dataSourceService.update(sourceId, request));
    }

    @PostMapping("/{sourceId}/archive")
    public ApiEnvelope<Map<String, Object>> archiveDataSource(@PathVariable String sourceId) {
        return ApiEnvelope.ok(dataSourceService.archive(sourceId));
    }

    @PostMapping("/{sourceId}/unarchive")
    public ApiEnvelope<Map<String, Object>> unarchiveDataSource(@PathVariable String sourceId) {
        return ApiEnvelope.ok(dataSourceService.unarchive(sourceId));
    }

    @DeleteMapping("/{sourceId}")
    public ResponseEntity<Void> deleteDataSource(@PathVariable String sourceId) {
        dataSourceService.delete(sourceId);
        return ResponseEntity.noContent().build();
    }
}
