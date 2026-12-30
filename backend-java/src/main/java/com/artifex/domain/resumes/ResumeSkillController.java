package com.artifex.domain.resumes;

import com.artifex.common.api.ApiEnvelope;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
@RequestMapping("/api/v1/resume-skills")
public class ResumeSkillController {

    private final ResumeControlService resumeService;

    public ResumeSkillController(ResumeControlService resumeService) {
        this.resumeService = resumeService;
    }

    @PostMapping("/{resumeSkillId}/archive")
    public ApiEnvelope<Map<String, Object>> archiveResumeSkill(@PathVariable String resumeSkillId) {
        return ApiEnvelope.ok(resumeService.archiveResumeSkill(resumeSkillId));
    }

    @PostMapping("/{resumeSkillId}/unarchive")
    public ApiEnvelope<Map<String, Object>> unarchiveResumeSkill(@PathVariable String resumeSkillId) {
        return ApiEnvelope.ok(resumeService.unarchiveResumeSkill(resumeSkillId));
    }
}
