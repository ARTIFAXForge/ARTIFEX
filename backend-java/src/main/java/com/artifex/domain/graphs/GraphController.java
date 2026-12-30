package com.artifex.domain.graphs;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.Instant;
import java.util.Arrays;
import java.util.List;
import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/graphs")
public class GraphController {

    private final GraphService graphService;
    private final GraphSnapshotAndHubService snapshotAndHubService;

    public GraphController(
            GraphService graphService,
            GraphSnapshotAndHubService snapshotAndHubService
    ) {
        this.graphService = graphService;
        this.snapshotAndHubService = snapshotAndHubService;
    }

    @GetMapping("/jobs/{jobId}")
    public ApiEnvelope<Map<String, Object>> getJobGraph(@PathVariable String jobId) {
        return ApiEnvelope.ok(graphService.getJobGraph(jobId));
    }

    @GetMapping("/fields/{field}")
    public ApiEnvelope<Map<String, Object>> getFieldGraph(@PathVariable String field) {
        return ApiEnvelope.ok(graphService.getFieldGraph(field));
    }

    @GetMapping("/dashboard")
    public ApiEnvelope<Map<String, Object>> getDashboardGraph(
            @RequestParam(required = false) String field,
            @RequestParam(required = false) String level,
            @RequestParam(required = false) String category,
            @RequestParam(name = "job_limit", defaultValue = "80") @Min(1) @Max(200) int jobLimit,
            @RequestParam(name = "edge_limit", defaultValue = "400") @Min(1) @Max(1000) int edgeLimit,
            @RequestParam(name = "job_offset", defaultValue = "0") @Min(0) int jobOffset
    ) {
        return ApiEnvelope.ok(graphService.getDashboardGraph(field, level, category, jobLimit, edgeLimit, jobOffset));
    }

    @GetMapping("/nodes")
    public ApiEnvelope<PageResult<Map<String, Object>>> searchGraphNodes(
            @RequestParam(required = false) String q,
            @RequestParam(required = false) String field,
            @RequestParam(required = false) String level,
            @RequestParam(required = false) String category,
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize
    ) {
        return ApiEnvelope.ok(graphService.searchNodes(q, field, level, category, page, pageSize));
    }

    @GetMapping("/nodes/{nodeId}/neighbors")
    public ApiEnvelope<Map<String, Object>> getNodeNeighbors(
            @PathVariable String nodeId,
            @RequestParam(defaultValue = "1") @Min(1) @Max(3) int hops,
            @RequestParam(defaultValue = "100") @Min(1) @Max(500) int limit,
            @RequestParam(required = false) String cursor,
            @RequestParam(name = "node_kinds", required = false) List<String> nodeKinds,
            @RequestParam(name = "rel_types", required = false) List<String> relTypes,
            @RequestParam(name = "min_weight", required = false) Double minWeight,
            @RequestParam(name = "min_confidence", required = false) Double minConfidence,
            @RequestParam(name = "exclude_node_ids", required = false) List<String> excludeNodeIds,
            @RequestParam(name = "snapshot_id", required = false) String snapshotId,
            @RequestParam(name = "order_by", defaultValue = "weight") String orderBy
    ) {
        return ApiEnvelope.ok(snapshotAndHubService.getNodeNeighbors(
                nodeId, hops, limit, cursor, nodeKinds, relTypes,
                minWeight, minConfidence, excludeNodeIds, snapshotId, orderBy
        ));
    }

    @GetMapping("/facets")
    public ApiEnvelope<Map<String, Object>> getGraphFacets(
            @RequestParam(required = false) String q,
            @RequestParam(name = "node_kinds", required = false) List<String> nodeKinds,
            @RequestParam(name = "rel_types", required = false) List<String> relTypes,
            @RequestParam(required = false) String field,
            @RequestParam(required = false) String level,
            @RequestParam(required = false) String category,
            @RequestParam(name = "min_weight", required = false) Double minWeight,
            @RequestParam(name = "min_confidence", required = false) Double minConfidence,
            @RequestParam(name = "snapshot_id", required = false) String snapshotId,
            @RequestParam(required = false) List<String> facets
    ) {
        return ApiEnvelope.ok(snapshotAndHubService.getGraphFacets(
                q, nodeKinds, relTypes, field, level, category,
                minWeight, minConfidence, snapshotId, facets
        ));
    }

