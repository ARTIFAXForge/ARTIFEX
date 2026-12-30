package com.artifex.domain.matching;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.api.PageResult;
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
@RequestMapping("/api/v1/matches")
public class MatchingController {

    private final MatchingService matchingService;

    public MatchingController(MatchingService matchingService) {
        this.matchingService = matchingService;
    }

    @GetMapping
    public ApiEnvelope<PageResult<Map<String, Object>>> listMatches(
            @RequestParam(defaultValue = "1") @Min(1) int page,
            @RequestParam(name = "page_size", defaultValue = "20") @Min(1) @Max(100) int pageSize,
            @RequestParam(name = "job_id", required = false) String jobId,
            @RequestParam(name = "resume_id", required = false) String resumeId,
            @RequestParam(required = false) String status,
            @RequestParam(defaultValue = "false") boolean archived
    ) {
        return ApiEnvelope.ok(matchingService.listMatches(page, pageSize, jobId, resumeId, status, archived));
    }

    @PostMapping
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createMatch(
            @RequestBody MatchingService.CreateMatchRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(ApiEnvelope.ok(matchingService.createMatch(request)));
    }

    @GetMapping("/{matchId}")
    public ApiEnvelope<Map<String, Object>> getMatch(@PathVariable String matchId) {
        return ApiEnvelope.ok(matchingService.getMatch(matchId));
    }

    @PostMapping("/{matchId}/archive")
    public ApiEnvelope<Map<String, Object>> archiveMatch(@PathVariable String matchId) {
        return ApiEnvelope.ok(matchingService.archiveMatch(matchId));
    }

    @PostMapping("/{matchId}/unarchive")
    public ApiEnvelope<Map<String, Object>> unarchiveMatch(@PathVariable String matchId) {
        return ApiEnvelope.ok(matchingService.unarchiveMatch(matchId));
    }
}
