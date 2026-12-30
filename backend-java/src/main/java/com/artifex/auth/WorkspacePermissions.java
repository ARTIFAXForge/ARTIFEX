package com.artifex.auth;

import com.artifex.common.api.ApiException;
import com.artifex.common.context.WorkspaceContext;
import org.springframework.http.HttpStatus;

import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Role-to-permission matrix mirroring backend/src/artifex/identity/permissions.py.
 */
public final class WorkspacePermissions {

    public static final String DATA_READ = "data.read";
    public static final String DATA_MANAGE = "data.manage";
    public static final String CATALOG_READ = "catalog.read";
    public static final String CATALOG_EDIT = "catalog.edit";
    public static final String CATALOG_REVIEW = "catalog.review";
    public static final String KNOWLEDGE_REBUILD = "knowledge.rebuild";
    public static final String ANALYSIS_RUN = "analysis.run";
    public static final String AUDIT_READ = "audit.read";

    private static final Set<String> ALL_ROLES = Set.of(
            "owner", "admin", "data_manager", "reviewer", "analyst", "viewer"
    );
    private static final Set<String> OWNER_ADMIN = Set.of("owner", "admin");
    private static final Set<String> DATA_EDITORS = Set.of("owner", "admin", "data_manager");
    private static final Set<String> REVIEWERS = Set.of("owner", "admin", "reviewer");
    private static final Set<String> ANALYSTS = Set.of("owner", "admin", "data_manager", "reviewer", "analyst");

    private static final Map<String, Set<String>> PERMISSION_ROLES = Map.of(
            DATA_READ, ALL_ROLES,
            DATA_MANAGE, DATA_EDITORS,
            CATALOG_READ, ALL_ROLES,
            CATALOG_EDIT, DATA_EDITORS,
            CATALOG_REVIEW, REVIEWERS,
            KNOWLEDGE_REBUILD, DATA_EDITORS,
            ANALYSIS_RUN, ANALYSTS,
            AUDIT_READ, OWNER_ADMIN
    );

    private WorkspacePermissions() {}

    public static boolean hasPermission(String permission) {
        SessionPrincipal principal = WorkspaceContext.getPrincipal();
        if (principal == null) {
            return true;
        }
        return roleHasPermission(principal.role(), permission);
    }

    public static boolean roleHasPermission(String role, String permission) {
        if (role == null || role.isBlank()) {
            return false;
        }
        Set<String> allowed = PERMISSION_ROLES.get(permission);
        if (allowed == null) {
            return false;
        }
        return allowed.contains(role.trim().toLowerCase(Locale.ROOT));
    }

    public static void require(String permission) {
        if (!hasPermission(permission)) {
            throw new ApiException(
                    HttpStatus.FORBIDDEN,
                    "PERMISSION_DENIED",
                    "当前工作空间角色无权执行该操作: " + permission
            );
        }
    }
}
