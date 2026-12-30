package com.artifex.domain.skills;

import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.domain.jobs.JobDtos;
import com.artifex.outbox.OutboxPublisher;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

@Service
public class SkillService {

    private static final Set<String> VALID_CATEGORIES = JobDtos.SKILL_CATEGORY_DISPLAY_NAMES.keySet();

    private final SkillMapper skillMapper;
    private final JdbcTemplate jdbcTemplate;
    private final ArtifexCacheService cacheService;
    private final OutboxPublisher outboxPublisher;

    public SkillService(
            SkillMapper skillMapper,
            JdbcTemplate jdbcTemplate,
            ArtifexCacheService cacheService,
            OutboxPublisher outboxPublisher
    ) {
        this.skillMapper = skillMapper;
        this.jdbcTemplate = jdbcTemplate;
        this.cacheService = cacheService;
        this.outboxPublisher = outboxPublisher;
    }

    public record SkillItem(
            String skillId,
            String skillName,
            String normalizedName,
            String category,
            String description,
            List<String> aliases,
            String status,
            String mergedIntoSkillId
    ) {}

    public record CreateSkillRequest(
            String skillName,
            String category,
            String description,
            List<String> aliases
    ) {}

    public PageResult<SkillItem> listSkills(
            int page,
            int pageSize,
            String keyword,
            String category,
            String status
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        LambdaQueryWrapper<SkillEntity> wrapper = new LambdaQueryWrapper<>();
        if (category != null && !category.isBlank()) {
            wrapper.eq(SkillEntity::getCategory, category);
        }
        if (status != null && !status.isBlank()) {
            wrapper.eq(SkillEntity::getStatus, status);
        }
        if (keyword != null && !keyword.isBlank()) {
            String trimmed = keyword.trim();
            wrapper.and(w -> w.like(SkillEntity::getName, trimmed)
                    .or()
                    .like(SkillEntity::getNormalizedName, trimmed.toLowerCase(Locale.ROOT)));
        }
        wrapper.orderByAsc(SkillEntity::getNormalizedName, SkillEntity::getSkillId);

        Page<SkillEntity> paged = skillMapper.selectPage(new Page<>(page, pageSize), wrapper);
        List<SkillEntity> records = paged.getRecords();
        if (records.isEmpty()) {
            return PageResult.of(List.of(), page, pageSize, paged.getTotal());
        }

        List<String> skillIds = records.stream().map(SkillEntity::getSkillId).toList();
        Map<String, List<String>> aliasMap = loadAliases(workspaceId, skillIds);

        List<SkillItem> items = records.stream()
                .map(s -> new SkillItem(
                        s.getSkillId(),
                        s.getName(),
                        s.getNormalizedName(),
                        s.getCategory(),
                        s.getDescription() == null ? "" : s.getDescription(),
                        aliasMap.getOrDefault(s.getSkillId(), List.of()),
                        s.getStatus(),
                        s.getMergedIntoSkillId()
                ))
                .toList();

        return PageResult.of(items, page, pageSize, paged.getTotal());
    }

