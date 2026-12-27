package com.artifex.cdc;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.context.WorkspaceContext;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.Map;

/**
 * Operational endpoints for Canal + Kafka CDC observability, DLQ replay, and
 * incremental aggregation fault-recovery reconciliation.
 */
@RestController
@RequestMapping("/api/v1/admin/cdc")
public class CdcAdminController {

    private final CdcRecoveryService recoveryService;

    public CdcAdminController(CdcRecoveryService recoveryService) {
        this.recoveryService = recoveryService;
    }

    public record ReplayRequest(
            List<String> dlqIds,
            Boolean directExecute
    ) {}

    public record ReconcileRequest(
            String workspaceId,
            Boolean syncNeo4j
    ) {}

    @GetMapping("/status")
    public ApiEnvelope<Map<String, Object>> status() {
        return ApiEnvelope.ok(recoveryService.getStatus());
    }

    @GetMapping("/dlq")
    public ApiEnvelope<Map<String, Object>> listDlq(
            @RequestParam(required = false) String status,
            @RequestParam(defaultValue = "50") int limit
    ) {
        List<Map<String, Object>> items = recoveryService.listDlq(status, limit);
        return ApiEnvelope.ok(Map.of(
                "items", items,
                "total", items.size()
        ));
    }

    @PostMapping("/dlq/replay")
    public ApiEnvelope<Map<String, Object>> replay(@RequestBody(required = false) ReplayRequest request) {
        List<String> dlqIds = request == null ? null : request.dlqIds();
        boolean direct = request != null && Boolean.TRUE.equals(request.directExecute());
        return ApiEnvelope.ok(recoveryService.replayDlq(dlqIds, direct));
    }

    @PostMapping("/reconcile")
    public ApiEnvelope<Map<String, Object>> reconcile(@RequestBody(required = false) ReconcileRequest request) {
        String workspaceId = (request != null && request.workspaceId() != null && !request.workspaceId().isBlank())
                ? request.workspaceId()
                : WorkspaceContext.requireWorkspaceId();
        boolean syncNeo4j = request != null && Boolean.TRUE.equals(request.syncNeo4j());
        return ApiEnvelope.ok(recoveryService.reconcileWorkspace(workspaceId, syncNeo4j));
    }
}
