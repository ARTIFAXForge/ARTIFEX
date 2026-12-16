package com.artifex.domain.dashboard;

import com.artifex.common.api.ApiEnvelope;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Map;

@RestController
@RequestMapping("/api/v1/dashboard")
public class DashboardController {

    private final DashboardService dashboardService;

    public DashboardController(DashboardService dashboardService) {
        this.dashboardService = dashboardService;
    }

    @GetMapping("/summary")
    public ApiEnvelope<Map<String, Object>> summary() {
        return ApiEnvelope.ok(dashboardService.getSummary());
    }

    @GetMapping("/quality-summary")
    public ApiEnvelope<Map<String, Object>> qualitySummary(
            @RequestParam(required = false) String field,
            @RequestParam(required = false) String level,
            @RequestParam(name = "job_status", required = false) String jobStatus
    ) {
        return ApiEnvelope.ok(dashboardService.getQualitySummary(field, level, jobStatus));
    }

    @GetMapping("/evaluation-summary")
    public ApiEnvelope<Map<String, Object>> evaluationSummary() {
        return ApiEnvelope.ok(dashboardService.getEvaluationSummary());
    }

    @GetMapping("/dynamics")
    public ApiEnvelope<Map<String, Object>> dynamics(
            @RequestParam(name = "from", required = false) Instant from,
            @RequestParam(name = "to", required = false) Instant to,
            @RequestParam(name = "source_id", required = false) String sourceId
    ) {
        Instant effectiveTo = to == null ? Instant.now() : to;
        Instant effectiveFrom = from == null ? effectiveTo.minus(30, ChronoUnit.DAYS) : from;
        return ApiEnvelope.ok(dashboardService.getDynamics(effectiveFrom, effectiveTo, sourceId));
    }
}
