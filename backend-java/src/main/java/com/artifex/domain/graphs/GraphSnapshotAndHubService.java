package com.artifex.domain.graphs;

import com.artifex.auth.SessionAuthFilter;
import com.artifex.auth.SessionPrincipal;
import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiException;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.outbox.OutboxPublisher;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.nio.charset.StandardCharsets;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Collection;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

/**
 * Implements the full graph exploration, facet, skill-hub, freshness, and snapshot
 * lifecycle endpoints on top of MySQL 8.4 and Neo4j.
 */
@Service
public class GraphSnapshotAndHubService {

    public static final int MAX_EXCLUDE_NODE_IDS = 500;
    public static final List<String> SNAPSHOT_SENSITIVE_FIELDS = List.of(
            "evidence_text", "source_url", "job_definition"
    );

    private static final Set<String> VALID_NODE_PREFIXES = Set.of(
            "job", "field", "skill", "evidence", "source"
    );

    private final JdbcTemplate jdbcTemplate;
    private final ObjectMapper objectMapper;
    private final OutboxPublisher outboxPublisher;

    public GraphSnapshotAndHubService(
            JdbcTemplate jdbcTemplate,
            ObjectMapper objectMapper,
            OutboxPublisher outboxPublisher
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
        this.outboxPublisher = outboxPublisher;
    }

    public record SnapshotCreateRequest(Boolean rebuild, String label) {}

    public record SnapshotExportOutcome(
            Map<String, Object> body,
            String etag
    ) {}

    // -------------------------------------------------------------------------
    // 1. Node Neighbors (GET /api/v1/graphs/nodes/{nodeId}/neighbors)
    // -------------------------------------------------------------------------

    public Map<String, Object> getNodeNeighbors(
            String nodeId,
            int hops,
            int limit,
            String cursor,
            List<String> nodeKinds,
            List<String> relTypes,
            Double minWeight,
            Double minConfidence,
            List<String> excludeNodeIds,
            String snapshotId,
            String orderBy
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();

        List<String> excludedList = excludeNodeIds == null ? List.of() : excludeNodeIds;
        if (excludedList.size() > MAX_EXCLUDE_NODE_IDS) {
            throw new ApiException(
                    HttpStatus.BAD_REQUEST,
                    "TOO_MANY_EXCLUDED_NODES",
                    "exclude_node_ids 最多 " + MAX_EXCLUDE_NODE_IDS + " 个，当前 " + excludedList.size() + " 个"
            );
        }

        ParsedNodeId parsed = parseNodeId(nodeId);
        int offset = parseOffsetCursor(cursor);

        Map<String, Map<String, Object>> allNodes;
        List<Map<String, Object>> allEdges;
        if (snapshotId != null && !snapshotId.isBlank()) {
            Map<String, Object> payload = loadSnapshotPayload(workspaceId, snapshotId);
            allNodes = indexNodes(extractList(payload.get("nodes")));
            allEdges = extractList(payload.get("edges"));
        } else {
            GraphMaterialized materialized = materializeGraphFromMysql(workspaceId);
            allNodes = materialized.nodesById();
            allEdges = materialized.edges();
        }

        Map<String, Object> center = allNodes.get(parsed.canonicalId());
        if (center == null) {
            throw new ApiException(HttpStatus.NOT_FOUND, "GRAPH_NODE_NOT_FOUND", "图节点不存在: " + nodeId);
        }

        Set<String> allowedKinds = normalizeSet(nodeKinds);
        Set<String> allowedRels = normalizeUpperSet(relTypes);
        Set<String> excludedSet = new HashSet<>(excludedList);

        // Build adjacency filtered by edge predicates
        Map<String, List<Map<String, Object>>> adj = new HashMap<>();
        List<Map<String, Object>> validEdges = new ArrayList<>();
        for (Map<String, Object> edge : allEdges) {
            if (!matchesEdgeFilter(edge, allowedRels, minWeight, minConfidence)) {
                continue;
            }
            String src = stringVal(edge.get("source"));
            String tgt = stringVal(edge.get("target"));
            if (src == null || tgt == null) {
                continue;
            }
            validEdges.add(edge);
            adj.computeIfAbsent(src, k -> new ArrayList<>()).add(edge);
            adj.computeIfAbsent(tgt, k -> new ArrayList<>()).add(edge);
        }

        // BFS up to `hops`
        Map<String, Integer> hopDistance = new HashMap<>();
        Map<String, Double> bestWeight = new HashMap<>();
        Map<String, Double> bestConfidence = new HashMap<>();
        Map<String, Set<String>> anchorRels = new HashMap<>();

        hopDistance.put(parsed.canonicalId(), 0);
        List<String> frontier = List.of(parsed.canonicalId());
        for (int hop = 1; hop <= hops && !frontier.isEmpty(); hop++) {
            List<String> nextFrontier = new ArrayList<>();
            for (String curr : frontier) {
                for (Map<String, Object> edge : adj.getOrDefault(curr, List.of())) {
                    String src = stringVal(edge.get("source"));
                    String tgt = stringVal(edge.get("target"));
                    String neighbor = curr.equals(src) ? tgt : src;
                    if (neighbor == null || neighbor.equals(parsed.canonicalId())) {
                        continue;
                    }
                    double w = doubleVal(edge.get("weight"), 1.0);
                    double c = doubleVal(edge.get("confidence"), 1.0);
                    String rel = stringVal(edge.get("rel_type"), stringVal(edge.get("type"), "RELATED"));
                    bestWeight.merge(neighbor, w, Math::max);
                    bestConfidence.merge(neighbor, c, Math::max);
                    anchorRels.computeIfAbsent(neighbor, k -> new LinkedHashSet<>()).add(rel);
                    if (!hopDistance.containsKey(neighbor)) {
                        hopDistance.put(neighbor, hop);
                        nextFrontier.add(neighbor);
                    }
                }
            }
            frontier = nextFrontier;
        }

        // Collect candidate neighbors matching node_kinds and not excluded
        List<Map<String, Object>> candidates = new ArrayList<>();
        for (Map.Entry<String, Integer> entry : hopDistance.entrySet()) {
            String nid = entry.getKey();
            if (nid.equals(parsed.canonicalId()) || excludedSet.contains(nid)) {
                continue;
            }
            Map<String, Object> node = allNodes.get(nid);
            if (node == null) {
                continue;
            }
            String kind = stringVal(node.get("kind"), stringVal(node.get("node_kind"), ""));
            if (!allowedKinds.isEmpty() && !allowedKinds.contains(kind.toLowerCase(Locale.ROOT))) {
                continue;
            }
            int degree = adj.getOrDefault(nid, List.of()).size();
            Map<String, Object> copy = new LinkedHashMap<>(node);
            copy.put("hop_distance", entry.getValue());
            copy.put("degree", degree);
            copy.put("anchor_rel_types", new ArrayList<>(anchorRels.getOrDefault(nid, Set.of())));
            copy.put("_sort_weight", bestWeight.getOrDefault(nid, 0.0));
            copy.put("_sort_confidence", bestConfidence.getOrDefault(nid, 0.0));
            candidates.add(copy);
        }

        String sortMode = orderBy == null ? "weight" : orderBy.trim().toLowerCase(Locale.ROOT);
        candidates.sort((a, b) -> {
            int cmp;
            if ("confidence".equals(sortMode)) {
                cmp = Double.compare((double) b.get("_sort_confidence"), (double) a.get("_sort_confidence"));
            } else if ("degree".equals(sortMode)) {
                cmp = Integer.compare((int) b.get("degree"), (int) a.get("degree"));
            } else {
                cmp = Double.compare((double) b.get("_sort_weight"), (double) a.get("_sort_weight"));
            }
            if (cmp != 0) return cmp;
            cmp = Integer.compare((int) a.get("hop_distance"), (int) b.get("hop_distance"));
            if (cmp != 0) return cmp;
            return String.valueOf(a.get("id")).compareTo(String.valueOf(b.get("id")));
        });

        int totalNeighbors = candidates.size();
        int from = Math.min(offset, totalNeighbors);
        int to = Math.min(from + limit, totalNeighbors);
        List<Map<String, Object>> pageNodes = new ArrayList<>();
        Set<String> visibleNodeIds = new HashSet<>(excludedSet);
        visibleNodeIds.add(parsed.canonicalId());
        for (int i = from; i < to; i++) {
            Map<String, Object> n = new LinkedHashMap<>(candidates.get(i));
            n.remove("_sort_weight");
            n.remove("_sort_confidence");
            String nid = String.valueOf(n.get("id"));
            visibleNodeIds.add(nid);
            pageNodes.add(n);
        }

        // Compute edges touching visible nodes (including excluded nodes so frontend stays connected)
        List<Map<String, Object>> pageEdges = new ArrayList<>();
        for (Map<String, Object> edge : validEdges) {
            String src = stringVal(edge.get("source"));
            String tgt = stringVal(edge.get("target"));
            if (visibleNodeIds.contains(src) && visibleNodeIds.contains(tgt)) {
                Map<String, Object> cleanEdge = new LinkedHashMap<>(edge);
                cleanEdge.remove("evidence_ids");
                cleanEdge.putIfAbsent("evidence_count", 0);
                pageEdges.add(cleanEdge);
            }
        }

        // Mark has_more_neighbors on each returned node
        for (Map<String, Object> n : pageNodes) {
            String nid = String.valueOf(n.get("id"));
            boolean hasMoreOutside = adj.getOrDefault(nid, List.of()).stream().anyMatch(e -> {
                String src = stringVal(e.get("source"));
                String tgt = stringVal(e.get("target"));
                String other = nid.equals(src) ? tgt : src;
                return other != null && !visibleNodeIds.contains(other);
            });
            n.put("has_more_neighbors", hasMoreOutside);
        }

        boolean hasMore = to < totalNeighbors;
        String nextCursor = hasMore ? encodeOffsetCursor(to) : null;

        Map<String, Object> truncation = new LinkedHashMap<>();
        truncation.put("returned_node_count", pageNodes.size());
        truncation.put("total_neighbor_count", totalNeighbors);
        truncation.put("returned_edge_count", pageEdges.size());
        truncation.put("has_more", hasMore);
        truncation.put("next_cursor", nextCursor);

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("center", center);
        out.put("nodes", pageNodes);
        out.put("edges", pageEdges);
        out.put("truncation", truncation);
        return out;
    }

