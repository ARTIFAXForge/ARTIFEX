package com.artifex.domain.jobs;

import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
import com.artifex.common.client.PythonBackendProxyClient;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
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
@RequestMapping("/api/v1/jobs")
public class JobController {

    private final JobService jobService;
    private final JobWriteAndQualityService writeAndQualityService;
    private final PythonBackendProxyClient pythonProxyClient;
    private final ObjectMapper objectMapper;

    public JobController(
            JobService jobService,
            JobWriteAndQualityService writeAndQualityService,
            PythonBackendProxyClient pythonProxyClient,
            ObjectMapper objectMapper
    ) {
        this.jobService = jobService;
        this.writeAndQualityService = writeAndQualityService;
        this.pythonProxyClient = pythonProxyClient;
        this.objectMapper = objectMapper;
    }

    @GetMapping
    public ApiEnvelope<PageResult<JobDtos.JobSummary>> listJobs(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String keyword,
            @RequestParam(required = false) String field,
            @RequestParam(required = false) String level,
            @RequestParam(required = false) String status
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        return ApiEnvelope.ok(jobService.listJobs(page, pageSize, keyword, field, level, status));
    }

    @PostMapping
    public ResponseEntity<?> createJob(
            @RequestBody Map<String, Object> rawBody,
            HttpServletRequest request
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        if (rawBody != null && rawBody.get("extraction") != null) {
            return pythonProxyClient.forwardPost("/api/v1/jobs", rawBody, request);
        }
        JobWriteAndQualityService.CreateJobRequest typed = objectMapper.convertValue(
                rawBody == null ? Map.of() : rawBody,
                JobWriteAndQualityService.CreateJobRequest.class
        );
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(ApiEnvelope.ok(writeAndQualityService.createJob(typed)));
    }

    @GetMapping("/{jobId}")
    public ApiEnvelope<JobDtos.JobDetail> getJob(@PathVariable String jobId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        return ApiEnvelope.ok(jobService.getJobDetail(jobId));
    }

    @PatchMapping("/{jobId}")
    public ApiEnvelope<Map<String, Object>> updateJob(
            @PathVariable String jobId,
            @RequestBody JobWriteAndQualityService.UpdateJobNoteRequest request
    ) {
        return ApiEnvelope.ok(writeAndQualityService.updateNote(jobId, request));
    }

    @PostMapping("/{jobId}/archive")
    public ApiEnvelope<Map<String, Object>> archiveJob(@PathVariable String jobId) {
        return ApiEnvelope.ok(writeAndQualityService.archiveJob(jobId));
    }

    @PostMapping("/{jobId}/unarchive")
    public ApiEnvelope<Map<String, Object>> unarchiveJob(@PathVariable String jobId) {
        return ApiEnvelope.ok(writeAndQualityService.unarchiveJob(jobId));
    }

    @GetMapping("/{jobId}/versions")
    public ApiEnvelope<Map<String, Object>> listJobVersions(@PathVariable String jobId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        List<JobDtos.JobVersionItem> versions = jobService.listJobVersions(jobId);
        return ApiEnvelope.ok(Map.of(
                "job_id", jobId,
                "items", versions,
                "total", versions.size()
        ));
    }

    @GetMapping("/{jobId}/evidence-quality")
    public ApiEnvelope<Map<String, Object>> getJobEvidenceQuality(@PathVariable String jobId) {
        return ApiEnvelope.ok(writeAndQualityService.getEvidenceQuality(jobId));
    }

    @GetMapping("/{jobId}/quality-reasons")
    public ApiEnvelope<Map<String, Object>> getJobQualityReasons(
            @PathVariable String jobId,
            @RequestParam(required = false) String dimension,
            @RequestParam(defaultValue = "10") @Min(1) @Max(20) int limit,
            @RequestParam(defaultValue = "0") @Min(0) @Max(1000) int offset,
            @RequestParam(name = "include_evidence", defaultValue = "false") boolean includeEvidence
    ) {
        return ApiEnvelope.ok(writeAndQualityService.getQualityReasons(
                jobId, dimension, limit, offset, includeEvidence
        ));
    }
}
