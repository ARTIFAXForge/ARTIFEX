package com.artifex.domain.jobs;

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

import java.util.List;
import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/jobs")
public class JobController {

    private final JobService jobService;

    public JobController(JobService jobService) {
        this.jobService = jobService;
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
        return ApiEnvelope.ok(jobService.listJobs(page, pageSize, keyword, field, level, status));
    }

    @GetMapping("/{jobId}")
    public ApiEnvelope<JobDtos.JobDetail> getJob(@PathVariable String jobId) {
        return ApiEnvelope.ok(jobService.getJobDetail(jobId));
    }

    @GetMapping("/{jobId}/versions")
    public ApiEnvelope<Map<String, Object>> listJobVersions(@PathVariable String jobId) {
        List<JobDtos.JobVersionItem> versions = jobService.listJobVersions(jobId);
        return ApiEnvelope.ok(Map.of(
                "job_id", jobId,
                "items", versions,
                "total", versions.size()
        ));
    }
}
