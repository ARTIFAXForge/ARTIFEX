package com.artifex.domain.extractions;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseEntity;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.LinkedHashMap;
import java.util.Map;

@RestController
@Validated
@RequestMapping("/api/v1/jobs/{jobId}/extraction")
public class ExtractionController {

    private final ExtractionService extractionService;

    public ExtractionController(ExtractionService extractionService) {
        this.extractionService = extractionService;
    }

    public record ExtractionMutationRequest(Map<String, Object> payload, String reason) {}
    public record ExtractionRestoreRequest(String reason) {}

    @GetMapping
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> getCurrentExtraction(@PathVariable String jobId) {
        Map<String, Object> data = extractionService.getCurrentExtraction(jobId);
        return ResponseEntity.ok()
                .header(HttpHeaders.ETAG, "\"" + data.get("revision_no") + "\"")
                .body(ApiEnvelope.ok(data));
    }

    @GetMapping("/evidence")
    public ApiEnvelope<Map<String, Object>> getCurrentEvidence(@PathVariable String jobId) {
        return ApiEnvelope.ok(extractionService.getCurrentExtractionEvidence(jobId));
    }

    @PutMapping
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> updateCurrentExtraction(
            @PathVariable String jobId,
            @RequestBody ExtractionMutationRequest request,
            @RequestHeader(name = "Idempotency-Key", required = false) String idempotencyKey,
            @RequestHeader(name = HttpHeaders.IF_MATCH, required = false) String ifMatch
    ) {
        ExtractionService.RevisionMutationOutcome outcome = extractionService.updateCurrentExtraction(
                jobId,
                request == null ? null : request.payload(),
                request == null ? null : request.reason(),
                idempotencyKey,
                ifMatch
        );
        return toMutationResponse(outcome);
    }

    @GetMapping("/revisions")
    public ApiEnvelope<PageResult<Map<String, Object>>> listRevisions(
            @PathVariable String jobId,
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize
    ) {
        return ApiEnvelope.ok(extractionService.listRevisions(jobId, page, pageSize));
    }

    @GetMapping("/revisions/{revisionNo}")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> getRevision(
            @PathVariable String jobId,
            @PathVariable int revisionNo
    ) {
        Map<String, Object> data = extractionService.getRevision(jobId, revisionNo);
        return ResponseEntity.ok()
                .header(HttpHeaders.ETAG, "\"" + data.get("revision_no") + "\"")
                .body(ApiEnvelope.ok(data));
    }

    @PostMapping("/revisions/{revisionNo}/restore")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> restoreRevision(
            @PathVariable String jobId,
            @PathVariable int revisionNo,
            @RequestBody(required = false) ExtractionRestoreRequest request,
            @RequestHeader(name = "Idempotency-Key", required = false) String idempotencyKey,
            @RequestHeader(name = HttpHeaders.IF_MATCH, required = false) String ifMatch
    ) {
        ExtractionService.RevisionMutationOutcome outcome = extractionService.restoreRevision(
                jobId,
                revisionNo,
                request == null ? null : request.reason(),
                idempotencyKey,
                ifMatch
        );
        return toMutationResponse(outcome);
    }

    private static ResponseEntity<ApiEnvelope<Map<String, Object>>> toMutationResponse(
            ExtractionService.RevisionMutationOutcome outcome
    ) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("changed", outcome.changed());
        body.put("current", outcome.current());
        body.put("revision", outcome.revision());
        return ResponseEntity.ok()
                .header(HttpHeaders.ETAG, "\"" + outcome.currentRevisionNo() + "\"")
                .body(ApiEnvelope.ok(body));
    }
}
