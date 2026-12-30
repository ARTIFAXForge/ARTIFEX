package com.artifex.domain.datasources;

import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.outbox.OutboxPublisher;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.net.URI;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

@Service
public class DataSourceService {

    private static final Set<String> VALID_SOURCE_TYPES = Set.of(
            "recruitment_site", "manual_upload", "public_dataset", "enterprise_hr", "api", "crawler"
    );
    private static final Set<String> VALID_TRUST_LEVELS = Set.of("high", "medium", "low");

    private final JdbcTemplate jdbcTemplate;
    private final ObjectMapper objectMapper;
    private final OutboxPublisher outboxPublisher;

    public DataSourceService(
            JdbcTemplate jdbcTemplate,
            ObjectMapper objectMapper,
            OutboxPublisher outboxPublisher
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
        this.outboxPublisher = outboxPublisher;
    }

    public record EndpointInput(
            String endpointId,
            String name,
            String url,
            String endpointType,
            String fetchMode,
            Map<String, Object> scope,
            Integer priority,
            Boolean enabled
    ) {}

    public record UpsertDataSourceRequest(
            String name,
            String sourceType,
            String baseUrl,
            String license,
            String trustLevel,
            String description,
            List<String> allowedDomains,
            Boolean crawlEnabled,
            Integer crawlIntervalSeconds,
            List<EndpointInput> endpoints
    ) {}

    public PageResult<Map<String, Object>> list(int page, int pageSize, String sourceType) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();

        StringBuilder where = new StringBuilder(" WHERE workspace_id = ? ");
        List<Object> params = new ArrayList<>(List.of(workspaceId));
        if (sourceType != null && !sourceType.isBlank()) {
            where.append(" AND source_type = ? ");
            params.add(sourceType.trim());
        }