    @GetMapping("/skills/{skillId}")
    public ApiEnvelope<Map<String, Object>> getSkillHub(
            @PathVariable String skillId,
            @RequestParam(defaultValue = "any") String requirement,
            @RequestParam(required = false) String field,
            @RequestParam(required = false) String level,
            @RequestParam(name = "job_limit", defaultValue = "50") @Min(1) @Max(200) int jobLimit,
            @RequestParam(name = "co_occurrence_limit", defaultValue = "20") @Min(1) @Max(100) int coOccurrenceLimit,
            @RequestParam(name = "include_evidence", defaultValue = "false") boolean includeEvidence
    ) {
        return ApiEnvelope.ok(snapshotAndHubService.getSkillHub(
                skillId, requirement, field, level, jobLimit, coOccurrenceLimit, includeEvidence
        ));
    }

    @GetMapping("/freshness")
    public ApiEnvelope<Map<String, Object>> getFreshness(
            @RequestParam(name = "include_failures", defaultValue = "false") boolean includeFailures,
            @RequestParam(name = "failure_limit", defaultValue = "10") @Min(1) @Max(50) int failureLimit
    ) {
        return ApiEnvelope.ok(snapshotAndHubService.getFreshness(includeFailures, failureLimit));
    }

    @PostMapping("/snapshots")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createSnapshot(
            @RequestBody(required = false) GraphSnapshotAndHubService.SnapshotCreateRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(ApiEnvelope.ok(snapshotAndHubService.createSnapshot(request)));
    }

    @GetMapping("/snapshots")
    public ApiEnvelope<Map<String, Object>> listSnapshots(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(required = false) String status,
            @RequestParam(name = "label_contains", required = false) String labelContains,
            @RequestParam(name = "created_after", required = false) Instant createdAfter,
            @RequestParam(name = "created_before", required = false) Instant createdBefore,
            @RequestParam(name = "order_by", defaultValue = "created_at") String orderBy,
            @RequestParam(defaultValue = "desc") String order
    ) {
        return ApiEnvelope.ok(snapshotAndHubService.listSnapshots(
                page, pageSize, status, labelContains, createdAfter, createdBefore, orderBy, order
        ));
    }

    @GetMapping("/snapshots/{snapshotId}")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> getSnapshot(@PathVariable String snapshotId) {
        Map<String, Object> detail = snapshotAndHubService.getSnapshotDetail(snapshotId);
        HttpHeaders headers = new HttpHeaders();
        if ("ready".equals(detail.get("status"))) {
            headers.setETag("W/\"" + snapshotId + "\"");
            headers.setCacheControl("private, max-age=86400, immutable");
        }
        return ResponseEntity.ok().headers(headers).body(ApiEnvelope.ok(detail));
    }

    @DeleteMapping("/snapshots/{snapshotId}")
    public ResponseEntity<Void> deleteSnapshot(
            @PathVariable String snapshotId,
            HttpServletRequest request
    ) {
        snapshotAndHubService.deleteSnapshot(snapshotId, request.getHeader("X-Request-ID"));
        return ResponseEntity.noContent().build();
    }

    @GetMapping("/snapshots/{snapshotId}/export")
    public ResponseEntity<?> exportSnapshot(
            @PathVariable String snapshotId,
            @RequestParam(required = false) List<String> include,
            @RequestParam(defaultValue = "all") String part,
            @RequestParam(required = false) String cursor,
            @RequestParam(defaultValue = "5000") @Min(1) @Max(20000) int limit,
            @RequestHeader(name = HttpHeaders.IF_NONE_MATCH, required = false) String ifNoneMatch
    ) {
        GraphSnapshotAndHubService.SnapshotExportOutcome outcome =
                snapshotAndHubService.exportSnapshot(snapshotId, include, part, cursor, limit);
        HttpHeaders headers = new HttpHeaders();
        headers.setETag(outcome.etag());
        headers.setCacheControl("private, max-age=86400, immutable");
        if (matchesIfNoneMatch(ifNoneMatch, outcome.etag())) {
            return ResponseEntity.status(HttpStatus.NOT_MODIFIED).headers(headers).build();
        }
        return ResponseEntity.ok().headers(headers).body(ApiEnvelope.ok(outcome.body()));
    }

    private static boolean matchesIfNoneMatch(String header, String etag) {
        if (header == null || header.isBlank()) {
            return false;
        }
        if ("*".equals(header.trim())) {
            return true;
        }
        String normalizedTarget = stripWeakPrefix(etag);
        return Arrays.stream(header.split(","))
                .map(String::trim)
                .map(GraphController::stripWeakPrefix)
                .anyMatch(normalizedTarget::equals);
    }

    private static String stripWeakPrefix(String tag) {
        return tag.startsWith("W/") ? tag.substring(2) : tag;
    }
}
