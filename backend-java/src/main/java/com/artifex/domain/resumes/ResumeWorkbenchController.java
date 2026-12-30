package com.artifex.domain.resumes;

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
@RequestMapping("/api/v1/resume-workbench")
public class ResumeWorkbenchController {

    private final ResumeControlService resumeService;

    public ResumeWorkbenchController(ResumeControlService resumeService) {
        this.resumeService = resumeService;
    }

    @GetMapping("/stats/today")
    public ApiEnvelope<Map<String, Object>> getTodayStats() {
        return ApiEnvelope.ok(resumeService.getWorkbenchTodayStats());
    }

    @GetMapping("/queue")
    public ApiEnvelope<PageResult<Map<String, Object>>> getQueue(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String status
    ) {
        return ApiEnvelope.ok(resumeService.getWorkbenchQueue(page, pageSize, status));
    }

    @GetMapping("/talents")
    public ApiEnvelope<PageResult<Map<String, Object>>> listTalents(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String keyword
    ) {
        return ApiEnvelope.ok(resumeService.listWorkbenchTalents(page, pageSize, keyword));
    }

    @GetMapping("/talents/{talentId}")
    public ApiEnvelope<Map<String, Object>> getTalent(@PathVariable String talentId) {
        return ApiEnvelope.ok(resumeService.getWorkbenchTalent(talentId));
    }
}
