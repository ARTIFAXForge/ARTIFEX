package com.artifex.domain.audit;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.Instant;
import java.util.List;
import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/audit-logs")
public class AuditLogController {

    private final AuditLogMapper auditLogMapper;
    private final ObjectMapper objectMapper;

    public AuditLogController(AuditLogMapper auditLogMapper, ObjectMapper objectMapper) {
        this.auditLogMapper = auditLogMapper;
        this.objectMapper = objectMapper;
    }

    public record AuditLogItem(
            String auditId,
            String actorType,
            String actorId,
            String action,
            String resourceType,
            String resourceId,
            Map<String, Object> beforeData,
            Map<String, Object> afterData,
            String requestId,
            Instant createdAt
    ) {}

    @GetMapping
    public ApiEnvelope<PageResult<AuditLogItem>> listAuditLogs(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(name = "resource_type", required = false) String resourceType,
            @RequestParam(name = "resource_id", required = false) String resourceId
    ) {
        LambdaQueryWrapper<AuditLogEntity> wrapper = new LambdaQueryWrapper<>();
        if (resourceType != null && !resourceType.isBlank()) {
            wrapper.eq(AuditLogEntity::getResourceType, resourceType);
        }
        if (resourceId != null && !resourceId.isBlank()) {
            wrapper.eq(AuditLogEntity::getResourceId, resourceId);
        }
        wrapper.orderByDesc(AuditLogEntity::getCreatedAt, AuditLogEntity::getAuditId);

        Page<AuditLogEntity> paged = auditLogMapper.selectPage(new Page<>(page, pageSize), wrapper);
        List<AuditLogItem> items = paged.getRecords().stream()
                .map(e -> new AuditLogItem(
                        e.getAuditId(),
                        e.getActorType(),
                        e.getActorId(),
                        e.getAction(),
                        e.getResourceType(),
                        e.getResourceId(),
                        parseJson(e.getBeforeData()),
                        parseJson(e.getAfterData()),
                        e.getRequestId(),
                        e.getCreatedAt() == null ? null : e.getCreatedAt().toInstant()
                ))
                .toList();
        return ApiEnvelope.ok(PageResult.of(items, page, pageSize, paged.getTotal()));
    }

    private Map<String, Object> parseJson(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return objectMapper.readValue(raw, new TypeReference<>() {});
        } catch (Exception ex) {
            return Map.of("raw", raw);
        }
    }
}
