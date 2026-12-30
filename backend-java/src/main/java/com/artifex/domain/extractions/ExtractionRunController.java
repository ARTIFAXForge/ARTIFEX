package com.artifex.domain.extractions;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/extraction-runs")
public class ExtractionRunController {

    private final ExtractionService extractionService;

    public ExtractionRunController(ExtractionService extractionService) {
        this.extractionService = extractionService;
    }

    @GetMapping
    public ApiEnvelope<PageResult<Map<String, Object>>> listRuns(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String status,
            @RequestParam(required = false) String keyword
    ) {
        return ApiEnvelope.ok(extractionService.listRuns(page, pageSize, status, keyword));
    }

    @DeleteMapping
    public ApiEnvelope<Map<String, Object>> clearRuns() {
        return ApiEnvelope.ok(extractionService.clearRuns());
    }
}