    @Transactional
    public Map<String, Object> createSkill(CreateSkillRequest request) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        if (request == null || request.skillName() == null || request.skillName().isBlank()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "skill_name 不能为空");
        }
        if (request.category() == null || request.category().isBlank()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "category 不能为空");
        }
        String name = request.skillName().trim();
        String normalizedName = normalizeSkillName(name);
        String category = request.category().trim();
        if (name.length() > 200 || normalizedName.isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "技能名称不合法");
        }
        if (!VALID_CATEGORIES.contains(category)) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "不支持的技能分类: " + category);
        }

        // Check normalized_name conflicts in skills and skill_aliases
        Integer existingSkill = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM skills WHERE workspace_id = ? AND normalized_name = ?",
                Integer.class,
                workspaceId,
                normalizedName
        );
        if (existingSkill != null && existingSkill > 0) {
            throw new ApiException(HttpStatus.CONFLICT, "SKILL_CONFLICT", "技能规范名称已存在: " + normalizedName);
        }
        Integer existingAlias = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM skill_aliases WHERE workspace_id = ? AND normalized_alias = ?",
                Integer.class,
                workspaceId,
                normalizedName
        );
        if (existingAlias != null && existingAlias > 0) {
            throw new ApiException(HttpStatus.CONFLICT, "SKILL_CONFLICT", "技能规范名称已被其他技能的别名占用: " + normalizedName);
        }

        // Deduplicate & validate aliases
        Map<String, String> normalizedToRawAlias = new LinkedHashMap<>();
        if (request.aliases() != null) {
            for (String rawAlias : request.aliases()) {
                if (rawAlias == null || rawAlias.isBlank()) continue;
                String trimmed = rawAlias.trim();
                String norm = normalizeSkillName(trimmed);
                if (norm.isEmpty() || norm.equals(normalizedName)) continue;
                normalizedToRawAlias.putIfAbsent(norm, trimmed);
            }
        }
        for (String normAlias : normalizedToRawAlias.keySet()) {
            Integer skillHit = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM skills WHERE workspace_id = ? AND normalized_name = ?",
                    Integer.class,
                    workspaceId,
                    normAlias
            );
            Integer aliasHit = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM skill_aliases WHERE workspace_id = ? AND normalized_alias = ?",
                    Integer.class,
                    workspaceId,
                    normAlias
            );
            if ((skillHit != null && skillHit > 0) || (aliasHit != null && aliasHit > 0)) {
                throw new ApiException(HttpStatus.CONFLICT, "SKILL_CONFLICT", "别名已被其他技能占用: " + normAlias);
            }
        }

        String skillId = "skill_" + UUID.randomUUID().toString().replace("-", "");
        try {
            jdbcTemplate.update(
                    """
                    INSERT INTO skills (
                        skill_id, workspace_id, name, normalized_name, category,
                        description, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'published', NOW(), NOW())
                    """,
                    skillId,
                    workspaceId,
                    name,
                    normalizedName,
                    category,
                    request.description() == null ? "" : request.description()
            );
            for (Map.Entry<String, String> entry : normalizedToRawAlias.entrySet()) {
                jdbcTemplate.update(
                        """
                        INSERT INTO skill_aliases (
                            workspace_id, skill_id, alias, normalized_alias, source, created_at
                        ) VALUES (?, ?, ?, ?, 'manual', NOW())
                        """,
                        workspaceId,
                        skillId,
                        entry.getValue(),
                        entry.getKey()
                );
            }
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(HttpStatus.CONFLICT, "SKILL_CONFLICT", "规范名称或别名已被其他技能占用");
        }

        outboxPublisher.publishCatalog(
                workspaceId,
                "skill.created",
                "skill",
                skillId,
                Map.of("skill_id", skillId, "name", name, "category", category)
        );
        cacheService.evictWorkspaceGraphCaches(workspaceId);
        return Map.of("skill_id", skillId, "status", "published");
    }

    @Transactional
    public Map<String, Object> archiveSkill(String skillId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT skill_id, status FROM skills WHERE workspace_id = ? AND skill_id = ? LIMIT 1",
                workspaceId,
                skillId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "SKILL_NOT_FOUND", "技能不存在");
        }
        jdbcTemplate.update(
                "UPDATE skills SET status = 'archived', updated_at = NOW() WHERE workspace_id = ? AND skill_id = ?",
                workspaceId,
                skillId
        );
        outboxPublisher.publishCatalog(workspaceId, "skill.archived", "skill", skillId, Map.of("skill_id", skillId));
        cacheService.evictWorkspaceGraphCaches(workspaceId);
        return Map.of(
                "resource_type", "skill",
                "resource_id", skillId,
                "status", "archived"
        );
    }

    @Transactional
    public Map<String, Object> unarchiveSkill(String skillId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_EDIT);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT skill_id, status, merged_into_skill_id FROM skills WHERE workspace_id = ? AND skill_id = ? LIMIT 1",
                workspaceId,
                skillId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "SKILL_NOT_FOUND", "技能不存在");
        }
        Map<String, Object> row = rows.getFirst();
        if (!"archived".equals(row.get("status"))) {
            throw new ApiException(HttpStatus.CONFLICT, "SKILL_INVALID_TRANSITION", "技能当前未处于归档状态，无法取消归档");
        }
        if (row.get("merged_into_skill_id") != null) {
            throw new ApiException(HttpStatus.CONFLICT, "SKILL_INVALID_TRANSITION", "已合并的技能不能取消归档");
        }
        jdbcTemplate.update(
                "UPDATE skills SET status = 'published', updated_at = NOW() WHERE workspace_id = ? AND skill_id = ?",
                workspaceId,
                skillId
        );
        outboxPublisher.publishCatalog(workspaceId, "skill.unarchived", "skill", skillId, Map.of("skill_id", skillId));
        cacheService.evictWorkspaceGraphCaches(workspaceId);
        return Map.of(
                "resource_type", "skill",
                "resource_id", skillId,
                "status", "published"
        );
    }

    private static String normalizeSkillName(String raw) {
        return raw.trim().replaceAll("\\s+", " ").toLowerCase(Locale.ROOT);
    }

    private Map<String, List<String>> loadAliases(String workspaceId, List<String> skillIds) {
        String placeholders = String.join(",", Collections.nCopies(skillIds.size(), "?"));
        String sql = "SELECT skill_id, alias FROM skill_aliases WHERE workspace_id = ? AND skill_id IN ("
                + placeholders + ") ORDER BY alias ASC";
        List<Object> params = new ArrayList<>(skillIds.size() + 1);
        params.add(workspaceId);
        params.addAll(skillIds);

        Map<String, List<String>> map = new HashMap<>();
        jdbcTemplate.query(sql, rs -> {
            map.computeIfAbsent(rs.getString("skill_id"), k -> new ArrayList<>())
                    .add(rs.getString("alias"));
        }, params.toArray());
        return map;
    }
}
