package com.artifex.domain.health;

import com.artifex.common.api.ApiEnvelope;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
@RequestMapping("/api/v1/health")
public class HealthController {

    private final DependencyHealthService healthService;

    public HealthController(DependencyHealthService healthService) {
        this.healthService = healthService;
    }

    @GetMapping
    public ApiEnvelope<Map<String, Object>> health() {
        return ApiEnvelope.ok(Map.of(
                "status", "ok",
                "service", "artifex-backend-java",
                "version", "0.1.0"
        ));
    }

    @GetMapping("/java")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> javaHealth() {
        Map<String, Object> report = healthService.checkAll();
        HttpStatus status = "ok".equals(report.get("status"))
                ? HttpStatus.OK
                : HttpStatus.SERVICE_UNAVAILABLE;
        return ResponseEntity.status(status).body(ApiEnvelope.ok(report));
    }

    @GetMapping("/dependencies")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> dependencies() {
        Map<String, Object> report = healthService.checkAll();
        HttpStatus status = "ok".equals(report.get("status"))
                ? HttpStatus.OK
                : HttpStatus.SERVICE_UNAVAILABLE;
        return ResponseEntity.status(status).body(ApiEnvelope.ok(Map.of(
                "status", report.get("status"),
                "dependencies", report.get("dependencies")
        )));
    }
}
