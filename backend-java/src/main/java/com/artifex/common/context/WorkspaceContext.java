package com.artifex.common.context;

import com.artifex.auth.SessionPrincipal;

import java.util.function.Supplier;

/**
 * Multi-tenant workspace scope holder for Java 21 virtual threads.
 * Mirrors backend/src/artifex/storage/postgres/workspace_scope.py.
 */
public final class WorkspaceContext {

    public static final String DEFAULT_WORKSPACE_ID = "ws_default";

    private static final ThreadLocal<String> WORKSPACE_ID = new ThreadLocal<>();
    private static final ThreadLocal<Boolean> BYPASS = ThreadLocal.withInitial(() -> Boolean.FALSE);
    private static final ThreadLocal<SessionPrincipal> PRINCIPAL = new ThreadLocal<>();

    private WorkspaceContext() {}

    public static void setWorkspaceId(String workspaceId) {
        if (workspaceId == null || workspaceId.isBlank()) {
            throw new IllegalArgumentException("Workspace scope 不能为空");
        }
        BYPASS.set(Boolean.FALSE);
        WORKSPACE_ID.set(workspaceId);
    }

    public static String getWorkspaceId() {
        return WORKSPACE_ID.get();
    }

    public static String requireWorkspaceId() {
        String id = WORKSPACE_ID.get();
        if (id == null || id.isBlank()) {
            throw new IllegalStateException("访问 Workspace 数据前必须显式设置 Workspace scope");
        }
        return id;
    }

    public static boolean isBypass() {
        return Boolean.TRUE.equals(BYPASS.get());
    }

    public static void setPrincipal(SessionPrincipal principal) {
        PRINCIPAL.set(principal);
    }

    public static SessionPrincipal getPrincipal() {
        return PRINCIPAL.get();
    }

    public static <T> T runWithWorkspace(String workspaceId, Supplier<T> action) {
        String prevWorkspace = WORKSPACE_ID.get();
        Boolean prevBypass = BYPASS.get();
        try {
            setWorkspaceId(workspaceId);
            return action.get();
        } finally {
            restore(prevWorkspace, prevBypass);
        }
    }

    public static <T> T runBypassed(Supplier<T> action) {
        String prevWorkspace = WORKSPACE_ID.get();
        Boolean prevBypass = BYPASS.get();
        try {
            WORKSPACE_ID.remove();
            BYPASS.set(Boolean.TRUE);
            return action.get();
        } finally {
            restore(prevWorkspace, prevBypass);
        }
    }

    public static void runBypassed(Runnable action) {
        runBypassed(() -> {
            action.run();
            return null;
        });
    }

    public static void clear() {
        WORKSPACE_ID.remove();
        BYPASS.remove();
        PRINCIPAL.remove();
    }

    private static void restore(String prevWorkspace, Boolean prevBypass) {
        if (prevWorkspace != null) {
            WORKSPACE_ID.set(prevWorkspace);
        } else {
            WORKSPACE_ID.remove();
        }
        BYPASS.set(prevBypass != null ? prevBypass : Boolean.FALSE);
    }
}