    // -------------------------------------------------------------------------
    // 2. Graph Facets (GET /api/v1/graphs/facets) — OLAP facet semantics
    // -------------------------------------------------------------------------

    public Map<String, Object> getGraphFacets(
            String q,
            List<String> nodeKinds,
            List<String> relTypes,
            String field,
            String level,
            String category,
            Double minWeight,
            Double minConfidence,
            String snapshotId,
            List<String> requestedFacets
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();

        Map<String, Map<String, Object>> allNodes;
        List<Map<String, Object>> allEdges;
        if (snapshotId != null && !snapshotId.isBlank()) {
            Map<String, Object> payload = loadSnapshotPayload(workspaceId, snapshotId);
            allNodes = indexNodes(extractList(payload.get("nodes")));
            allEdges = extractList(payload.get("edges"));
        } else {
            GraphMaterialized materialized = materializeGraphFromMysql(workspaceId);
            allNodes = materialized.nodesById();
            allEdges = materialized.edges();
        }

        Set<String> facetSet = (requestedFacets == null || requestedFacets.isEmpty())
                ? Set.of("node_kind", "field", "level", "skill_category", "rel_type", "confidence_bucket")
                : normalizeSet(requestedFacets);

        Map<String, String> fieldLabels = loadFieldDisplayNames(workspaceId);
        List<Map<String, Object>> searchableNodes = allNodes.values().stream()
                .filter(n -> Set.of("job", "field", "skill")
                        .contains(stringVal(n.get("kind"), "").toLowerCase(Locale.ROOT)))
                .toList();

        String normalizedQ = (q == null || q.isBlank()) ? null : q.trim().toLowerCase(Locale.ROOT);
        Set<String> kindsFilter = normalizeSet(nodeKinds);
        Set<String> relsFilter = normalizeUpperSet(relTypes);

        List<Map<String, Object>> nodeKindCounts = facetSet.contains("node_kind")
                ? countNodeFacet(searchableNodes, normalizedQ, Set.of(), field, level, category, "node_kind", fieldLabels)
                : List.of();
        List<Map<String, Object>> fieldCounts = facetSet.contains("field")
                ? countNodeFacet(searchableNodes, normalizedQ, kindsFilter, null, level, category, "field", fieldLabels)
                : List.of();
        List<Map<String, Object>> levelCounts = facetSet.contains("level")
                ? countNodeFacet(searchableNodes, normalizedQ, kindsFilter, field, null, category, "level", fieldLabels)
                : List.of();
        List<Map<String, Object>> skillCatCounts = facetSet.contains("skill_category")
                ? countNodeFacet(searchableNodes, normalizedQ, kindsFilter, field, level, null, "skill_category", fieldLabels)
                : List.of();

        List<Map<String, Object>> relTypeCounts = facetSet.contains("rel_type")
                ? countEdgeFacet(allEdges, allNodes, Set.of(), field, level, category, minWeight, minConfidence, "rel_type")
                : List.of();
        List<Map<String, Object>> confBucketCounts = facetSet.contains("confidence_bucket")
                ? countEdgeFacet(allEdges, allNodes, relsFilter, field, level, category, minWeight, null, "confidence_bucket")
                : List.of();

        Map<String, Object> appliedFilters = new LinkedHashMap<>();
        appliedFilters.put("q", normalizedQ);
        appliedFilters.put("node_kinds", nodeKinds == null ? List.of("job", "field", "skill") : nodeKinds);
        appliedFilters.put("rel_types", relTypes == null ? List.of() : relTypes);
        appliedFilters.put("field", field);
        appliedFilters.put("level", level);
        appliedFilters.put("category", category);
        appliedFilters.put("min_weight", minWeight);
        appliedFilters.put("min_confidence", minConfidence);
        appliedFilters.put("snapshot_id", snapshotId);

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("node_kind", nodeKindCounts);
        out.put("field", fieldCounts);
        out.put("level", levelCounts);
        out.put("skill_category", skillCatCounts);
        out.put("rel_type", relTypeCounts);
        out.put("confidence_bucket", confBucketCounts);
        out.put("applied_filters", appliedFilters);
        return out;
    }