        Long totalObj = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM data_sources " + where,
                Long.class,
                params.toArray()
        );
        long total = totalObj == null ? 0L : totalObj;
        if (total == 0L) {
            return PageResult.of(List.of(), page, pageSize, 0L);
        }

        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT source_id, name, source_type, base_url, license, trust_level, description,
                       status, allowed_domains, crawl_enabled, crawl_interval_seconds,
                       active_profile_id, health_score, consecutive_failures,
                       last_probe_at, last_discovery_at, last_success_at, next_discovery_at,
                       archived_at, created_at, updated_at
                FROM data_sources
                """ + where + " ORDER BY created_at DESC, source_id ASC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );

        List<String> sourceIds = rows.stream().map(r -> String.valueOf(r.get("source_id"))).toList();
        Map<String, List<Map<String, Object>>> endpointsBySource = loadEndpoints(workspaceId, sourceIds);
        List<Map<String, Object>> items = rows.stream()
                .map(r -> formatDataSource(r, endpointsBySource.getOrDefault(String.valueOf(r.get("source_id")), List.of())))
                .toList();
        return PageResult.of(items, page, pageSize, total);
    }

    @Transactional
    public Map<String, Object> create(UpsertDataSourceRequest request) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        ValidatedInput input = validate(request);

        String sourceId = "src_" + UUID.randomUUID().toString().replace("-", "");
        try {
            jdbcTemplate.update(
                    """
                    INSERT INTO data_sources (
                        source_id, workspace_id, name, source_type, base_url, license,
                        trust_level, description, status, allowed_domains,
                        crawl_enabled, crawl_interval_seconds, health_score, consecutive_failures,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', CAST(? AS JSON), ?, ?, 1.0000, 0, NOW(), NOW())
                    """,
                    sourceId,
                    workspaceId,
                    input.name(),
                    input.sourceType(),
                    input.baseUrl(),
                    input.license(),
                    input.trustLevel(),
                    input.description(),
                    toJson(input.allowedDomains()),
                    input.crawlEnabled() ? 1 : 0,
                    input.crawlIntervalSeconds()
            );
            replaceEndpoints(workspaceId, sourceId, input.endpoints());
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(HttpStatus.CONFLICT, "DATA_SOURCE_ALREADY_EXISTS", "同名且同类型的数据源已存在");
        }
        outboxPublisher.publishCatalog(
                workspaceId,
                "data_source.created",
                "data_source",
                sourceId,
                Map.of("source_id", sourceId, "name", input.name(), "source_type", input.sourceType())
        );
        return loadById(workspaceId, sourceId);
    }

    @Transactional
    public Map<String, Object> update(String sourceId, UpsertDataSourceRequest request) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        ensureExists(workspaceId, sourceId);
        ValidatedInput input = validate(request);

        try {
            jdbcTemplate.update(
                    """
                    UPDATE data_sources
                    SET name = ?,
                        source_type = ?,
                        base_url = ?,
                        license = ?,
                        trust_level = ?,
                        description = ?,
                        allowed_domains = CAST(? AS JSON),
                        crawl_enabled = ?,
                        crawl_interval_seconds = ?,
                        updated_at = NOW()
                    WHERE workspace_id = ? AND source_id = ?
                    """,
                    input.name(),
                    input.sourceType(),
                    input.baseUrl(),
                    input.license(),
                    input.trustLevel(),
                    input.description(),
                    toJson(input.allowedDomains()),
                    input.crawlEnabled() ? 1 : 0,
                    input.crawlIntervalSeconds(),
                    workspaceId,
                    sourceId
            );
            replaceEndpoints(workspaceId, sourceId, input.endpoints());
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(HttpStatus.CONFLICT, "DATA_SOURCE_ALREADY_EXISTS", "同名且同类型的数据源或入口已存在");
        }
        outboxPublisher.publishCatalog(
                workspaceId,
                "data_source.updated",
                "data_source",
                sourceId,
                Map.of("source_id", sourceId, "name", input.name(), "source_type", input.sourceType())
        );
        return loadById(workspaceId, sourceId);
    }

    @Transactional
    public Map<String, Object> archive(String sourceId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Map<String, Object> existing = ensureExists(workspaceId, sourceId);
        String currentStatus = String.valueOf(existing.get("status"));
        if (!"archived".equals(currentStatus)) {
            jdbcTemplate.update(
                    """
                    UPDATE data_sources
                    SET status_before_archive = ?,
                        status = 'archived',
                        archived_at = NOW(),
                        updated_at = NOW()
                    WHERE workspace_id = ? AND source_id = ?
                    """,
                    currentStatus,
                    workspaceId,
                    sourceId
            );
        }
        return Map.of(
                "source_id", sourceId,
                "status", "archived",
                "affected_job_count", 0,
                "shared_job_count", 0
        );
    }

    @Transactional
    public Map<String, Object> unarchive(String sourceId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Map<String, Object> existing = ensureExists(workspaceId, sourceId);
        String currentStatus = String.valueOf(existing.get("status"));
        if (!"archived".equals(currentStatus)) {
            throw new ApiException(
                    HttpStatus.CONFLICT,
                    "DATA_SOURCE_INVALID_TRANSITION",
                    "数据源当前未处于归档状态，无法取消归档"
            );
        }
        String restoredStatus = existing.get("status_before_archive") == null
                ? "active"
                : String.valueOf(existing.get("status_before_archive"));
        jdbcTemplate.update(
                """
                UPDATE data_sources
                SET status = ?,
                    status_before_archive = NULL,
                    archived_at = NULL,
                    updated_at = NOW()
                WHERE workspace_id = ? AND source_id = ?
                """,
                restoredStatus,
                workspaceId,
                sourceId
        );
        return Map.of(
                "source_id", sourceId,
                "status", restoredStatus,
                "affected_job_count", 0,
                "shared_job_count", 0
        );
    }

    @Transactional
    public void delete(String sourceId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        ensureExists(workspaceId, sourceId);
        jdbcTemplate.update(
                "DELETE FROM data_source_endpoints WHERE workspace_id = ? AND source_id = ?",
                workspaceId,
                sourceId
        );
        jdbcTemplate.update(
                "DELETE FROM data_source_job_archive_states WHERE workspace_id = ? AND source_id = ?",
                workspaceId,
                sourceId
        );
        jdbcTemplate.update(
                "DELETE FROM data_sources WHERE workspace_id = ? AND source_id = ?",
                workspaceId,
                sourceId
        );
        outboxPublisher.publishCatalog(workspaceId, "data_source.deleted", "data_source", sourceId, Map.of("source_id", sourceId));
    }

    // -------------------------------------------------------------------------
    // Helpers
    // -------------------------------------------------------------------------

    private record ValidatedInput(
            String name,
            String sourceType,
            String baseUrl,
            String license,
            String trustLevel,
            String description,
            List<String> allowedDomains,
            boolean crawlEnabled,
            int crawlIntervalSeconds,
            List<EndpointInput> endpoints
    ) {}

    private ValidatedInput validate(UpsertDataSourceRequest request) {
        if (request == null || isBlank(request.name()) || isBlank(request.sourceType())) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "name 和 source_type 不能为空");
        }
        String name = request.name().trim();
        if (name.length() > 200) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "name 最长 200 字符");
        }
        String sourceType = request.sourceType().trim().toLowerCase(Locale.ROOT);
        if (!VALID_SOURCE_TYPES.contains(sourceType)) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "不支持的 source_type: " + sourceType);
        }
        String trustLevel = isBlank(request.trustLevel())
                ? "medium"
                : request.trustLevel().trim().toLowerCase(Locale.ROOT);
        if (!VALID_TRUST_LEVELS.contains(trustLevel)) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "不支持的 trust_level: " + trustLevel);
        }
        String baseUrl = isBlank(request.baseUrl()) ? null : request.baseUrl().trim();
        if (baseUrl != null) {
            validateHttpUrl(baseUrl, "base_url");
        }
        boolean crawlEnabled = Boolean.TRUE.equals(request.crawlEnabled());
        int crawlInterval = request.crawlIntervalSeconds() == null ? 3600 : request.crawlIntervalSeconds();
        if (crawlInterval < 60) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "DATA_SOURCE_CRAWL_CONFIG_INVALID", "crawl_interval_seconds 不能小于 60");
        }
        LinkedHashSet<String> domains = new LinkedHashSet<>();
        if (request.allowedDomains() != null) {
            for (String d : request.allowedDomains()) {
                if (!isBlank(d)) {
                    domains.add(d.trim().toLowerCase(Locale.ROOT));
                }
            }
        }
        List<EndpointInput> endpoints = request.endpoints() == null ? List.of() : request.endpoints();
        for (EndpointInput ep : endpoints) {
            if (ep == null || isBlank(ep.name()) || isBlank(ep.url())) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "DATA_SOURCE_CRAWL_CONFIG_INVALID", "每个入口必须包含 name 和 url");
            }
            validateHttpUrl(ep.url().trim(), "endpoint.url");
        }
        return new ValidatedInput(
                name,
                sourceType,
                baseUrl,
                isBlank(request.license()) ? null : request.license().trim(),
                trustLevel,
                request.description(),
                new ArrayList<>(domains),
                crawlEnabled,
                crawlInterval,
                endpoints
        );
    }

    private static void validateHttpUrl(String rawUrl, String field) {
        try {
            URI uri = URI.create(rawUrl);
            String scheme = uri.getScheme();
            if (scheme == null || (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme))
                    || uri.getHost() == null || uri.getHost().isBlank()) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "DATA_SOURCE_CRAWL_CONFIG_INVALID", field + " 必须是合法的 http/https URL");
            }
        } catch (IllegalArgumentException ex) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "DATA_SOURCE_CRAWL_CONFIG_INVALID", field + " 格式不合法");
        }
    }

    private void replaceEndpoints(String workspaceId, String sourceId, List<EndpointInput> endpoints) {
        jdbcTemplate.update(
                "DELETE FROM data_source_endpoints WHERE workspace_id = ? AND source_id = ?",
                workspaceId,
                sourceId
        );
        for (EndpointInput ep : endpoints) {
            String endpointId = isBlank(ep.endpointId())
                    ? "ep_" + UUID.randomUUID().toString().replace("-", "")
                    : ep.endpointId().trim();
            jdbcTemplate.update(
                    """
                    INSERT INTO data_source_endpoints (
                        endpoint_id, workspace_id, source_id, name, url,
                        endpoint_type, fetch_mode, scope_json, priority, enabled,
                        endpoint_status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, CAST(? AS JSON), ?, ?, 'pending', NOW(), NOW())
                    """,
                    endpointId,
                    workspaceId,
                    sourceId,
                    ep.name().trim(),
                    ep.url().trim(),
                    isBlank(ep.endpointType()) ? "auto" : ep.endpointType().trim(),
                    isBlank(ep.fetchMode()) ? "auto" : ep.fetchMode().trim(),
                    toJson(ep.scope() == null ? Map.of() : ep.scope()),
                    ep.priority() == null ? 100 : ep.priority(),
                    ep.enabled() == null || ep.enabled() ? 1 : 0
            );
        }
    }

    private Map<String, Object> ensureExists(String workspaceId, String sourceId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT source_id, status, status_before_archive FROM data_sources WHERE workspace_id = ? AND source_id = ? LIMIT 1",
                workspaceId,
                sourceId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "DATA_SOURCE_NOT_FOUND", "数据源不存在");
        }
        return rows.getFirst();
    }

    private Map<String, Object> loadById(String workspaceId, String sourceId) {
        Map<String, Object> row = jdbcTemplate.queryForMap(
                """
                SELECT source_id, name, source_type, base_url, license, trust_level, description,
                       status, allowed_domains, crawl_enabled, crawl_interval_seconds,
                       active_profile_id, health_score, consecutive_failures,
                       last_probe_at, last_discovery_at, last_success_at, next_discovery_at,
                       archived_at, created_at, updated_at
                FROM data_sources
                WHERE workspace_id = ? AND source_id = ?
                """,
                workspaceId,
                sourceId
        );
        List<Map<String, Object>> endpoints = loadEndpoints(workspaceId, List.of(sourceId))
                .getOrDefault(sourceId, List.of());
        return formatDataSource(row, endpoints);
    }

    private Map<String, List<Map<String, Object>>> loadEndpoints(String workspaceId, List<String> sourceIds) {
        if (sourceIds.isEmpty()) {
            return Map.of();
        }
        String placeholders = String.join(",", Collections.nCopies(sourceIds.size(), "?"));
        List<Object> params = new ArrayList<>(sourceIds.size() + 1);
        params.add(workspaceId);
        params.addAll(sourceIds);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT endpoint_id, source_id, name, url, endpoint_type, fetch_mode,
                       scope_json, priority, enabled, endpoint_status
                FROM data_source_endpoints
                WHERE workspace_id = ? AND source_id IN (
                """ + placeholders + ") ORDER BY priority ASC, endpoint_id ASC",
                params.toArray()
        );
        Map<String, List<Map<String, Object>>> map = new HashMap<>();
        for (Map<String, Object> r : rows) {
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("endpoint_id", r.get("endpoint_id"));
            item.put("name", r.get("name"));
            item.put("url", r.get("url"));
            item.put("endpoint_type", r.get("endpoint_type"));
            item.put("fetch_mode", r.get("fetch_mode"));
            item.put("scope", parseJsonMap(r.get("scope_json")));
            item.put("priority", r.get("priority"));
            item.put("enabled", toBool(r.get("enabled")));
            item.put("endpoint_status", r.get("endpoint_status"));
            map.computeIfAbsent(String.valueOf(r.get("source_id")), k -> new ArrayList<>()).add(item);
        }
        return map;
    }

    private Map<String, Object> formatDataSource(Map<String, Object> row, List<Map<String, Object>> endpoints) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("source_id", row.get("source_id"));
        out.put("name", row.get("name"));
        out.put("source_type", row.get("source_type"));
        out.put("base_url", row.get("base_url"));
        out.put("license", row.get("license"));
        out.put("trust_level", row.get("trust_level"));
        out.put("description", row.get("description"));
        out.put("status", row.get("status"));
        out.put("allowed_domains", parseStringList(row.get("allowed_domains")));
        out.put("crawl_enabled", toBool(row.get("crawl_enabled")));
        out.put("crawl_interval_seconds", row.get("crawl_interval_seconds"));
        out.put("active_profile_id", row.get("active_profile_id"));
        out.put("health_score", row.get("health_score") instanceof BigDecimal bd ? bd.doubleValue() : row.get("health_score"));
        out.put("consecutive_failures", row.get("consecutive_failures"));
        out.put("last_probe_at", row.get("last_probe_at"));
        out.put("last_discovery_at", row.get("last_discovery_at"));
        out.put("last_success_at", row.get("last_success_at"));
        out.put("next_discovery_at", row.get("next_discovery_at"));
        out.put("archived_at", row.get("archived_at"));
        out.put("endpoints", endpoints);
        return out;
    }

    private List<String> parseStringList(Object raw) {
        if (raw == null) return List.of();
        if (raw instanceof List<?> list) {
            return list.stream().map(String::valueOf).toList();
        }
        if (raw instanceof String s && !s.isBlank()) {
            try {
                return objectMapper.readValue(s, new TypeReference<>() {});
            } catch (Exception ignored) {
                return List.of();
            }
        }
        return List.of();
    }

    private Map<String, Object> parseJsonMap(Object raw) {
        if (raw == null) return Map.of();
        if (raw instanceof String s && !s.isBlank()) {
            try {
                return objectMapper.readValue(s, new TypeReference<>() {});
            } catch (Exception ignored) {
                return Map.of();
            }
        }
        return Map.of();
    }

    private String toJson(Object obj) {
        try {
            return objectMapper.writeValueAsString(obj);
        } catch (Exception ex) {
            return "{}";
        }
    }

    private static boolean toBool(Object val) {
        if (val instanceof Boolean b) return b;
        if (val instanceof Number n) return n.intValue() != 0;
        return false;
    }

    private static boolean isBlank(String s) {
        return s == null || s.isBlank();
    }
}
