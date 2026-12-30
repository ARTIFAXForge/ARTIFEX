package com.artifex.domain.resumes;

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
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/resumes")
public class ResumeController {

    private final ResumeControlService resumeService;
    private final PythonBackendProxyClient pythonProxyClient;

    public ResumeController(
            ResumeControlService resumeService,
            PythonBackendProxyClient pythonProxyClient
    ) {
        this.resumeService = resumeService;
        this.pythonProxyClient = pythonProxyClient;
    }

    @GetMapping
    public ApiEnvelope<PageResult<Map<String, Object>>> listResumes(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String status,
            @RequestParam(required = false) String keyword,
            @RequestParam(defaultValue = "false") boolean archived
    ) {
        return ApiEnvelope.ok(resumeService.listResumes(page, pageSize, status, keyword, archived));
    }

    @GetMapping("/{resumeId}")
    public ApiEnvelope<Map<String, Object>> getResume(@PathVariable String resumeId) {
        return ApiEnvelope.ok(resumeService.getResume(resumeId));
    }

    @GetMapping("/{resumeId}/progress")
    public ApiEnvelope<Map<String, Object>> getParseProgress(@PathVariable String resumeId) {
        return ApiEnvelope.ok(resumeService.getParseProgress(resumeId));
    }

    @GetMapping("/{resumeId}/versions")
    public ApiEnvelope<Map<String, Object>> listVersions(@PathVariable String resumeId) {
        return ApiEnvelope.ok(Map.of("items", resumeService.listVersions(resumeId)));
    }

    @GetMapping("/{resumeId}/versions/{runNo}")
    public ApiEnvelope<Map<String, Object>> getVersion(
            @PathVariable String resumeId,
            @PathVariable int runNo
    ) {
        return ApiEnvelope.ok(resumeService.getVersion(resumeId, runNo));
    }

    @PostMapping("/{resumeId}/retry")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> retryParse(@PathVariable String resumeId) {
        return ResponseEntity.status(HttpStatus.ACCEPTED)
                .body(ApiEnvelope.ok(resumeService.retryParse(resumeId)));
    }

    @PostMapping("/{resumeId}/cancel")
    public ApiEnvelope<Map<String, Object>> cancelParse(@PathVariable String resumeId) {
        return ApiEnvelope.ok(resumeService.cancelParse(resumeId));
    }

    @PostMapping("/{resumeId}/ignore")
    public ApiEnvelope<Map<String, Object>> ignoreParse(@PathVariable String resumeId) {
        return ApiEnvelope.ok(resumeService.ignoreParse(resumeId));
    }

    @PostMapping("/{resumeId}/manual-entry")
    public ApiEnvelope<Map<String, Object>> markManualEntry(@PathVariable String resumeId) {
        return ApiEnvelope.ok(resumeService.markManualEntry(resumeId));
    }

    @PostMapping("/{resumeId}/archive")
    public ApiEnvelope<Map<String, Object>> archiveResume(@PathVariable String resumeId) {
        return ApiEnvelope.ok(resumeService.archiveResume(resumeId));
    }

    @PostMapping("/{resumeId}/unarchive")
    public ApiEnvelope<Map<String, Object>> unarchiveResume(@PathVariable String resumeId) {
        return ApiEnvelope.ok(resumeService.unarchiveResume(resumeId));
    }

    @DeleteMapping("/{resumeId}")
    public ResponseEntity<Void> deleteResume(@PathVariable String resumeId) {
        resumeService.deleteResume(resumeId);
        return ResponseEntity.noContent().build();
    }

    // Specialized review/version-edit operations forwarded to Python AI/review service

    @PostMapping("/{resumeId}/versions")
    public ResponseEntity<String> createEditVersion(
            @PathVariable String resumeId,
            @RequestBody Map<String, Object> body,
            HttpServletRequest request
    ) {
        return pythonProxyClient.forwardPost("/api/v1/resumes/" + resumeId + "/versions", body, request);
    }

    @PostMapping("/{resumeId}/versions/{runNo}/restore")
    public ResponseEntity<String> restoreVersion(
            @PathVariable String resumeId,
            @PathVariable int runNo,
            @RequestBody(required = false) Map<String, Object> body,
            HttpServletRequest request
    ) {
        return pythonProxyClient.forwardPost("/api/v1/resumes/" + resumeId + "/versions/" + runNo + "/restore", body, request);
    }

    @PatchMapping("/{resumeId}/fields")
    public ResponseEntity<String> patchReviewItem(
            @PathVariable String resumeId,
            @RequestBody Map<String, Object> body,
            HttpServletRequest request
    ) {
        return pythonProxyClient.forwardPatch("/api/v1/resumes/" + resumeId + "/fields", body, request);
    }

    @PostMapping("/{resumeId}/skills")
    public ResponseEntity<String> addReviewSkill(
            @PathVariable String resumeId,
            @RequestBody Map<String, Object> body,
            HttpServletRequest request
    ) {
        return pythonProxyClient.forwardPost("/api/v1/resumes/" + resumeId + "/skills", body, request);
    }

    @PostMapping("/{resumeId}/profile-items")
    public ResponseEntity<String> addProfileItem(
            @PathVariable String resumeId,
            @RequestBody Map<String, Object> body,
            HttpServletRequest request
    ) {
        return pythonProxyClient.forwardPost("/api/v1/resumes/" + resumeId + "/profile-items", body, request);
    }

    @PostMapping("/{resumeId}/confirm")
    public ResponseEntity<String> confirmReview(
            @PathVariable String resumeId,
            @RequestBody(required = false) Map<String, Object> body,
            HttpServletRequest request
    ) {
        return pythonProxyClient.forwardPost("/api/v1/resumes/" + resumeId + "/confirm", body, request);
    }
}
