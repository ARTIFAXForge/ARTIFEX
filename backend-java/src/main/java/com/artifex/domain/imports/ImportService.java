package com.artifex.domain.imports;

import com.artifex.auth.SessionAuthFilter;
import com.artifex.auth.SessionPrincipal;
import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiException;
import com.artifex.common.api.PageResult;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.outbox.OutboxPublisher;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

@Service
public class ImportService {

    private final JdbcTemplate jdbcTemplate;
    private final ImportCancelBroadcaster cancelBroadcaster;
    private final OutboxPublisher outboxPublisher;

    public ImportService(
            JdbcTemplate jdbcTemplate,
            ImportCancelBroadcaster cancelBroadcaster,
            OutboxPublisher outboxPublisher
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.cancelBroadcaster = cancelBroadcaster;
        this.outboxPublisher = outboxPublisher;
    }

    public record JobPostingInput(
            String externalId,
            String company,
            String rawJd,
            String url,
            Instant publishedAt
    ) {}

    public record CreateImportRequest(
            String sourceId,
            List<JobPostingInput> items
    ) {}

    public PageResult<Map<String, Object>> listTasks(int page, int pageSize, String status, String sourceId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        StringBuilder where = new StringBuilder(" WHERE workspace_id = ? AND deleted_at IS NULL ");
        List<Object> params = new ArrayList<>();
        params.add(workspaceId);
        if (status != null && !status.isBlank()) {
            where.append(" AND status = ? ");
            params.add(status);
        }
        if (sourceId != null && !sourceId.isBlank()) {
            where.append(" AND source_id = ? ");
            params.add(sourceId);
        }

        Long total = jdbcTemplate.queryForObject("SELECT COUNT(*) FROM import_tasks " + where, Long.class, params.toArray());
        long safeTotal = total == null ? 0L : total;
        if (safeTotal == 0L) {
            return PageResult.of(List.of(), page, pageSize, 0L);
        }

        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT task_id, source_id, status, accepted_count, rejected_count,
                       processed_count, failed_count, progress, message, origin,
                       review_status, started_at, finished_at, created_at, updated_at
                FROM import_tasks
                """ + where + " ORDER BY created_at DESC, task_id ASC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );
        return PageResult.of(rows, page, pageSize, safeTotal);
    }

    @Transactional
    public Map<String, Object> createImportTask(CreateImportRequest request) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        if (request.sourceId() == null || request.sourceId().isBlank()
                || request.items() == null || request.items().isEmpty()) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "source_id 和 items 不能为空");
        }

        Integer sourceExists = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM data_sources WHERE workspace_id = ? AND source_id = ?",
                Integer.class,
                workspaceId,
                request.sourceId()
        );
        if (sourceExists == null || sourceExists == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "DATA_SOURCE_NOT_FOUND", "指定的数据源不存在");
        }

        String taskId = "task_" + UUID.randomUUID().toString().replace("-", "");
        int accepted = 0;
        int rejected = 0;

        List<JobPostingInput> validItems = new ArrayList<>();
        for (JobPostingInput item : request.items()) {
            if (item.externalId() == null || item.externalId().isBlank()
                    || item.rawJd() == null || item.rawJd().isBlank()) {
                rejected++;
            } else {
                accepted++;
                validItems.add(item);
            }
        }

        jdbcTemplate.update(
                """
                INSERT INTO import_tasks (
                    task_id, workspace_id, source_id, status,
                    accepted_count, rejected_count, processed_count, failed_count,
                    progress, origin, review_status, discovery_run_count, attempt_count,
                    created_at, updated_at
                ) VALUES (?, ?, ?, 'pending', ?, ?, 0, 0, 0, 'manual', 'not_required', 0, 0, NOW(), NOW())
                """,
                taskId,
                workspaceId,
                request.sourceId(),
                accepted,
                rejected
        );

        for (JobPostingInput item : validItems) {
            String rawPostingId = "rjp_" + UUID.randomUUID().toString().replace("-", "");
            String contentHash = SessionAuthFilter.sha256Hex(item.rawJd());
            String title = deriveTitle(item.rawJd());

            jdbcTemplate.update(
                    """
                    INSERT IGNORE INTO raw_job_postings (
                        raw_posting_id, workspace_id, source_id, external_id, title, company,
                        raw_text, source_url, content_hash, published_at, processing_status,
                        collected_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', NOW(), NOW(), NOW())
                    """,
                    rawPostingId,
                    workspaceId,
                    request.sourceId(),
                    item.externalId(),
                    title,
                    item.company(),
                    item.rawJd(),
                    item.url(),
                    contentHash,
                    item.publishedAt() == null ? null : Timestamp.from(item.publishedAt())
            );

            jdbcTemplate.update(
                    """
                    INSERT INTO import_task_items (
                        task_id, workspace_id, raw_posting_id, external_id, status, attempt_count,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'accepted', 0, NOW(), NOW())
                    """,
                    taskId,
                    workspaceId,
                    rawPostingId,
                    item.externalId()
            );
        }

        outboxPublisher.publishTask(
                workspaceId,
                "import.task_created",
                "import_task",
                taskId,
                Map.of(
                        "task_id", taskId,
                        "source_id", request.sourceId(),
                        "accepted_count", accepted,
                        "rejected_count", rejected
                )
        );

        return Map.of(
                "task_id", taskId,
                "status", ImportStateMachine.PENDING,
                "accepted_count", accepted,
                "rejected_count", rejected
        );
    }

    /**
     * Optimistic-lock state transition: only pending/running tasks transition to cancelled.
     */
    @Transactional
    public Map<String, Object> cancelTask(String taskId) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT task_id, status FROM import_tasks WHERE workspace_id = ? AND task_id = ? AND deleted_at IS NULL",
                workspaceId,
                taskId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "IMPORT_TASK_NOT_FOUND", "导入任务不存在");
        }
        String currentStatus = (String) rows.getFirst().get("status");
        if (!ImportStateMachine.canTransition(currentStatus, ImportStateMachine.CANCELLED)) {
            throw new ApiException(
                    HttpStatus.CONFLICT,
                    "IMPORT_TASK_NOT_CANCELLABLE",
                    "当前状态 [" + currentStatus + "] 不允许取消"
            );
        }

        int updated = jdbcTemplate.update(
                """
                UPDATE import_tasks
                SET status = 'cancelled',
                    finished_at = NOW(),
                    locked_by = NULL,
                    locked_until = NULL,
                    message = 'Cancelled via Java business platform',
                    updated_at = NOW()
                WHERE workspace_id = ?
                  AND task_id = ?
                  AND status IN ('pending', 'running')
                """,
                workspaceId,
                taskId
        );
        if (updated == 0) {
            throw new ApiException(HttpStatus.CONFLICT, "IMPORT_TASK_STATE_CONFLICT", "任务状态已被并发更新，无法取消");
        }

        jdbcTemplate.update(
                """
                UPDATE import_task_items
                SET status = 'failed',
                    error_code = 'TASK_CANCELLED',
                    error_message = 'Parent import task cancelled',
                    locked_by = NULL,
                    locked_until = NULL,
                    finished_at = NOW(),
                    updated_at = NOW()
                WHERE workspace_id = ?
                  AND task_id = ?
                  AND status IN ('accepted', 'processing')
                """,
                workspaceId,
                taskId
        );

        SessionPrincipal principal = WorkspaceContext.getPrincipal();
        String actorId = principal == null ? "system" : principal.actorId();
        boolean broadcasted = cancelBroadcaster.broadcastCancel(
                workspaceId,
                taskId,
                actorId
        );
        outboxPublisher.publishTask(
                workspaceId,
                "import.task_cancelled",
                "import_task",
                taskId,
                Map.of("task_id", taskId, "previous_status", currentStatus, "actor_id", actorId)
        );
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("task_id", taskId);
        out.put("status", ImportStateMachine.CANCELLED);
        out.put("previous_status", currentStatus);
        out.put("broadcasted_to_workers", broadcasted);
        return out;
    }

    public Map<String, Object> cancelTasksBatch(List<String> taskIds) {
        List<String> cancelled = new ArrayList<>();
        List<Map<String, Object>> skipped = new ArrayList<>();
        if (taskIds != null) {
            for (String taskId : taskIds) {
                try {
                    cancelTask(taskId);
                    cancelled.add(taskId);
                } catch (ApiException ex) {
                    skipped.add(Map.of("task_id", taskId, "reason", ex.getMessage()));
                }
            }
        }
        return Map.of(
                "cancelled_task_ids", cancelled,
                "cancelled_count", cancelled.size(),
                "skipped", skipped
        );
    }

    public PageResult<Map<String, Object>> listTaskItems(String taskId, int page, int pageSize, String status) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Integer exists = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM import_tasks WHERE workspace_id = ? AND task_id = ? AND deleted_at IS NULL",
                Integer.class,
                workspaceId,
                taskId
        );
        if (exists == null || exists == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "IMPORT_TASK_NOT_FOUND", "导入任务不存在");
        }

        StringBuilder where = new StringBuilder(" WHERE workspace_id = ? AND task_id = ? ");
        List<Object> params = new ArrayList<>(List.of(workspaceId, taskId));
        if (status != null && !status.isBlank()) {
            where.append(" AND status = ? ");
            params.add(status);
        }

        Long total = jdbcTemplate.queryForObject("SELECT COUNT(*) FROM import_task_items " + where, Long.class, params.toArray());
        long safeTotal = total == null ? 0L : total;
        List<Object> pageParams = new ArrayList<>(params);
        pageParams.add(pageSize);
        pageParams.add((page - 1) * pageSize);

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT item_id, task_id, raw_posting_id, external_id, status,
                       error_code, error_message, attempt_count, started_at, finished_at, created_at
                FROM import_task_items
                """ + where + " ORDER BY item_id ASC LIMIT ? OFFSET ? ",
                pageParams.toArray()
        );
        return PageResult.of(rows, page, pageSize, safeTotal);
    }