    // -------------------------------------------------------------------------
    // 3. Skill Hub (GET /api/v1/graphs/skills/{skillId})
    // -------------------------------------------------------------------------

    public Map<String, Object> getSkillHub(
            String skillId,
            String requirement,
            String field,
            String level,
            int jobLimit,
            int coOccurrenceLimit,
            boolean includeEvidence
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();

        List<Map<String, Object>> skillRows = jdbcTemplate.queryForList(
                """
                SELECT skill_id, name, normalized_name, category, description, status, merged_into_skill_id
                FROM skills
                WHERE workspace_id = ? AND skill_id = ?
                LIMIT 1
                """,
                workspaceId,
                skillId
        );
        if (skillRows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "SKILL_NOT_FOUND", "技能不存在: " + skillId);
        }
        Map<String, Object> skillRow = skillRows.getFirst();
        List<String> aliases = jdbcTemplate.queryForList(
                "SELECT alias FROM skill_aliases WHERE workspace_id = ? AND skill_id = ? ORDER BY alias ASC",
                String.class,
                workspaceId,
                skillId
        );

        Map<String, Object> skillMeta = new LinkedHashMap<>();
        skillMeta.put("skill_id", skillRow.get("skill_id"));
        skillMeta.put("skill_name", skillRow.get("name"));
        skillMeta.put("normalized_name", skillRow.get("normalized_name"));
        skillMeta.put("category", skillRow.get("category"));
        skillMeta.put("description", skillRow.get("description") == null ? "" : skillRow.get("description"));
        skillMeta.put("status", skillRow.get("status"));
        skillMeta.put("merged_into_skill_id", skillRow.get("merged_into_skill_id"));
        skillMeta.put("aliases", aliases);

