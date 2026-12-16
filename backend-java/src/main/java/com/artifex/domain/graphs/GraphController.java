package com.artifex.domain.graphs;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/graphs")
public class GraphController {

    private final GraphService graphService;

    public GraphController(GraphService graphService) {
        this.graphService = graphService;
    }

    @GetMapping("/jobs/{jobId}")
    public ApiEnvelope<Map<String, Object>> getJobGraph(@PathVariable String jobId) {
        return ApiEnvelope.ok(graphService.getJobGraph(jobId));
    }

    @GetMapping("/fields/{field}")
    public ApiEnvelope<Map<String, Object>> getFieldGraph(@PathVariable String field) {
        return ApiEnvelope.ok(graphService.getFieldGraph(field));
    }

    @GetMapping("/dashboard")
    public ApiEnvelope<Map<String, Object>> getDashboardGraph(
            @RequestParam(required = false) String field,
            @RequestParam(required = false) String level,
            @RequestParam(required = false) String category,
            @RequestParam(name = "job_limit", defaultValue = "80") @Min(1) @Max(200) int jobLimit,
            @RequestParam(name = "edge_limit", defaultValue = "400") @Min(1) @Max(1000) int edgeLimit,
            @RequestParam(name = "job_offset", defaultValue = "0") @Min(0) int jobOffset
    ) {
        return ApiEnvelope.ok(graphService.getDashboardGraph(field, level, category, jobLimit, edgeLimit, jobOffset));
    }

    @GetMapping("/nodes")
    public ApiEnvelope<PageResult<Map<String, Object>>> searchGraphNodes(
            @RequestParam(required = false) String q,
            @RequestParam(required = false) String field,
            @RequestParam(required = false) String level,
            @RequestParam(required = false) String category,
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize
    ) {
        return ApiEnvelope.ok(graphService.searchNodes(q, field, level, category, page, pageSize));
    }
}
