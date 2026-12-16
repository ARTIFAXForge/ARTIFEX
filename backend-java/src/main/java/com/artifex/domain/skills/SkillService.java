package com.artifex.domain.skills;

import com.artifex.common.api.PageResult;
import com.artifex.common.context.WorkspaceContext;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

@Service
public class SkillService {

    private final SkillMapper skillMapper;
    private final JdbcTemplate jdbcTemplate;

    public SkillService(SkillMapper skillMapper, JdbcTemplate jdbcTemplate) {
        this.skillMapper = skillMapper;
        this.jdbcTemplate = jdbcTemplate;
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

    public PageResult<SkillItem> listSkills(
            int page,
            int pageSize,
            String keyword,
            String category,
            String status
    ) {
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
                    .like(SkillEntity::getNormalizedName, trimmed.toLowerCase()));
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
