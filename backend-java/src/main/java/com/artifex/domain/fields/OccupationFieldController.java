package com.artifex.domain.fields;

import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.outbox.OutboxPublisher;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

@RestController
@Validated
@RequestMapping("/api/v1/fields")
public class OccupationFieldController {

    private static final Pattern FIELD_CODE_PATTERN = Pattern.compile("^[a-z][a-z0-9_]{1,63}$");

    private final OccupationFieldMapper fieldMapper;
    private final JdbcTemplate jdbcTemplate;
    private final ArtifexCacheService cacheService;
    private final OutboxPublisher outboxPublisher;

    public OccupationFieldController(
            OccupationFieldMapper fieldMapper,
            JdbcTemplate jdbcTemplate,
            ArtifexCacheService cacheService,
            OutboxPublisher outboxPublisher
    ) {
        this.fieldMapper = fieldMapper;
        this.jdbcTemplate = jdbcTemplate;
        this.cacheService = cacheService;
        this.outboxPublisher = outboxPublisher;
    }

    public record OccupationFieldDto(
            String code,
            String displayName,
            String description,
            String status,
            Instant createdAt,
            Instant updatedAt
    ) {
        static OccupationFieldDto from(OccupationFieldEntity entity) {
            return new OccupationFieldDto(
                    entity.getCode(),
                    entity.getDisplayName(),
                    entity.getDescription(),
                    entity.getStatus(),
                    entity.getCreatedAt() == null ? null : entity.getCreatedAt().toInstant(),
                    entity.getUpdatedAt() == null ? null : entity.getUpdatedAt().toInstant()
            );
        }
    }

    public record CreateFieldRequest(String code, String displayName, String description) {}

    @GetMapping
    public ApiEnvelope<PageResult<OccupationFieldDto>> listFields(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String status
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        LambdaQueryWrapper<OccupationFieldEntity> wrapper = new LambdaQueryWrapper<>();
        if (status != null && !status.isBlank()) {
            wrapper.eq(OccupationFieldEntity::getStatus, status);
        }
        wrapper.orderByAsc(OccupationFieldEntity::getCode);
        Page<OccupationFieldEntity> paged = fieldMapper.selectPage(new Page<>(page, pageSize), wrapper);
        List<OccupationFieldDto> items = paged.getRecords().stream().map(OccupationFieldDto::from).toList();
        return ApiEnvelope.ok(PageResult.of(items, page, pageSize, paged.getTotal()));
    }