        StringBuilder totalWhere = new StringBuilder(" WHERE j.workspace_id = ? AND j.status = 'published' ");
        List<Object> totalParams = new ArrayList<>(List.of(workspaceId));
        if (field != null && !field.isBlank()) {
            totalWhere.append(" AND j.field = ? ");
            totalParams.add(field);
        }
        if (level != null && !level.isBlank()) {
            totalWhere.append(" AND j.level = ? ");
            totalParams.add(level);
        }
        Long totalJobsObj = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM jobs j " + totalWhere,
                Long.class,
                totalParams.toArray()
        );
        long totalJobCount = totalJobsObj == null ? 0L : totalJobsObj;

        StringBuilder anchorWhere = new StringBuilder("""
                WHERE jvs.workspace_id = ?
                  AND jvs.skill_id = ?
                  AND j.status = 'published'
                """);
        List<Object> anchorParams = new ArrayList<>(List.of(workspaceId, skillId));
        if ("required".equalsIgnoreCase(requirement) || "preferred".equalsIgnoreCase(requirement)) {
            anchorWhere.append(" AND jvs.requirement_type = ? ");
            anchorParams.add(requirement.toLowerCase(Locale.ROOT));
        }
        if (field != null && !field.isBlank()) {
            anchorWhere.append(" AND j.field = ? ");
            anchorParams.add(field);
        }
        if (level != null && !level.isBlank()) {
            anchorWhere.append(" AND j.level = ? ");
            anchorParams.add(level);
        }

        String anchorFrom = """
                FROM job_version_skills jvs
                JOIN job_versions jv
                  ON jv.workspace_id = jvs.workspace_id
                 AND jv.job_version_id = jvs.job_version_id
                JOIN jobs j
                  ON j.workspace_id = jv.workspace_id
                 AND j.job_id = jv.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                LEFT JOIN occupation_fields ofld
                  ON ofld.workspace_id = j.workspace_id
                 AND ofld.code = j.field
                """;

        Map<String, Object> demandRow = jdbcTemplate.queryForMap(
                """
                SELECT COUNT(DISTINCT j.job_id) AS job_count,
                       SUM(CASE WHEN jvs.requirement_type = 'required' THEN 1 ELSE 0 END) AS required_job_count,
                       SUM(CASE WHEN jvs.requirement_type = 'preferred' THEN 1 ELSE 0 END) AS preferred_job_count,
                       AVG(jvs.weight) AS avg_weight
                """ + anchorFrom + anchorWhere,
                anchorParams.toArray()
        );
        long jobCount = toLong(demandRow.get("job_count"));
        long reqCount = toLong(demandRow.get("required_job_count"));
        long prefCount = toLong(demandRow.get("preferred_job_count"));
        double avgWeight = demandRow.get("avg_weight") instanceof Number n
                ? BigDecimal.valueOf(n.doubleValue()).setScale(4, RoundingMode.HALF_UP).doubleValue()
                : 0.0;
        double coverageRate = totalJobCount > 0
                ? BigDecimal.valueOf((double) jobCount / totalJobCount).setScale(4, RoundingMode.HALF_UP).doubleValue()
                : 0.0;

        Map<String, Object> demand = new LinkedHashMap<>();
        demand.put("job_count", jobCount);
        demand.put("required_job_count", reqCount);
        demand.put("preferred_job_count", prefCount);
        demand.put("total_job_count", totalJobCount);
        demand.put("coverage_rate", coverageRate);
        demand.put("avg_weight", avgWeight);

        List<Map<String, Object>> byField = jdbcTemplate.queryForList(
                """
                SELECT j.field AS code,
                       COALESCE(ofld.display_name, j.field) AS label,
                       COUNT(DISTINCT j.job_id) AS count
                """ + anchorFrom + anchorWhere
                        + " GROUP BY j.field, ofld.display_name ORDER BY count DESC, j.field ASC ",
                anchorParams.toArray()
        );

        List<Map<String, Object>> byLevel = jdbcTemplate.queryForList(
                """
                SELECT j.level AS level,
                       COUNT(DISTINCT j.job_id) AS count
                """ + anchorFrom + anchorWhere
                        + " GROUP BY j.level ORDER BY count DESC, j.level ASC ",
                anchorParams.toArray()
        );

        List<Object> jobQueryParams = new ArrayList<>(anchorParams);
        jobQueryParams.add(jobLimit);
        List<Map<String, Object>> jobs = jdbcTemplate.queryForList(
                """
                SELECT j.job_id,
                       jv.job_name,
                       j.field,
                       COALESCE(ofld.display_name, j.field) AS field_name,
                       j.level,
                       jvs.requirement_type,
                       jvs.weight,
                       jvs.confidence
                """ + anchorFrom + anchorWhere
                        + " ORDER BY jvs.weight DESC, j.updated_at DESC LIMIT ? ",
                jobQueryParams.toArray()
        );

        // Co-occurring skills via self-join (HAVING co_count >= 2)
        List<Object> coParams = new ArrayList<>(anchorParams);
        coParams.add(coOccurrenceLimit);
        List<Map<String, Object>> coOccurring = jdbcTemplate.queryForList(
                """
                SELECT peer.skill_id,
                       ps.name AS skill_name,
                       ps.category,
                       COUNT(DISTINCT jvs.job_version_id) AS co_occurrence_count
                """ + anchorFrom
                        + """
                        JOIN job_version_skills peer
                          ON peer.workspace_id = jvs.workspace_id
                         AND peer.job_version_id = jvs.job_version_id
                         AND peer.skill_id <> jvs.skill_id
                        JOIN skills ps
                          ON ps.workspace_id = peer.workspace_id
                         AND ps.skill_id = peer.skill_id
                        """
                        + anchorWhere
                        + """
                         GROUP BY peer.skill_id, ps.name, ps.category
                         HAVING COUNT(DISTINCT jvs.job_version_id) >= 2
                         ORDER BY co_occurrence_count DESC, ps.name ASC
                         LIMIT ?
                        """,
                coParams.toArray()
        );

        List<Map<String, Object>> evidencePreview = List.of();
        if (includeEvidence) {
            evidencePreview = jdbcTemplate.queryForList(
                    """
                    SELECT DISTINCT e.evidence_id,
                           e.segment_id,
                           e.text_span,
                           j.job_id,
                           jv.job_name,
                           e.created_at
                    """ + anchorFrom
                            + """
                            JOIN job_skill_evidences jse
                              ON jse.workspace_id = jvs.workspace_id
                             AND jse.job_version_skill_id = jvs.job_version_skill_id
                            JOIN evidences e
                              ON e.workspace_id = jse.workspace_id
                             AND e.evidence_id = jse.evidence_id
                            """
                            + anchorWhere
                            + " ORDER BY e.created_at DESC LIMIT 5 ",
                    anchorParams.toArray()
            );
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("skill", skillMeta);
        out.put("demand", demand);
        out.put("by_field", byField);
        out.put("by_level", byLevel);
        out.put("jobs", jobs);
        out.put("co_occurring_skills", coOccurring);
        out.put("evidence_preview", evidencePreview);
        return out;
    }

    // -------------------------------------------------------------------------
    // 4. Graph Freshness (GET /api/v1/graphs/freshness)
    // -------------------------------------------------------------------------

    public Map<String, Object> getFreshness(boolean includeFailures, int failureLimit) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();

        Map<String, Object> agg = jdbcTemplate.queryForMap(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status = 'synced' AND synced_revision_no >= desired_revision_no THEN 1 ELSE 0 END), 0) AS synced_count,
                    COALESCE(SUM(CASE WHEN status = 'pending' OR (status <> 'failed' AND synced_revision_no < desired_revision_no) THEN 1 ELSE 0 END), 0) AS pending_count,
                    COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_count,
                    COALESCE(MAX(GREATEST(desired_revision_no - synced_revision_no, 0)), 0) AS max_revision_lag,
                    MIN(CASE WHEN status = 'pending' OR synced_revision_no < desired_revision_no THEN updated_at ELSE NULL END) AS oldest_pending_since,
                    MAX(last_synced_at) AS last_synced_at
                FROM graph_projection_states
                WHERE workspace_id = ? AND resource_type = 'job'
                """,
                workspaceId
        );

        long synced = toLong(agg.get("synced_count"));
        long pending = toLong(agg.get("pending_count"));
        long failed = toLong(agg.get("failed_count"));
        String overall;
        if (failed > 0) {
            overall = "degraded";
        } else if (pending > 0) {
            overall = "lagging";
        } else if (synced > 0) {
            overall = "synced";
        } else {
            overall = "empty";
        }

        List<Map<String, Object>> failures = List.of();
        if (includeFailures) {
            failures = jdbcTemplate.queryForList(
                    """
                    SELECT resource_id, desired_revision_no, synced_revision_no,
                           retry_count, next_retry_at, updated_at, last_error
                    FROM graph_projection_states
                    WHERE workspace_id = ? AND resource_type = 'job' AND status = 'failed'
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    workspaceId,
                    failureLimit
            );
        }

        List<Map<String, Object>> latestSnapRows = jdbcTemplate.queryForList(
                """
                SELECT snapshot_id, created_at, status
                FROM graph_snapshots
                WHERE workspace_id = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                workspaceId
        );
        Map<String, Object> latestSnapshot = latestSnapRows.isEmpty() ? null : latestSnapRows.getFirst();

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("as_of", Instant.now());
        out.put("overall", overall);
        out.put("synced_count", synced);
        out.put("pending_count", pending);
        out.put("failed_count", failed);
        out.put("max_revision_lag", toLong(agg.get("max_revision_lag")));
        out.put("oldest_pending_since", agg.get("oldest_pending_since"));
        out.put("last_synced_at", agg.get("last_synced_at"));
        out.put("failures", failures);
        out.put("latest_snapshot", latestSnapshot);
        return out;
    }

    // -------------------------------------------------------------------------
    // 5. Graph Snapshots CRUD & Export
    // -------------------------------------------------------------------------

    @Transactional
    public Map<String, Object> createSnapshot(SnapshotCreateRequest request) {
        WorkspacePermissions.require(WorkspacePermissions.KNOWLEDGE_REBUILD);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        boolean rebuild = request != null && Boolean.TRUE.equals(request.rebuild());
        String label = request == null ? null : request.label();
        if (label != null && label.length() > 200) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "快照标签最长 200 字符");
        }

        Instant startedAt = Instant.now();
        GraphMaterialized materialized = materializeGraphFromMysql(workspaceId);
        List<Map<String, Object>> nodes = new ArrayList<>(materialized.nodesById().values());
        List<Map<String, Object>> edges = materialized.edges();
        Instant completedAt = Instant.now();

        long jobCount = nodes.stream().filter(n -> "job".equals(n.get("kind"))).count();
        long skillCount = nodes.stream().filter(n -> "skill".equals(n.get("kind"))).count();
        long fieldCount = nodes.stream().filter(n -> "field".equals(n.get("kind"))).count();
        long evidenceCount = nodes.stream().filter(n -> "evidence".equals(n.get("kind"))).count();
        long sourceCount = nodes.stream().filter(n -> "source".equals(n.get("kind"))).count();
        long edgeCount = edges.size();

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("nodes", nodes);
        payload.put("edges", edges);

        String snapshotId = "gsnap_" + UUID.randomUUID().toString().replace("-", "");
        jdbcTemplate.update(
                """
                INSERT INTO graph_snapshots (
                    snapshot_id, workspace_id, label,
                    job_count, skill_count, field_count, evidence_count, source_count, edge_count,
                    payload, created_at, rebuild_started_at, rebuild_completed_at, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CAST(? AS JSON), ?, ?, ?, 'ready')
                """,
                snapshotId,
                workspaceId,
                label,
                jobCount,
                skillCount,
                fieldCount,
                evidenceCount,
                sourceCount,
                edgeCount,
                toJson(payload),
                Timestamp.from(completedAt),
                rebuild ? Timestamp.from(startedAt) : null,
                rebuild ? Timestamp.from(completedAt) : null
        );

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("snapshot_id", snapshotId);
        out.put("label", label);
        out.put("job_count", jobCount);
        out.put("skill_count", skillCount);
        out.put("field_count", fieldCount);
        out.put("evidence_count", evidenceCount);
        out.put("source_count", sourceCount);
        out.put("edge_count", edgeCount);
        out.put("created_at", completedAt);
        out.put("rebuild_performed", rebuild);
        return out;
    }

    public Map<String, Object> listSnapshots(
            int page,
            int pageSize,
            String status,
            String labelContains,
            Instant createdAfter,
            Instant createdBefore,
            String orderBy,
            String order
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();

        StringBuilder where = new StringBuilder(" WHERE workspace_id = ? ");
        List<Object> params = new ArrayList<>(List.of(workspaceId));
        if (status != null && !status.isBlank()) {
            where.append(" AND status = ? ");
            params.add(status);
        }
        if (labelContains != null && !labelContains.isBlank()) {
            where.append(" AND LOWER(COALESCE(label, '')) LIKE ? ");
            params.add("%" + labelContains.trim().toLowerCase(Locale.ROOT) + "%");
        }
        if (createdAfter != null) {
            where.append(" AND created_at >= ? ");
            params.add(Timestamp.from(createdAfter));
        }
        if (createdBefore != null) {
            where.append(" AND created_at <= ? ");
            params.add(Timestamp.from(createdBefore));
        }

        Long totalObj = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM graph_snapshots " + where,
                Long.class,
                params.toArray()
        );
        long total = totalObj == null ? 0L : totalObj;

        String orderCol = switch (orderBy == null ? "created_at" : orderBy) {
            case "job_count" -> "job_count";
            case "edge_count" -> "edge_count";
            default -> "created_at";
        };
        String dir = "asc".equalsIgnoreCase(order) ? "ASC" : "DESC";

        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT snapshot_id, label, status, job_count, skill_count, field_count,
                       evidence_count, source_count, edge_count,
                       created_at, rebuild_started_at, rebuild_completed_at
                FROM graph_snapshots
                """ + where + " ORDER BY " + orderCol + " " + dir + ", snapshot_id ASC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );

        List<Map<String, Object>> items = rows.stream().map(this::formatSnapshotSummary).toList();
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("items", items);
        out.put("page", page);
        out.put("page_size", pageSize);
        out.put("total", total);
        out.put("has_more", (long) page * pageSize < total);
        return out;
    }

    public Map<String, Object> getSnapshotDetail(String snapshotId) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT snapshot_id, label, status, job_count, skill_count, field_count,
                       evidence_count, source_count, edge_count, payload,
                       OCTET_LENGTH(CAST(payload AS CHAR)) AS payload_bytes,
                       created_at, rebuild_started_at, rebuild_completed_at
                FROM graph_snapshots
                WHERE workspace_id = ? AND snapshot_id = ?
                LIMIT 1
                """,
                workspaceId,
                snapshotId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "SNAPSHOT_NOT_FOUND", "图谱快照不存在: " + snapshotId);
        }
        Map<String, Object> row = rows.getFirst();
        Map<String, Object> out = new LinkedHashMap<>(formatSnapshotSummary(row));
        Map<String, Object> payload = parseJsonMap(row.get("payload"));
        List<Map<String, Object>> nodes = extractList(payload.get("nodes"));
        List<Map<String, Object>> edges = extractList(payload.get("edges"));

        Map<String, Long> byKind = new LinkedHashMap<>();
        for (Map<String, Object> n : nodes) {
            String k = stringVal(n.get("kind"), "unknown");
            byKind.merge(k, 1L, Long::sum);
        }
        Map<String, Long> byRel = new LinkedHashMap<>();
        for (Map<String, Object> e : edges) {
            String r = stringVal(e.get("rel_type"), stringVal(e.get("type"), "UNKNOWN"));
            byRel.merge(r, 1L, Long::sum);
        }

        out.put("failure_reason", null);
        out.put("composition", Map.of(
                "by_node_kind", toShares(byKind, nodes.size(), "kind"),
                "by_rel_type", toShares(byRel, edges.size(), "rel_type")
        ));
        out.put("payload_bytes", toLong(row.get("payload_bytes")));
        out.put("export_href", "/api/v1/graphs/snapshots/" + snapshotId + "/export");
        return out;
    }

    @Transactional
    public void deleteSnapshot(String snapshotId, String requestId) {
        WorkspacePermissions.require(WorkspacePermissions.KNOWLEDGE_REBUILD);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT snapshot_id, label, status FROM graph_snapshots WHERE workspace_id = ? AND snapshot_id = ? LIMIT 1",
                workspaceId,
                snapshotId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "SNAPSHOT_NOT_FOUND", "图谱快照不存在: " + snapshotId);
        }
        String status = stringVal(rows.getFirst().get("status"), "ready");
        if ("building".equalsIgnoreCase(status)) {
            throw new ApiException(HttpStatus.CONFLICT, "SNAPSHOT_BUILDING", "快照仍在构建中，不能删除");
        }
        jdbcTemplate.update(
                "DELETE FROM graph_snapshots WHERE workspace_id = ? AND snapshot_id = ?",
                workspaceId,
                snapshotId
        );
        SessionPrincipal principal = WorkspaceContext.getPrincipal();
        jdbcTemplate.update(
                """
                INSERT INTO audit_logs (
                    audit_id, workspace_id, actor_type, actor_id, action,
                    resource_type, resource_id, before_data, request_id, created_at
                ) VALUES (?, ?, ?, ?, 'graph_snapshot.delete', 'graph_snapshot', ?, CAST(? AS JSON), ?, NOW())
                """,
                "audit_" + UUID.randomUUID().toString().replace("-", ""),
                workspaceId,
                principal == null ? "system" : principal.authKind(),
                principal == null ? "system" : principal.actorId(),
                snapshotId,
                toJson(rows.getFirst()),
                requestId
        );
        outboxPublisher.publishAudit(
                workspaceId,
                "graph_snapshot.deleted",
                "graph_snapshot",
                snapshotId,
                Map.of("snapshot_id", snapshotId)
        );
    }

    public SnapshotExportOutcome exportSnapshot(
            String snapshotId,
            List<String> include,
            String part,
            String cursor,
            int limit
    ) {
        WorkspacePermissions.require(WorkspacePermissions.CATALOG_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();

        Set<String> requestedSet = include == null ? Set.of() : new HashSet<>(include);
        List<String> requested = SNAPSHOT_SENSITIVE_FIELDS.stream()
                .filter(requestedSet::contains)
                .toList();
        boolean mayReadSensitive = WorkspacePermissions.hasPermission(WorkspacePermissions.DATA_MANAGE);
        List<String> granted = mayReadSensitive ? requested : List.of();
        List<String> redacted = mayReadSensitive ? List.of() : requested;
        List<String> omitted = SNAPSHOT_SENSITIVE_FIELDS.stream()
                .filter(f -> !requestedSet.contains(f))
                .toList();

        String normalizedPart = (part == null || part.isBlank()) ? "all" : part.trim().toLowerCase(Locale.ROOT);
        int offset = parseOffsetCursor(cursor);

        String includeHash = SessionAuthFilter.sha256Hex(String.join(",", granted)).substring(0, 12);
        String etag = "W/\"" + snapshotId + ":" + normalizedPart + ":" + (cursor == null ? "" : cursor) + ":" + includeHash + "\"";

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT snapshot_id, label, job_count, skill_count, field_count,
                       evidence_count, source_count, edge_count, payload, created_at
                FROM graph_snapshots
                WHERE workspace_id = ? AND snapshot_id = ?
                LIMIT 1
                """,
                workspaceId,
                snapshotId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "SNAPSHOT_NOT_FOUND", "图谱快照不存在: " + snapshotId);
        }
        Map<String, Object> row = rows.getFirst();
        Map<String, Object> payload = parseJsonMap(row.get("payload"));
        List<Map<String, Object>> allNodes = extractList(payload.get("nodes"));
        List<Map<String, Object>> allEdges = extractList(payload.get("edges"));

        Set<String> grantedSet = new HashSet<>(granted);
        List<Map<String, Object>> returnedNodes = List.of();
        List<Map<String, Object>> returnedEdges = List.of();
        String nextCursor = null;
        boolean hasMore = false;

        if ("nodes".equals(normalizedPart)) {
            int from = Math.min(offset, allNodes.size());
            int to = Math.min(from + limit, allNodes.size());
            returnedNodes = allNodes.subList(from, to).stream().map(n -> sanitizeNode(n, grantedSet)).toList();
            hasMore = to < allNodes.size();
            nextCursor = hasMore ? encodeOffsetCursor(to) : null;
        } else if ("edges".equals(normalizedPart)) {
            int from = Math.min(offset, allEdges.size());
            int to = Math.min(from + limit, allEdges.size());
            returnedEdges = allEdges.subList(from, to);
            hasMore = to < allEdges.size();
            nextCursor = hasMore ? encodeOffsetCursor(to) : null;
        } else {
            int nodeEnd = Math.min(limit, allNodes.size());
            int edgeEnd = Math.min(limit, allEdges.size());
            returnedNodes = allNodes.subList(0, nodeEnd).stream().map(n -> sanitizeNode(n, grantedSet)).toList();
            returnedEdges = allEdges.subList(0, edgeEnd);
            hasMore = nodeEnd < allNodes.size() || edgeEnd < allEdges.size();
        }

        Map<String, Object> stats = new LinkedHashMap<>();
        stats.put("job_count", toLong(row.get("job_count")));
        stats.put("skill_count", toLong(row.get("skill_count")));
        stats.put("field_count", toLong(row.get("field_count")));
        stats.put("evidence_count", toLong(row.get("evidence_count")));
        stats.put("source_count", toLong(row.get("source_count")));
        stats.put("edge_count", toLong(row.get("edge_count")));

        Map<String, Object> pageInfo = new LinkedHashMap<>();
        pageInfo.put("returned_node_count", returnedNodes.size());
        pageInfo.put("returned_edge_count", returnedEdges.size());
        pageInfo.put("total_node_count", allNodes.size());
        pageInfo.put("total_edge_count", allEdges.size());
        pageInfo.put("next_cursor", nextCursor);
        pageInfo.put("has_more", hasMore);

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("snapshot_id", snapshotId);
        out.put("label", row.get("label"));
        out.put("created_at", row.get("created_at"));
        out.put("part", normalizedPart);
        out.put("included", granted);
        out.put("omitted", omitted);
        out.put("redacted_fields", redacted);
        out.put("nodes", returnedNodes);
        out.put("edges", returnedEdges);
        out.put("stats", stats);
        out.put("page", pageInfo);
        return new SnapshotExportOutcome(out, etag);
    }

    // -------------------------------------------------------------------------
    // Helpers
    // -------------------------------------------------------------------------

    private record ParsedNodeId(String kind, String businessId, String canonicalId) {}

    private record GraphMaterialized(
            Map<String, Map<String, Object>> nodesById,
            List<Map<String, Object>> edges
    ) {}

    private ParsedNodeId parseNodeId(String raw) {
        if (raw == null || !raw.contains(":")) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_NODE_ID", "无效的节点 ID，应形如 job:<id>: " + raw);
        }
        int idx = raw.indexOf(':');
        String kind = raw.substring(0, idx).trim().toLowerCase(Locale.ROOT);
        String businessId = raw.substring(idx + 1).trim();
        if (!VALID_NODE_PREFIXES.contains(kind) || businessId.isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_NODE_ID", "不支持的节点类型或空 ID: " + raw);
        }
        return new ParsedNodeId(kind, businessId, kind + ":" + businessId);
    }

    private int parseOffsetCursor(String cursor) {
        if (cursor == null || cursor.isBlank()) {
            return 0;
        }
        try {
            String decoded = new String(Base64.getUrlDecoder().decode(cursor), StandardCharsets.UTF_8);
            if (decoded.startsWith("off:")) {
                int val = Integer.parseInt(decoded.substring(4));
                if (val >= 0) return val;
            }
        } catch (Exception ignored) {
            // Try plain integer fallback
            try {
                int val = Integer.parseInt(cursor.trim());
                if (val >= 0) return val;
            } catch (NumberFormatException ignored2) {
                // fall through
            }
        }
        throw new ApiException(HttpStatus.BAD_REQUEST, "INVALID_CURSOR", "无效的分页游标: " + cursor);
    }

    private static String encodeOffsetCursor(int offset) {
        return Base64.getUrlEncoder().withoutPadding()
                .encodeToString(("off:" + offset).getBytes(StandardCharsets.UTF_8));
    }

    private GraphMaterialized materializeGraphFromMysql(String workspaceId) {
        Map<String, Map<String, Object>> nodes = new LinkedHashMap<>();
        List<Map<String, Object>> edges = new ArrayList<>();

        List<Map<String, Object>> fields = jdbcTemplate.queryForList(
                "SELECT code, display_name, description, status FROM occupation_fields WHERE workspace_id = ? AND status = 'published'",
                workspaceId
        );
        for (Map<String, Object> f : fields) {
            String code = stringVal(f.get("code"));
            if (code == null) continue;
            Map<String, Object> node = new LinkedHashMap<>();
            node.put("id", "field:" + code);
            node.put("kind", "field");
            node.put("code", code);
            node.put("label", f.get("display_name") == null ? code : f.get("display_name"));
            node.put("status", f.get("status"));
            nodes.put("field:" + code, node);
        }

        List<Map<String, Object>> jobs = jdbcTemplate.queryForList(
                """
                SELECT j.job_id, jv.job_version_id, jv.job_name, j.normalized_name,
                       jv.definition, j.field, j.level, j.status, jv.confidence
                FROM jobs j
                JOIN job_versions jv
                  ON jv.workspace_id = j.workspace_id
                 AND jv.job_id = j.job_id
                 AND jv.version = COALESCE(j.published_version, j.current_version)
                WHERE j.workspace_id = ? AND j.status = 'published'
                """,
                workspaceId
        );
        Map<String, String> jvToJobId = new HashMap<>();
        for (Map<String, Object> j : jobs) {
            String jobId = stringVal(j.get("job_id"));
            String jvId = stringVal(j.get("job_version_id"));
            String fieldCode = stringVal(j.get("field"));
            if (jobId == null) continue;
            if (jvId != null) {
                jvToJobId.put(jvId, jobId);
            }
            Map<String, Object> node = new LinkedHashMap<>();
            node.put("id", "job:" + jobId);
            node.put("kind", "job");
            node.put("job_id", jobId);
            node.put("label", j.get("job_name"));
            node.put("normalized_name", j.get("normalized_name"));
            node.put("definition", j.get("definition"));
            node.put("field", fieldCode);
            node.put("level", j.get("level"));
            node.put("status", j.get("status"));
            node.put("confidence", j.get("confidence"));
            nodes.put("job:" + jobId, node);

            if (fieldCode != null && !fieldCode.isBlank()) {
                nodes.computeIfAbsent("field:" + fieldCode, k -> {
                    Map<String, Object> fn = new LinkedHashMap<>();
                    fn.put("id", k);
                    fn.put("kind", "field");
                    fn.put("code", fieldCode);
                    fn.put("label", fieldCode);
                    return fn;
                });
                Map<String, Object> e = new LinkedHashMap<>();
                e.put("edge_id", "btf:" + jobId + ":" + fieldCode);
                e.put("rel_type", "BELONGS_TO_FIELD");
                e.put("source", "job:" + jobId);
                e.put("target", "field:" + fieldCode);
                e.put("weight", 1.0);
                e.put("confidence", 1.0);
                e.put("evidence_count", 0);
                edges.add(e);
            }
        }

        List<Map<String, Object>> skills = jdbcTemplate.queryForList(
                "SELECT skill_id, name, normalized_name, category, description, status FROM skills WHERE workspace_id = ? AND status = 'published'",
                workspaceId
        );
        for (Map<String, Object> s : skills) {
            String sid = stringVal(s.get("skill_id"));
            if (sid == null) continue;
            Map<String, Object> node = new LinkedHashMap<>();
            node.put("id", "skill:" + sid);
            node.put("kind", "skill");
            node.put("skill_id", sid);
            node.put("label", s.get("name"));
            node.put("normalized_name", s.get("normalized_name"));
            node.put("category", s.get("category"));
            node.put("description", s.get("description"));
            node.put("status", s.get("status"));
            nodes.put("skill:" + sid, node);
        }

        if (!jvToJobId.isEmpty()) {
            List<Map<String, Object>> jvsRows = jdbcTemplate.queryForList(
                    """
                    SELECT jvs.job_version_skill_id, jvs.job_version_id, jvs.skill_id,
                           jvs.requirement_type, jvs.weight, jvs.confidence
                    FROM job_version_skills jvs
                    WHERE jvs.workspace_id = ?
                    """,
                    workspaceId
            );
            for (Map<String, Object> r : jvsRows) {
                String jobId = jvToJobId.get(stringVal(r.get("job_version_id")));
                String skillId = stringVal(r.get("skill_id"));
                if (jobId == null || skillId == null || !nodes.containsKey("skill:" + skillId)) {
                    continue;
                }
                String relType = "required".equalsIgnoreCase(stringVal(r.get("requirement_type")))
                        ? "REQUIRES" : "PREFERS";
                Map<String, Object> e = new LinkedHashMap<>();
                e.put("edge_id", r.get("job_version_skill_id"));
                e.put("rel_type", relType);
                e.put("source", "job:" + jobId);
                e.put("target", "skill:" + skillId);
                e.put("weight", r.get("weight"));
                e.put("confidence", r.get("confidence"));
                e.put("evidence_count", 0);
                edges.add(e);
            }
        }

        return new GraphMaterialized(nodes, edges);
    }

    private Map<String, Object> loadSnapshotPayload(String workspaceId, String snapshotId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT payload FROM graph_snapshots WHERE workspace_id = ? AND snapshot_id = ? LIMIT 1",
                workspaceId,
                snapshotId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "SNAPSHOT_NOT_FOUND", "图谱快照不存在: " + snapshotId);
        }
        return parseJsonMap(rows.getFirst().get("payload"));
    }

    private Map<String, String> loadFieldDisplayNames(String workspaceId) {
        Map<String, String> map = new HashMap<>();
        jdbcTemplate.query(
                "SELECT code, display_name FROM occupation_fields WHERE workspace_id = ?",
                rs -> {
                    map.put(rs.getString("code"), rs.getString("display_name"));
                },
                workspaceId
        );
        return map;
    }

    private List<Map<String, Object>> countNodeFacet(
            List<Map<String, Object>> nodes,
            String q,
            Set<String> nodeKinds,
            String field,
            String level,
            String category,
            String facet,
            Map<String, String> fieldLabels
    ) {
        Map<String, Long> counts = new HashMap<>();
        for (Map<String, Object> n : nodes) {
            String kind = stringVal(n.get("kind"), "").toLowerCase(Locale.ROOT);
            if (!nodeKinds.isEmpty() && !nodeKinds.contains(kind)) continue;

            if ("job".equals(kind)) {
                if (category != null && !category.isBlank()) continue;
                if (field != null && !field.isBlank() && !field.equals(n.get("field"))) continue;
                if (level != null && !level.isBlank() && !level.equals(n.get("level"))) continue;
                if (q != null && !matchesText(q, n.get("label"), n.get("normalized_name"), n.get("definition"))) continue;
                String val = switch (facet) {
                    case "node_kind" -> "Job";
                    case "field" -> stringVal(n.get("field"));
                    case "level" -> stringVal(n.get("level"));
                    default -> null;
                };
                if (val != null) counts.merge(val, 1L, Long::sum);
            } else if ("field".equals(kind)) {
                if ((category != null && !category.isBlank()) || (level != null && !level.isBlank())) continue;
                if (field != null && !field.isBlank() && !field.equals(n.get("code"))) continue;
                if (q != null && !matchesText(q, n.get("code"), n.get("label"))) continue;
                String val = switch (facet) {
                    case "node_kind" -> "Field";
                    case "field" -> stringVal(n.get("code"));
                    default -> null;
                };
                if (val != null) counts.merge(val, 1L, Long::sum);
            } else if ("skill".equals(kind)) {
                if ((field != null && !field.isBlank()) || (level != null && !level.isBlank())) continue;
                if (category != null && !category.isBlank() && !category.equals(n.get("category"))) continue;
                if (q != null && !matchesText(q, n.get("label"), n.get("normalized_name"), n.get("description"))) continue;
                String val = switch (facet) {
                    case "node_kind" -> "Skill";
                    case "skill_category" -> stringVal(n.get("category"));
                    default -> null;
                };
                if (val != null) counts.merge(val, 1L, Long::sum);
            }
        }
        return counts.entrySet().stream()
                .sorted(Comparator.<Map.Entry<String, Long>>comparingLong(Map.Entry::getValue).reversed()
                        .thenComparing(Map.Entry::getKey))
                .map(e -> {
                    Map<String, Object> item = new LinkedHashMap<>();
                    item.put("value", e.getKey());
                    item.put("label", "field".equals(facet)
                            ? fieldLabels.getOrDefault(e.getKey(), e.getKey())
                            : e.getKey());
                    item.put("count", e.getValue());
                    return item;
                })
                .toList();
    }

    private List<Map<String, Object>> countEdgeFacet(
            List<Map<String, Object>> edges,
            Map<String, Map<String, Object>> nodesById,
            Set<String> relTypes,
            String field,
            String level,
            String category,
            Double minWeight,
            Double minConfidence,
            String facet
    ) {
        Map<String, Long> counts = new HashMap<>();
        for (Map<String, Object> edge : edges) {
            if (!matchesEdgeFilter(edge, relTypes, minWeight, minConfidence)) continue;
            Map<String, Object> src = nodesById.get(stringVal(edge.get("source")));
            Map<String, Object> tgt = nodesById.get(stringVal(edge.get("target")));
            if (!endpointMatches(src, field, level, category) || !endpointMatches(tgt, field, level, category)) {
                continue;
            }
            String val;
            if ("rel_type".equals(facet)) {
                val = stringVal(edge.get("rel_type"), stringVal(edge.get("type")));
            } else {
                Object rawConf = edge.get("confidence");
                if (rawConf == null) {
                    val = "unknown";
                } else {
                    double c = doubleVal(rawConf, 1.0);
                    val = c >= 0.8 ? "high" : (c >= 0.5 ? "medium" : "low");
                }
            }
            if (val != null) counts.merge(val, 1L, Long::sum);
        }
        return counts.entrySet().stream()
                .sorted(Comparator.<Map.Entry<String, Long>>comparingLong(Map.Entry::getValue).reversed()
                        .thenComparing(Map.Entry::getKey))
                .map(e -> Map.<String, Object>of("value", e.getKey(), "label", e.getKey(), "count", e.getValue()))
                .toList();
    }

    private static boolean endpointMatches(Map<String, Object> node, String field, String level, String category) {
        if (node == null) return true;
        String kind = stringVal(node.get("kind"), "").toLowerCase(Locale.ROOT);
        if (field != null && !field.isBlank()) {
            if ("job".equals(kind) && !field.equals(node.get("field"))) return false;
            if ("field".equals(kind) && !field.equals(node.get("code"))) return false;
        }
        if (level != null && !level.isBlank() && "job".equals(kind) && !level.equals(node.get("level"))) {
            return false;
        }
        if (category != null && !category.isBlank() && "skill".equals(kind) && !category.equals(node.get("category"))) {
            return false;
        }
        return true;
    }

    private static boolean matchesEdgeFilter(
            Map<String, Object> edge,
            Set<String> allowedRels,
            Double minWeight,
            Double minConfidence
    ) {
        String rel = stringVal(edge.get("rel_type"), stringVal(edge.get("type"), "")).toUpperCase(Locale.ROOT);
        if (!allowedRels.isEmpty() && !allowedRels.contains(rel)) return false;
        if (minWeight != null && doubleVal(edge.get("weight"), 1.0) < minWeight) return false;
        if (minConfidence != null && doubleVal(edge.get("confidence"), 1.0) < minConfidence) return false;
        return true;
    }

    private Map<String, Object> sanitizeNode(Map<String, Object> node, Set<String> granted) {
        Map<String, Object> copy = new LinkedHashMap<>(node);
        if (!granted.contains("job_definition") && copy.containsKey("definition")) {
            copy.put("definition", null);
        }
        if (!granted.contains("evidence_text")) {
            if (copy.containsKey("text_span")) copy.put("text_span", null);
            if (copy.containsKey("source_text")) copy.put("source_text", null);
        }
        if (!granted.contains("source_url") && copy.containsKey("source_url")) {
            copy.put("source_url", null);
        }
        return copy;
    }

    private Map<String, Object> formatSnapshotSummary(Map<String, Object> row) {
        Map<String, Object> stats = new LinkedHashMap<>();
        stats.put("job_count", toLong(row.get("job_count")));
        stats.put("skill_count", toLong(row.get("skill_count")));
        stats.put("field_count", toLong(row.get("field_count")));
        stats.put("evidence_count", toLong(row.get("evidence_count")));
        stats.put("source_count", toLong(row.get("source_count")));
        stats.put("edge_count", toLong(row.get("edge_count")));

        Timestamp started = row.get("rebuild_started_at") instanceof Timestamp t ? t : null;
        Timestamp completed = row.get("rebuild_completed_at") instanceof Timestamp t ? t : null;
        Long durationMs = (started != null && completed != null)
                ? Math.max(0L, completed.toInstant().toEpochMilli() - started.toInstant().toEpochMilli())
                : null;

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("snapshot_id", row.get("snapshot_id"));
        out.put("label", row.get("label"));
        out.put("status", row.get("status"));
        out.put("created_at", row.get("created_at"));
        out.put("rebuild_started_at", row.get("rebuild_started_at"));
        out.put("rebuild_completed_at", row.get("rebuild_completed_at"));
        out.put("rebuild_duration_ms", durationMs);
        out.put("rebuild_performed", started != null);
        out.put("stats", stats);
        out.put("created_by", null);
        return out;
    }

    private static List<Map<String, Object>> toShares(Map<String, Long> counts, int total, String keyField) {
        return counts.entrySet().stream()
                .sorted(Comparator.<Map.Entry<String, Long>>comparingLong(Map.Entry::getValue).reversed()
                        .thenComparing(Map.Entry::getKey))
                .map(e -> {
                    double share = total > 0
                            ? BigDecimal.valueOf((double) e.getValue() / total).setScale(4, RoundingMode.HALF_UP).doubleValue()
                            : 0.0;
                    Map<String, Object> item = new LinkedHashMap<>();
                    item.put(keyField, e.getKey());
                    item.put("count", e.getValue());
                    item.put("share", share);
                    return item;
                })
                .toList();
    }

    private static Map<String, Map<String, Object>> indexNodes(List<Map<String, Object>> nodes) {
        Map<String, Map<String, Object>> map = new LinkedHashMap<>();
        for (Map<String, Object> n : nodes) {
            String id = stringVal(n.get("id"));
            if (id != null) map.put(id, n);
        }
        return map;
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> extractList(Object raw) {
        if (!(raw instanceof List<?> list)) return List.of();
        List<Map<String, Object>> out = new ArrayList<>(list.size());
        for (Object item : list) {
            if (item instanceof Map<?, ?> m) {
                out.add((Map<String, Object>) m);
            }
        }
        return out;
    }

    private Map<String, Object> parseJsonMap(Object raw) {
        if (raw == null) return Map.of();
        if (raw instanceof Map<?, ?> m) {
            Map<String, Object> copy = new LinkedHashMap<>();
            m.forEach((k, v) -> copy.put(String.valueOf(k), v));
            return copy;
        }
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

    private static boolean matchesText(String q, Object... fields) {
        for (Object f : fields) {
            if (f != null && String.valueOf(f).toLowerCase(Locale.ROOT).contains(q)) {
                return true;
            }
        }
        return false;
    }

    private static Set<String> normalizeSet(Collection<String> values) {
        if (values == null || values.isEmpty()) return Set.of();
        Set<String> set = new HashSet<>();
        for (String v : values) {
            if (v != null && !v.isBlank()) set.add(v.trim().toLowerCase(Locale.ROOT));
        }
        return set;
    }

    private static Set<String> normalizeUpperSet(Collection<String> values) {
        if (values == null || values.isEmpty()) return Set.of();
        Set<String> set = new HashSet<>();
        for (String v : values) {
            if (v != null && !v.isBlank()) set.add(v.trim().toUpperCase(Locale.ROOT));
        }
        return set;
    }

    private static String stringVal(Object val) {
        return val == null ? null : String.valueOf(val);
    }

    private static String stringVal(Object val, String fallback) {
        return val == null ? fallback : String.valueOf(val);
    }

    private static double doubleVal(Object val, double fallback) {
        if (val instanceof Number n) return n.doubleValue();
        if (val instanceof String s) {
            try {
                return Double.parseDouble(s);
            } catch (NumberFormatException ignored) {
                return fallback;
            }
        }
        return fallback;
    }

    private static long toLong(Object val) {
        return val instanceof Number n ? n.longValue() : 0L;
    }
}