    public Map<String, Object> getTask(String taskId) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_READ);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT task_id, source_id, status, accepted_count, rejected_count,
                       processed_count, failed_count, progress, message, origin,
                       review_status, discovery_run_id, discovery_run_count,
                       reviewed_by_actor_id, reviewed_at, created_at, updated_at
                FROM import_tasks
                WHERE workspace_id = ? AND task_id = ? AND deleted_at IS NULL
                LIMIT 1
                """,
                workspaceId,
                taskId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "IMPORT_TASK_NOT_FOUND", "导入任务不存在");
        }
        Map<String, Object> row = rows.getFirst();
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("accepted_count", row.get("accepted_count"));
        result.put("rejected_count", row.get("rejected_count"));
        result.put("processed_count", row.get("processed_count"));
        result.put("failed_count", row.get("failed_count"));

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("task_id", row.get("task_id"));
        out.put("task_type", "import_job_postings");
        out.put("status", row.get("status"));
        out.put("progress", row.get("progress") instanceof BigDecimal bd ? bd.doubleValue() : row.get("progress"));
        if (row.get("message") != null) {
            out.put("message", row.get("message"));
        }
        out.put("result", result);
        out.put("created_at", row.get("created_at"));
        out.put("updated_at", row.get("updated_at"));
        out.put("origin", row.get("origin") == null ? "manual" : row.get("origin"));
        out.put("review_status", row.get("review_status") == null ? "not_required" : row.get("review_status"));
        if (row.get("discovery_run_id") != null) {
            out.put("discovery_run_id", row.get("discovery_run_id"));
        }
        out.put("discovery_run_count", row.get("discovery_run_count") == null ? 0 : row.get("discovery_run_count"));
        if (row.get("reviewed_by_actor_id") != null) {
            out.put("reviewed_by_actor_id", row.get("reviewed_by_actor_id"));
        }
        if (row.get("reviewed_at") != null) {
            out.put("reviewed_at", row.get("reviewed_at"));
        }
        return out;
    }

    @Transactional
    public Map<String, Object> clearTaskHistory() {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Instant deletedAt = Instant.now();
        int deletedCount = jdbcTemplate.update(
                """
                UPDATE import_tasks
                SET deleted_at = ?, updated_at = NOW()
                WHERE workspace_id = ? AND deleted_at IS NULL
                """,
                Timestamp.from(deletedAt),
                workspaceId
        );
        return Map.of(
                "deleted_count", deletedCount,
                "deleted_at", deletedAt
        );
    }

    @Transactional
    public Map<String, Object> rerunTask(String taskId) {
        return createReplayTask(taskId, false);
    }

    @Transactional
    public Map<String, Object> retryFailedTask(String taskId) {
        return createReplayTask(taskId, true);
    }

    private Map<String, Object> createReplayTask(String taskId, boolean failedOnly) {
        WorkspacePermissions.require(WorkspacePermissions.DATA_MANAGE);
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        List<Map<String, Object>> tasks = jdbcTemplate.queryForList(
                """
                SELECT task_id, source_id, status
                FROM import_tasks
                WHERE workspace_id = ? AND task_id = ? AND deleted_at IS NULL
                LIMIT 1
                """,
                workspaceId,
                taskId
        );
        if (tasks.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "IMPORT_TASK_NOT_FOUND", "导入任务不存在");
        }
        Map<String, Object> sourceTask = tasks.getFirst();
        String sourceStatus = String.valueOf(sourceTask.get("status"));
        if (!Set.of("succeeded", "failed", "cancelled").contains(sourceStatus)) {
            throw new ApiException(
                    HttpStatus.CONFLICT,
                    "IMPORT_TASK_NOT_RERUNNABLE",
                    failedOnly ? "导入任务尚未结束，不能重试失败条目" : "导入任务尚未结束，不能重新运行"
            );
        }

        StringBuilder itemSql = new StringBuilder("""
                SELECT i.raw_posting_id, i.external_id
                FROM import_task_items i
                JOIN raw_job_postings r
                  ON r.workspace_id = i.workspace_id
                 AND r.raw_posting_id = i.raw_posting_id
                WHERE i.workspace_id = ?
                  AND i.task_id = ?
                """);
        List<Object> params = new ArrayList<>(List.of(workspaceId, taskId));
        if (failedOnly) {
            itemSql.append(" AND i.status = 'failed' ");
        }
        itemSql.append(" ORDER BY i.item_id ASC ");

        List<Map<String, Object>> sourceItems = jdbcTemplate.queryForList(itemSql.toString(), params.toArray());
        if (sourceItems.isEmpty()) {
            throw new ApiException(
                    HttpStatus.CONFLICT,
                    "IMPORT_TASK_NOT_RERUNNABLE",
                    failedOnly ? "导入任务没有可重试的失败岗位数据" : "导入任务没有可重新运行的岗位数据"
            );
        }

        String newTaskId = "task_import_" + UUID.randomUUID().toString().replace("-", "");
        String message = failedOnly
                ? "由历史运行仅重试失败条目，等待 LLM 岗位结构化抽取"
                : "由历史运行重新执行，等待 LLM 岗位结构化抽取";

        try {
            jdbcTemplate.update(
                    """
                    INSERT INTO import_tasks (
                        task_id, workspace_id, source_id, status,
                        accepted_count, rejected_count, processed_count, failed_count,
                        progress, message, origin, review_status, discovery_run_count, attempt_count,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, 'pending', ?, 0, 0, 0, 0, ?, 'manual', 'not_required', 0, 0, NOW(), NOW())
                    """,
                    newTaskId,
                    workspaceId,
                    sourceTask.get("source_id"),
                    sourceItems.size(),
                    message
            );
            for (Map<String, Object> item : sourceItems) {
                jdbcTemplate.update(
                        """
                        INSERT INTO import_task_items (
                            task_id, workspace_id, raw_posting_id, external_id, status, attempt_count,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, 'accepted', 0, NOW(), NOW())
                        """,
                        newTaskId,
                        workspaceId,
                        item.get("raw_posting_id"),
                        item.get("external_id")
                );
            }
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(
                    HttpStatus.CONFLICT,
                    "IMPORT_CONFLICT",
                    failedOnly ? "失败条目重试任务创建失败，请重试" : "重新运行任务创建失败，请重试"
            );
        }

        outboxPublisher.publishTask(
                workspaceId,
                failedOnly ? "import.task_retry_failed" : "import.task_rerun",
                "import_task",
                newTaskId,
                Map.of(
                        "task_id", newTaskId,
                        "parent_task_id", taskId,
                        "accepted_count", sourceItems.size()
                )
        );

        return Map.of(
                "task_id", newTaskId,
                "status", ImportStateMachine.PENDING,
                "accepted_count", sourceItems.size(),
                "rejected_count", 0
        );
    }

    private static String deriveTitle(String rawText) {
        String firstLine = rawText.strip().split("\\R", 2)[0].trim();
        if (firstLine.isEmpty()) {
            return "Untitled Posting";
        }
        return firstLine.length() > 120 ? firstLine.substring(0, 120) : firstLine;
    }
}