    @GetMapping("/{code}")
    public ApiEnvelope<OccupationFieldDto> getField(@PathVariable String code) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        OccupationFieldEntity entity = requireField(code);
        return ApiEnvelope.ok(OccupationFieldDto.from(entity));
    }

    @PostMapping
    @Transactional
    public ResponseEntity<ApiEnvelope<OccupationFieldDto>> createField(
            @RequestBody CreateFieldRequest request
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        if (request == null || request.code() == null || request.displayName() == null || request.displayName().isBlank()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "FIELD_VALIDATION_FAILED", "code 和 display_name 不能为空");
        }
        String code = request.code().trim();
        if (!FIELD_CODE_PATTERN.matcher(code).matches()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "FIELD_VALIDATION_FAILED", "领域代码格式不合法: " + code);
        }
        String displayName = request.displayName().trim();
        if (displayName.length() > 200) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "FIELD_VALIDATION_FAILED", "display_name 最长 200 字符");
        }
        try {
            jdbcTemplate.update(
                    """
                    INSERT INTO occupation_fields (workspace_id, code, display_name, description, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'published', NOW(), NOW())
                    """,
                    workspaceId,
                    code,
                    displayName,
                    request.description()
            );
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(HttpStatus.CONFLICT, "FIELD_CODE_CONFLICT", "领域代码已存在");
        }
        outboxPublisher.publishCatalog(workspaceId, "field.created", "occupation_field", code, Map.of("code", code, "display_name", displayName));
        cacheService.evictWorkspaceGraphCaches(workspaceId);
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(ApiEnvelope.ok(OccupationFieldDto.from(requireField(code))));
    }

    @PatchMapping("/{code}")
    @Transactional
    public ApiEnvelope<OccupationFieldDto> updateField(
            @PathVariable String code,
            @RequestBody Map<String, Object> body
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        OccupationFieldEntity existing = requireField(code);
        if ("archived".equals(existing.getStatus())) {
            throw new ApiException(HttpStatus.CONFLICT, "FIELD_INVALID_TRANSITION", "已归档的领域不能修改");
        }
        if (body == null || body.isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "FIELD_VALIDATION_FAILED", "至少需要提供一个待更新字段");
        }

        String displayName = existing.getDisplayName();
        if (body.containsKey("display_name")) {
            Object rawName = body.get("display_name");
            if (rawName == null || String.valueOf(rawName).isBlank()) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "FIELD_VALIDATION_FAILED", "display_name 不能为空");
            }
            displayName = String.valueOf(rawName).trim();
            if (displayName.length() > 200) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "FIELD_VALIDATION_FAILED", "display_name 最长 200 字符");
            }
        }
        String description = body.containsKey("description")
                ? (body.get("description") == null ? null : String.valueOf(body.get("description")))
                : existing.getDescription();

        jdbcTemplate.update(
                """
                UPDATE occupation_fields
                SET display_name = ?, description = ?, updated_at = NOW()
                WHERE workspace_id = ? AND code = ?
                """,
                displayName,
                description,
                workspaceId,
                code
        );
        outboxPublisher.publishCatalog(workspaceId, "field.updated", "occupation_field", code, Map.of("code", code, "display_name", displayName));
        cacheService.evictWorkspaceGraphCaches(workspaceId);
        return ApiEnvelope.ok(OccupationFieldDto.from(requireField(code)));
    }

    @PostMapping("/{code}/archive")
    @Transactional
    public ApiEnvelope<Map<String, Object>> archiveField(@PathVariable String code) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        requireField(code);
        jdbcTemplate.update(
                "UPDATE occupation_fields SET status = 'archived', updated_at = NOW() WHERE workspace_id = ? AND code = ?",
                workspaceId,
                code
        );
        outboxPublisher.publishCatalog(workspaceId, "field.archived", "occupation_field", code, Map.of("code", code));
        cacheService.evictWorkspaceGraphCaches(workspaceId);
        return ApiEnvelope.ok(Map.of(
                "resource_type", "occupation_field",
                "resource_id", code,
                "status", "archived"
        ));
    }

    @PostMapping("/{code}/unarchive")
    @Transactional
    public ApiEnvelope<Map<String, Object>> unarchiveField(@PathVariable String code) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        OccupationFieldEntity existing = requireField(code);
        if (!"archived".equals(existing.getStatus())) {
            throw new ApiException(HttpStatus.CONFLICT, "FIELD_INVALID_TRANSITION", "领域当前未处于归档状态，无法取消归档");
        }
        jdbcTemplate.update(
                "UPDATE occupation_fields SET status = 'published', updated_at = NOW() WHERE workspace_id = ? AND code = ?",
                workspaceId,
                code
        );
        outboxPublisher.publishCatalog(workspaceId, "field.unarchived", "occupation_field", code, Map.of("code", code));
        cacheService.evictWorkspaceGraphCaches(workspaceId);
        return ApiEnvelope.ok(Map.of(
                "resource_type", "occupation_field",
                "resource_id", code,
                "status", "published"
        ));
    }

    private OccupationFieldEntity requireField(String code) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<OccupationFieldEntity> rows = jdbcTemplate.query(
                """
                SELECT workspace_id, code, display_name, description, status, created_at, updated_at
                FROM occupation_fields
                WHERE workspace_id = ? AND code = ?
                LIMIT 1
                """,
                (rs, idx) -> {
                    OccupationFieldEntity e = new OccupationFieldEntity();
                    e.setWorkspaceId(rs.getString("workspace_id"));
                    e.setCode(rs.getString("code"));
                    e.setDisplayName(rs.getString("display_name"));
                    e.setDescription(rs.getString("description"));
                    e.setStatus(rs.getString("status"));
                    java.sql.Timestamp created = rs.getTimestamp("created_at");
                    java.sql.Timestamp updated = rs.getTimestamp("updated_at");
                    if (created != null) e.setCreatedAt(created.toInstant().atOffset(java.time.ZoneOffset.UTC));
                    if (updated != null) e.setUpdatedAt(updated.toInstant().atOffset(java.time.ZoneOffset.UTC));
                    return e;
                },
                workspaceId,
                code
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "FIELD_NOT_FOUND", "领域不存在");
        }
        return rows.getFirst();
    }
}
