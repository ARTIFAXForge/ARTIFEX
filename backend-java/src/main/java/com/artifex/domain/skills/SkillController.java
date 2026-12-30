package com.artifex.domain.skills;

import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
import com.artifex.common.client.PythonBackendProxyClient;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/skills")
public class SkillController {

    private final SkillService skillService;
    private final PythonBackendProxyClient pythonProxyClient;

    public SkillController(
            SkillService skillService,
            PythonBackendProxyClient pythonProxyClient
    ) {
        this.skillService = skillService;
        this.pythonProxyClient = pythonProxyClient;
    }

    @GetMapping
    public ApiEnvelope<PageResult<SkillService.SkillItem>> listSkills(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String keyword,
            @RequestParam(required = false) String category,
            @RequestParam(required = false) String status
    ) {
        return ApiEnvelope.ok(skillService.listSkills(page, pageSize, keyword, category, status));
    }

    @PostMapping
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createSkill(
            @RequestBody SkillService.CreateSkillRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(ApiEnvelope.ok(skillService.createSkill(request)));
    }

    @PostMapping("/{skillId}/archive")
    public ApiEnvelope<Map<String, Object>> archiveSkill(@PathVariable String skillId) {
        return ApiEnvelope.ok(skillService.archiveSkill(skillId));
    }

    @PostMapping("/{skillId}/unarchive")
    public ApiEnvelope<Map<String, Object>> unarchiveSkill(@PathVariable String skillId) {
        return ApiEnvelope.ok(skillService.unarchiveSkill(skillId));
    }

    @PostMapping("/merge")
    public ResponseEntity<String> mergeSkills(
            @RequestBody Map<String, Object> body,
            HttpServletRequest request
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        return pythonProxyClient.forwardPost("/api/v1/skills/merge", body, request);
    }
}
