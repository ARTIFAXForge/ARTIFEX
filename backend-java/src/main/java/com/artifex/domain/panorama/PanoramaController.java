package com.artifex.domain.panorama;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/panorama")
public class PanoramaController {

    private final PanoramaService panoramaService;

    public PanoramaController(PanoramaService panoramaService) {
        this.panoramaService = panoramaService;
    }

    @GetMapping("/overview")
    public ApiEnvelope<Map<String, Object>> overview(
            @RequestParam(required = false) String field,
            @RequestParam(required = false) String level,
            @RequestParam(required = false) String category,
            @RequestParam(name = "top_n", defaultValue = "10") @Min(1) @Max(50) int topN
    ) {
        return ApiEnvelope.ok(panoramaService.overview(field, level, category, topN));
    }

    @GetMapping("/jobs")
    public ApiEnvelope<PageResult<Map<String, Object>>> listJobs(
            @RequestParam(required = false) String field,
            @RequestParam(required = false) String level,
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize
    ) {
        return ApiEnvelope.ok(panoramaService.listJobs(field, level, page, pageSize));
    }

    @GetMapping("/skills")
    public ApiEnvelope<PageResult<Map<String, Object>>> listSkills(
            @RequestParam(required = false) String field,
            @RequestParam(required = false) String level,
            @RequestParam(required = false) String category,
            @RequestParam(name = "min_demand", defaultValue = "1") @Min(1) int minDemand,
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize
    ) {
        return ApiEnvelope.ok(panoramaService.listSkills(field, level, category, minDemand, page, pageSize));
    }
}
