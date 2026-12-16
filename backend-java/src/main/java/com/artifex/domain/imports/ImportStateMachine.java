package com.artifex.domain.imports;

import java.util.Map;
import java.util.Set;

/**
 * Strict finite state machine for import_tasks.status.
 * Aligns with PostgreSQL check constraint ck_import_tasks_status
 * ('pending', 'running', 'succeeded', 'failed', 'cancelled').
 */
public final class ImportStateMachine {

    public static final String PENDING = "pending";
    public static final String RUNNING = "running";
    public static final String SUCCEEDED = "succeeded";
    public static final String FAILED = "failed";
    public static final String CANCELLED = "cancelled";

    private static final Map<String, Set<String>> ALLOWED_TRANSITIONS = Map.of(
            PENDING, Set.of(RUNNING, CANCELLED, FAILED),
            RUNNING, Set.of(SUCCEEDED, FAILED, CANCELLED),
            SUCCEEDED, Set.of(),
            FAILED, Set.of(),
            CANCELLED, Set.of()
    );

    private ImportStateMachine() {}

    public static boolean canTransition(String fromStatus, String toStatus) {
        if (fromStatus == null || toStatus == null) {
            return false;
        }
        return ALLOWED_TRANSITIONS.getOrDefault(fromStatus, Set.of()).contains(toStatus);
    }

    public static boolean isCancellable(String status) {
        return PENDING.equals(status) || RUNNING.equals(status);
    }
}
