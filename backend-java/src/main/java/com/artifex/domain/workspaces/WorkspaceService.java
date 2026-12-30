package com.artifex.domain.workspaces;

import com.artifex.auth.Argon2idPasswordHasher;
import com.artifex.auth.SessionAuthFilter;
import com.artifex.auth.SessionPrincipal;
import com.artifex.auth.WorkspacePermissions;
import com.artifex.common.api.ApiException;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.outbox.OutboxPublisher;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.sql.Timestamp;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

@Service
public class WorkspaceService {

    private static final Set<String> ASSIGNABLE_ROLES = Set.of(
            "admin", "data_manager", "reviewer", "analyst", "viewer"
    );
    private static final Set<String> API_KEY_ROLES = Set.of(
            "data_manager", "reviewer", "analyst", "viewer"
    );
    private static final Set<String> INVITE_LINK_ROLES = Set.of(
            "data_manager", "reviewer", "analyst", "viewer"
    );

    private final JdbcTemplate jdbcTemplate;
    private final Argon2idPasswordHasher hasher;
    private final OutboxPublisher outboxPublisher;
    private final ObjectMapper objectMapper;

    public WorkspaceService(
            JdbcTemplate jdbcTemplate,
            Argon2idPasswordHasher hasher,
            OutboxPublisher outboxPublisher,
            ObjectMapper objectMapper
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.hasher = hasher;
        this.outboxPublisher = outboxPublisher;
        this.objectMapper = objectMapper;
    }

    // -------------------------------------------------------------------------
    // Organizations
    // -------------------------------------------------------------------------

    public List<Map<String, Object>> listOrganizations() {
        SessionPrincipal principal = requirePrincipal();
        if ("development".equals(principal.authKind())) {
            return jdbcTemplate.queryForList(
                    """
                    SELECT organization_id, name, slug, 'owner' AS role, created_at, updated_at
                    FROM organizations
                    WHERE deleted_at IS NULL
                    ORDER BY created_at ASC
                    """
            );
        }
        return jdbcTemplate.queryForList(
                """
                SELECT o.organization_id, o.name, o.slug, om.role, o.created_at, o.updated_at
                FROM organization_memberships om
                JOIN organizations o ON o.organization_id = om.organization_id AND o.deleted_at IS NULL
                WHERE om.user_id = ?
                ORDER BY om.joined_at ASC
                """,
                principal.userId()
        );
    }

    @Transactional
    public Map<String, Object> createOrganization(
            String name,
            String defaultWorkspaceName,
            String idempotencyKey,
            String requestId
    ) {
        SessionPrincipal principal = requirePrincipal();
        if (isBlank(name) || name.trim().length() > 200) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "组织名称不能为空且不超过 200 字符");
        }
        String cleanOrgName = name.trim();
        String cleanWsName = isBlank(defaultWorkspaceName) ? "默认工作空间" : defaultWorkspaceName.trim();
        String actorUserId = principal.userId();

        if (!isBlank(idempotencyKey)) {
            String digest = SessionAuthFilter.sha256Hex(cleanOrgName + "|" + cleanWsName);
            List<Map<String, Object>> prev = jdbcTemplate.queryForList(
                    """
                    SELECT organization_id, request_digest
                    FROM organization_creation_idempotency
                    WHERE created_by_user_id = ? AND idempotency_key = ?
                    LIMIT 1
                    """,
                    actorUserId,
                    idempotencyKey.trim()
            );
            if (!prev.isEmpty()) {
                if (!digest.equals(prev.getFirst().get("request_digest"))) {
                    throw new ApiException(HttpStatus.CONFLICT, "IDEMPOTENCY_CONFLICT", "Idempotency-Key 已被不同请求参数使用");
                }
                String existingOrgId = String.valueOf(prev.getFirst().get("organization_id"));
                Map<String, Object> org = getOrganization(existingOrgId);
                List<Map<String, Object>> wsList = listOrganizationWorkspaces(existingOrgId);
                return Map.of(
                        "organization", org,
                        "default_workspace", wsList.isEmpty() ? Map.of() : wsList.getFirst()
                );
            }
        }

        String orgId = hasher.newIdentifier("org");
        String orgSlug = hasher.newSlug("org");
        String wsId = hasher.newIdentifier("ws");
        String wsSlug = hasher.newSlug("ws");

        jdbcTemplate.update(
                """
                INSERT INTO organizations (organization_id, name, slug, created_by_user_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, NOW(), NOW())
                """,
                orgId, cleanOrgName, orgSlug, actorUserId
        );
        jdbcTemplate.update(
                """
                INSERT INTO organization_memberships (organization_id, user_id, role, joined_at)
                VALUES (?, ?, 'owner', NOW())
                """,
                orgId, actorUserId
        );
        jdbcTemplate.update(
                """
                INSERT INTO workspaces (workspace_id, organization_id, name, slug, reviewer_can_run_agent, created_at, updated_at)
                VALUES (?, ?, ?, ?, 0, NOW(), NOW())
                """,
                wsId, orgId, cleanWsName, wsSlug
        );
        jdbcTemplate.update(
                """
                INSERT INTO workspace_memberships (workspace_id, user_id, role, joined_at, updated_at)
                VALUES (?, ?, 'owner', NOW(), NOW())
                """,
                wsId, actorUserId
        );

        if (!isBlank(idempotencyKey)) {
            jdbcTemplate.update(
                    """
                    INSERT IGNORE INTO organization_creation_idempotency (
                        idempotency_id, created_by_user_id, idempotency_key, request_digest, organization_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, NOW())
                    """,
                    hasher.newIdentifier("orgidem"),
                    actorUserId,
                    idempotencyKey.trim(),
                    SessionAuthFilter.sha256Hex(cleanOrgName + "|" + cleanWsName),
                    orgId
            );
        }

        writeOrgAudit(orgId, principal.actorId(), "organization.create", null, Map.of("name", cleanOrgName), requestId);
        outboxPublisher.publishAudit(
                wsId,
                "organization.created",
                "organization",
                orgId,
                Map.of("organization_id", orgId, "default_workspace_id", wsId, "name", cleanOrgName)
        );

        return Map.of(
                "organization", getOrganization(orgId),
                "default_workspace", getWorkspace(wsId)
        );
    }

    public Map<String, Object> getOrganization(String organizationId) {
        String role = requireOrganizationRole(organizationId, Set.of("owner", "admin", "member"));
        Map<String, Object> row = jdbcTemplate.queryForMap(
                "SELECT organization_id, name, slug, created_at, updated_at FROM organizations WHERE organization_id = ? AND deleted_at IS NULL",
                organizationId
        );
        Map<String, Object> out = new LinkedHashMap<>(row);
        out.put("role", role);
        return out;
    }

    @Transactional
    public Map<String, Object> updateOrganization(String organizationId, String name, String requestId) {
        SessionPrincipal principal = requirePrincipal();
        requireOrganizationRole(organizationId, Set.of("owner", "admin"));
        if (isBlank(name) || name.trim().length() > 200) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "组织名称不能为空且不超过 200 字符");
        }
        Map<String, Object> before = getOrganization(organizationId);
        jdbcTemplate.update(
                "UPDATE organizations SET name = ?, updated_at = NOW() WHERE organization_id = ? AND deleted_at IS NULL",
                name.trim(),
                organizationId
        );
        writeOrgAudit(organizationId, principal.actorId(), "organization.update", before, Map.of("name", name.trim()), requestId);
        return getOrganization(organizationId);
    }

    @Transactional
    public void deleteOrganization(String organizationId, String requestId) {
        SessionPrincipal principal = requirePrincipal();
        requireOrganizationRole(organizationId, Set.of("owner"));
        Map<String, Object> before = getOrganization(organizationId);
        jdbcTemplate.update(
                "UPDATE workspaces SET deleted_at = NOW(), updated_at = NOW() WHERE organization_id = ? AND deleted_at IS NULL",
                organizationId
        );
        jdbcTemplate.update(
                "UPDATE organizations SET deleted_at = NOW(), updated_at = NOW() WHERE organization_id = ? AND deleted_at IS NULL",
                organizationId
        );
        writeOrgAudit(organizationId, principal.actorId(), "organization.delete", before, null, requestId);
    }

    public List<Map<String, Object>> listOrganizationWorkspaces(String organizationId) {
        SessionPrincipal principal = requirePrincipal();
        requireOrganizationRole(organizationId, Set.of("owner", "admin", "member"));
        List<Map<String, Object>> rows;
        if ("development".equals(principal.authKind())) {
            rows = jdbcTemplate.queryForList(
                    """
                    SELECT w.workspace_id, w.organization_id, w.name, w.slug,
                           w.reviewer_can_run_agent, 'owner' AS role, w.created_at, w.updated_at
                    FROM workspaces w
                    WHERE w.organization_id = ? AND w.deleted_at IS NULL
                    ORDER BY w.created_at ASC
                    """,
                    organizationId
            );
        } else {
            rows = jdbcTemplate.queryForList(
                    """
                    SELECT w.workspace_id, w.organization_id, w.name, w.slug,
                           w.reviewer_can_run_agent, wm.role, w.created_at, w.updated_at
                    FROM workspaces w
                    LEFT JOIN workspace_memberships wm
                      ON wm.workspace_id = w.workspace_id AND wm.user_id = ?
                    WHERE w.organization_id = ? AND w.deleted_at IS NULL
                    ORDER BY w.created_at ASC
                    """,
                    principal.userId(),
                    organizationId
            );
        }
        return rows.stream().map(this::formatWorkspaceRow).toList();
    }

    @Transactional
    public Map<String, Object> createWorkspace(String organizationId, String name, String slug) {
        SessionPrincipal principal = requirePrincipal();
        requireOrganizationRole(organizationId, Set.of("owner", "admin"));
        if (isBlank(name) || name.trim().length() > 200) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "工作空间名称不能为空且不超过 200 字符");
        }
        String wsId = hasher.newIdentifier("ws");
        String wsSlug = isBlank(slug) ? hasher.newSlug("ws") : slug.trim().toLowerCase(Locale.ROOT);
        try {
            jdbcTemplate.update(
                    """
                    INSERT INTO workspaces (workspace_id, organization_id, name, slug, reviewer_can_run_agent, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 0, NOW(), NOW())
                    """,
                    wsId, organizationId, name.trim(), wsSlug
            );
            jdbcTemplate.update(
                    """
                    INSERT INTO workspace_memberships (workspace_id, user_id, role, joined_at, updated_at)
                    VALUES (?, ?, 'owner', NOW(), NOW())
                    """,
                    wsId, principal.userId()
            );
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(HttpStatus.CONFLICT, "WORKSPACE_SLUG_CONFLICT", "工作空间标识已存在");
        }
        return getWorkspace(wsId);
    }

    // -------------------------------------------------------------------------
    // Workspaces
    // -------------------------------------------------------------------------

    public Map<String, Object> getWorkspace(String workspaceId) {
        String role = requireWorkspaceRole(workspaceId, WorkspacePermissions.CATALOG_READ);
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT workspace_id, organization_id, name, slug, reviewer_can_run_agent, created_at, updated_at
                FROM workspaces
                WHERE workspace_id = ? AND deleted_at IS NULL
                LIMIT 1
                """,
                workspaceId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "WORKSPACE_NOT_FOUND", "工作空间不存在");
        }
        Map<String, Object> out = formatWorkspaceRow(rows.getFirst());
        out.put("role", role);
        return out;
    }

    @Transactional
    public Map<String, Object> updateWorkspace(String workspaceId, Map<String, Object> body) {
        requireWorkspaceRole(workspaceId, "owner", "admin");
        Map<String, Object> current = getWorkspace(workspaceId);
        String name = body != null && body.containsKey("name") && body.get("name") != null
                ? String.valueOf(body.get("name")).trim()
                : String.valueOf(current.get("name"));
        if (name.isEmpty() || name.length() > 200) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "工作空间名称不能为空且不超过 200 字符");
        }
        boolean reviewerCanRunAgent = body != null && body.containsKey("reviewer_can_run_agent")
                ? Boolean.TRUE.equals(body.get("reviewer_can_run_agent"))
                : Boolean.TRUE.equals(current.get("reviewer_can_run_agent"));

        jdbcTemplate.update(
                "UPDATE workspaces SET name = ?, reviewer_can_run_agent = ?, updated_at = NOW() WHERE workspace_id = ? AND deleted_at IS NULL",
                name, reviewerCanRunAgent ? 1 : 0, workspaceId
        );
        return getWorkspace(workspaceId);
    }

    @Transactional
    public void deleteWorkspace(String workspaceId) {
        requireWorkspaceRole(workspaceId, "owner");
        getWorkspace(workspaceId);
        jdbcTemplate.update(
                "UPDATE workspaces SET deleted_at = NOW(), updated_at = NOW() WHERE workspace_id = ? AND deleted_at IS NULL",
                workspaceId
        );
    }

    @Transactional
    public Map<String, Object> transferWorkspace(String workspaceId, String targetUserId) {
        SessionPrincipal principal = requirePrincipal();
        requireWorkspaceRole(workspaceId, "owner");
        if (isBlank(targetUserId)) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "target_user_id 不能为空");
        }
        Integer isMember = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM workspace_memberships WHERE workspace_id = ? AND user_id = ?",
                Integer.class,
                workspaceId,
                targetUserId.trim()
        );
        if (isMember == null || isMember == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "MEMBER_NOT_FOUND", "目标用户不是该工作空间成员");
        }
        jdbcTemplate.update(
                "UPDATE workspace_memberships SET role = 'owner', updated_at = NOW() WHERE workspace_id = ? AND user_id = ?",
                workspaceId, targetUserId.trim()
        );
        if (!"development".equals(principal.authKind()) && !targetUserId.trim().equals(principal.userId())) {
            jdbcTemplate.update(
                    "UPDATE workspace_memberships SET role = 'admin', updated_at = NOW() WHERE workspace_id = ? AND user_id = ?",
                    workspaceId, principal.userId()
            );
        }
        return Map.of("workspace_id", workspaceId, "new_owner_user_id", targetUserId.trim());
    }

    // -------------------------------------------------------------------------
    // Members
    // -------------------------------------------------------------------------

    public List<Map<String, Object>> listMembers(String workspaceId) {
        requireWorkspaceRole(workspaceId, WorkspacePermissions.CATALOG_READ);
        return jdbcTemplate.queryForList(
                """
                SELECT wm.user_id, u.email, u.display_name, u.status, wm.role, wm.joined_at, wm.updated_at
                FROM workspace_memberships wm
                JOIN users u ON u.user_id = wm.user_id
                WHERE wm.workspace_id = ?
                ORDER BY wm.joined_at ASC
                """,
                workspaceId
        );
    }

    @Transactional
    public Map<String, Object> changeMemberRole(String workspaceId, String targetUserId, String newRole) {
        requireWorkspaceRole(workspaceId, "owner", "admin");
        if (newRole == null || !ASSIGNABLE_ROLES.contains(newRole.trim().toLowerCase(Locale.ROOT))) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "无效的角色: " + newRole);
        }
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT role FROM workspace_memberships WHERE workspace_id = ? AND user_id = ? LIMIT 1",
                workspaceId, targetUserId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "MEMBER_NOT_FOUND", "成员不存在");
        }
        if ("owner".equals(rows.getFirst().get("role"))) {
            ensureNotLastOwner(workspaceId);
        }
        String cleanRole = newRole.trim().toLowerCase(Locale.ROOT);
        jdbcTemplate.update(
                "UPDATE workspace_memberships SET role = ?, updated_at = NOW() WHERE workspace_id = ? AND user_id = ?",
                cleanRole, workspaceId, targetUserId
        );
        return Map.of("workspace_id", workspaceId, "user_id", targetUserId, "role", cleanRole);
    }

    @Transactional
    public void removeMember(String workspaceId, String targetUserId) {
        requireWorkspaceRole(workspaceId, "owner", "admin");
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT role FROM workspace_memberships WHERE workspace_id = ? AND user_id = ? LIMIT 1",
                workspaceId, targetUserId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "MEMBER_NOT_FOUND", "成员不存在");
        }
        if ("owner".equals(rows.getFirst().get("role"))) {
            ensureNotLastOwner(workspaceId);
        }
        jdbcTemplate.update(
                "DELETE FROM workspace_memberships WHERE workspace_id = ? AND user_id = ?",
                workspaceId, targetUserId
        );
    }

    // -------------------------------------------------------------------------
    // Invitations
    // -------------------------------------------------------------------------

    @Transactional
    public Map<String, Object> inviteMember(String workspaceId, String rawEmail, String role) {
        SessionPrincipal principal = requirePrincipal();
        requireWorkspaceRole(workspaceId, "owner", "admin");
        String email = Argon2idPasswordHasher.normalizeEmail(rawEmail);
        String cleanRole = validateRole(role, ASSIGNABLE_ROLES);

        String invitationId = hasher.newIdentifier("inv");
        String rawToken = hasher.newSecret(24);
        String tokenHash = SessionAuthFilter.sha256Hex(rawToken);
        Instant expiresAt = Instant.now().plus(Duration.ofDays(7));

        try {
            jdbcTemplate.update(
                    """
                    INSERT INTO workspace_invitations (
                        invitation_id, workspace_id, email_normalized, role, token_hash,
                        invited_by_user_id, expires_at, send_count, last_sent_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, NOW(), NOW())
                    """,
                    invitationId, workspaceId, email, cleanRole, tokenHash,
                    principal.userId(), Timestamp.from(expiresAt)
            );
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(HttpStatus.CONFLICT, "INVITATION_ALREADY_EXISTS", "该邮箱已有待处理邀请");
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("invitation_id", invitationId);
        out.put("workspace_id", workspaceId);
        out.put("email", email);
        out.put("role", cleanRole);
        out.put("token", rawToken);
        out.put("expires_at", expiresAt);
        return out;
    }

    @Transactional
    public Map<String, Object> inviteMembersBatch(String workspaceId, List<Map<String, String>> items) {
        List<Map<String, Object>> created = new ArrayList<>();
        List<Map<String, Object>> failed = new ArrayList<>();
        if (items != null) {
            for (Map<String, String> item : items) {
                String email = item.get("email");
                String role = item.get("role");
                try {
                    created.add(inviteMember(workspaceId, email, role));
                } catch (ApiException ex) {
                    failed.add(Map.of("email", email == null ? "" : email, "code", ex.getCode(), "message", ex.getMessage()));
                }
            }
        }
        return Map.of("created", created, "failed", failed);
    }

    public List<Map<String, Object>> listInvitations(String workspaceId) {
        requireWorkspaceRole(workspaceId, "owner", "admin");
        return jdbcTemplate.queryForList(
                """
                SELECT invitation_id, workspace_id, email_normalized AS email, role,
                       invited_by_user_id, expires_at, accepted_at, revoked_at,
                       send_count, last_sent_at, created_at
                FROM workspace_invitations
                WHERE workspace_id = ?
                ORDER BY created_at DESC
                """,
                workspaceId
        );
    }

    @Transactional
    public Map<String, Object> resendInvitation(String workspaceId, String invitationId) {
        requireWorkspaceRole(workspaceId, "owner", "admin");
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT invitation_id, email_normalized, role, accepted_at, revoked_at FROM workspace_invitations WHERE workspace_id = ? AND invitation_id = ? LIMIT 1",
                workspaceId, invitationId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "INVITATION_NOT_FOUND", "邀请不存在");
        }
        Map<String, Object> row = rows.getFirst();
        if (row.get("accepted_at") != null || row.get("revoked_at") != null) {
            throw new ApiException(HttpStatus.CONFLICT, "INVITATION_NOT_RESENDABLE", "邀请已接受或已撤销");
        }
        String rawToken = hasher.newSecret(24);
        Instant expiresAt = Instant.now().plus(Duration.ofDays(7));
        jdbcTemplate.update(
                """
                UPDATE workspace_invitations
                SET token_hash = ?, expires_at = ?, send_count = send_count + 1, last_sent_at = NOW()
                WHERE workspace_id = ? AND invitation_id = ?
                """,
                SessionAuthFilter.sha256Hex(rawToken), Timestamp.from(expiresAt), workspaceId, invitationId
        );
        return Map.of(
                "invitation_id", invitationId,
                "email", row.get("email_normalized"),
                "role", row.get("role"),
                "token", rawToken,
                "expires_at", expiresAt
        );
    }

    @Transactional
    public void revokeInvitation(String workspaceId, String invitationId) {
        requireWorkspaceRole(workspaceId, "owner", "admin");
        int updated = jdbcTemplate.update(
                "UPDATE workspace_invitations SET revoked_at = NOW() WHERE workspace_id = ? AND invitation_id = ? AND revoked_at IS NULL",
                workspaceId, invitationId
        );
        if (updated == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "INVITATION_NOT_FOUND", "邀请不存在或已撤销");
        }
    }

    // -------------------------------------------------------------------------
    // Invite Links
    // -------------------------------------------------------------------------

    @Transactional
    public Map<String, Object> createInviteLink(
            String workspaceId,
            String label,
            String role,
            Integer maxUses,
            Integer expiresInHours
    ) {
        SessionPrincipal principal = requirePrincipal();
        requireWorkspaceRole(workspaceId, "owner", "admin");
        if (isBlank(label) || label.trim().length() > 200) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "邀请链接名称不能为空");
        }
        String cleanRole = validateRole(role, INVITE_LINK_ROLES);
        String linkId = hasher.newIdentifier("invl");
        String rawCode = "artx_" + hasher.newSecret(18);
        String prefix = rawCode.substring(0, Math.min(12, rawCode.length()));
        Instant expiresAt = (expiresInHours != null && expiresInHours > 0)
                ? Instant.now().plus(Duration.ofHours(expiresInHours))
                : null;

        jdbcTemplate.update(
                """
                INSERT INTO workspace_invite_links (
                    invite_link_id, workspace_id, label, code_hash, code_prefix, role,
                    max_uses, used_count, expires_at, created_by_user_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, NOW())
                """,
                linkId, workspaceId, label.trim(), SessionAuthFilter.sha256Hex(rawCode), prefix,
                cleanRole, maxUses, expiresAt == null ? null : Timestamp.from(expiresAt), principal.userId()
        );
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("invite_link_id", linkId);
        out.put("workspace_id", workspaceId);
        out.put("label", label.trim());
        out.put("code", rawCode);
        out.put("code_prefix", prefix);
        out.put("role", cleanRole);
        out.put("max_uses", maxUses);
        out.put("used_count", 0);
        out.put("expires_at", expiresAt);
        return out;
    }

    public List<Map<String, Object>> listInviteLinks(String workspaceId) {
        requireWorkspaceRole(workspaceId, "owner", "admin");
        return jdbcTemplate.queryForList(
                """
                SELECT invite_link_id, workspace_id, label, code_prefix, role,
                       max_uses, used_count, expires_at, revoked_at, last_used_at, created_at
                FROM workspace_invite_links
                WHERE workspace_id = ?
                ORDER BY created_at DESC
                """,
                workspaceId
        );
    }

    @Transactional
    public Map<String, Object> rotateInviteLink(String workspaceId, String inviteLinkId) {
        requireWorkspaceRole(workspaceId, "owner", "admin");
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT invite_link_id, label, role, revoked_at FROM workspace_invite_links WHERE workspace_id = ? AND invite_link_id = ? LIMIT 1",
                workspaceId, inviteLinkId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "INVITE_LINK_NOT_FOUND", "邀请链接不存在");
        }
        if (rows.getFirst().get("revoked_at") != null) {
            throw new ApiException(HttpStatus.CONFLICT, "INVITE_LINK_REVOKED", "已撤销的邀请链接不能轮换");
        }
        String rawCode = "artx_" + hasher.newSecret(18);
        String prefix = rawCode.substring(0, Math.min(12, rawCode.length()));
        jdbcTemplate.update(
                "UPDATE workspace_invite_links SET code_hash = ?, code_prefix = ? WHERE workspace_id = ? AND invite_link_id = ?",
                SessionAuthFilter.sha256Hex(rawCode), prefix, workspaceId, inviteLinkId
        );
        return Map.of(
                "invite_link_id", inviteLinkId,
                "label", rows.getFirst().get("label"),
                "role", rows.getFirst().get("role"),
                "code", rawCode,
                "code_prefix", prefix
        );
    }

    @Transactional
    public void revokeInviteLink(String workspaceId, String inviteLinkId) {
        requireWorkspaceRole(workspaceId, "owner", "admin");
        int updated = jdbcTemplate.update(
                "UPDATE workspace_invite_links SET revoked_at = NOW() WHERE workspace_id = ? AND invite_link_id = ? AND revoked_at IS NULL",
                workspaceId, inviteLinkId
        );
        if (updated == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "INVITE_LINK_NOT_FOUND", "邀请链接不存在或已撤销");
        }
    }

    // -------------------------------------------------------------------------
    // Workspace API Keys
    // -------------------------------------------------------------------------

    @Transactional
    public Map<String, Object> createApiKey(String workspaceId, String name, String role, Integer expiresInDays) {
        SessionPrincipal principal = requirePrincipal();
        requireWorkspaceRole(workspaceId, "owner", "admin");
        if (isBlank(name) || name.trim().length() > 200) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "API Key 名称不能为空");
        }
        String cleanRole = validateRole(role, API_KEY_ROLES);
        String apiKeyId = hasher.newIdentifier("ak");
        String rawToken = "artifex_ak_" + hasher.newSecret(28);
        String prefix = rawToken.substring(0, Math.min(18, rawToken.length()));
        Instant expiresAt = (expiresInDays != null && expiresInDays > 0)
                ? Instant.now().plus(Duration.ofDays(expiresInDays))
                : null;

        jdbcTemplate.update(
                """
                INSERT INTO workspace_api_keys (
                    api_key_id, workspace_id, name, token_prefix, token_hash, role,
                    created_by_user_id, expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NOW())
                """,
                apiKeyId, workspaceId, name.trim(), prefix, SessionAuthFilter.sha256Hex(rawToken),
                cleanRole, principal.userId(), expiresAt == null ? null : Timestamp.from(expiresAt)
        );

        outboxPublisher.publishAudit(
                workspaceId,
                "workspace.api_key_created",
                "api_key",
                apiKeyId,
                Map.of("api_key_id", apiKeyId, "workspace_id", workspaceId, "role", cleanRole)
        );

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("api_key_id", apiKeyId);
        out.put("workspace_id", workspaceId);
        out.put("name", name.trim());
        out.put("token", rawToken);
        out.put("token_prefix", prefix);
        out.put("role", cleanRole);
        out.put("expires_at", expiresAt);
        return out;
    }

    public List<Map<String, Object>> listApiKeys(String workspaceId) {
        requireWorkspaceRole(workspaceId, "owner", "admin");
        return jdbcTemplate.queryForList(
                """
                SELECT api_key_id, workspace_id, name, token_prefix, role,
                       created_by_user_id, expires_at, revoked_at, last_used_at, created_at
                FROM workspace_api_keys
                WHERE workspace_id = ?
                ORDER BY created_at DESC
                """,
                workspaceId
        );
    }

    @Transactional
    public void revokeApiKey(String workspaceId, String apiKeyId) {
        requireWorkspaceRole(workspaceId, "owner", "admin");
        int updated = jdbcTemplate.update(
                "UPDATE workspace_api_keys SET revoked_at = NOW() WHERE workspace_id = ? AND api_key_id = ? AND revoked_at IS NULL",
                workspaceId, apiKeyId
        );
        if (updated == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "API_KEY_NOT_FOUND", "API Key 不存在或已撤销");
        }
    }

    // -------------------------------------------------------------------------
    // Helpers
    // -------------------------------------------------------------------------

    private SessionPrincipal requirePrincipal() {
        SessionPrincipal principal = WorkspaceContext.getPrincipal();
        if (principal == null) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "UNAUTHORIZED", "需要登录");
        }
        return principal;
    }

    private String requireOrganizationRole(String organizationId, Set<String> allowedRoles) {
        SessionPrincipal principal = requirePrincipal();
        Integer orgExists = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM organizations WHERE organization_id = ? AND deleted_at IS NULL",
                Integer.class,
                organizationId
        );
        if (orgExists == null || orgExists == 0) {
            throw new ApiException(HttpStatus.NOT_FOUND, "ORGANIZATION_NOT_FOUND", "组织不存在");
        }
        if ("development".equals(principal.authKind())) {
            return "owner";
        }
        List<String> roles = jdbcTemplate.queryForList(
                "SELECT role FROM organization_memberships WHERE organization_id = ? AND user_id = ? LIMIT 1",
                String.class,
                organizationId,
                principal.userId()
        );
        if (roles.isEmpty() || !allowedRoles.contains(roles.getFirst())) {
            throw new ApiException(HttpStatus.FORBIDDEN, "PERMISSION_DENIED", "无权操作该组织");
        }
        return roles.getFirst();
    }

    private String requireWorkspaceRole(String workspaceId, String... allowedRolesOrPermission) {
        SessionPrincipal principal = requirePrincipal();
        if ("development".equals(principal.authKind())) {
            return "owner";
        }
        List<String> roles = jdbcTemplate.queryForList(
                "SELECT role FROM workspace_memberships WHERE workspace_id = ? AND user_id = ? LIMIT 1",
                String.class,
                workspaceId,
                principal.userId()
        );
        if (roles.isEmpty()) {
            throw new ApiException(HttpStatus.FORBIDDEN, "WORKSPACE_FORBIDDEN", "无权访问该工作空间");
        }
        String role = roles.getFirst();
        if (allowedRolesOrPermission.length == 1 && allowedRolesOrPermission[0].contains(".")) {
            if (!WorkspacePermissions.roleHasPermission(role, allowedRolesOrPermission[0])) {
                throw new ApiException(HttpStatus.FORBIDDEN, "PERMISSION_DENIED", "当前角色无权执行该操作");
            }
            return role;
        }
        for (String allowed : allowedRolesOrPermission) {
            if (allowed.equals(role)) {
                return role;
            }
        }
        throw new ApiException(HttpStatus.FORBIDDEN, "PERMISSION_DENIED", "当前角色无权执行该操作");
    }

    private void ensureNotLastOwner(String workspaceId) {
        Integer ownerCount = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM workspace_memberships WHERE workspace_id = ? AND role = 'owner'",
                Integer.class,
                workspaceId
        );
        if (ownerCount == null || ownerCount <= 1) {
            throw new ApiException(HttpStatus.CONFLICT, "LAST_OWNER_PROTECTED", "不能降级或移除工作空间的最后一位 Owner");
        }
    }

    private void writeOrgAudit(String orgId, String actorId, String action, Object before, Object after, String requestId) {
        jdbcTemplate.update(
                """
                INSERT INTO organization_audit_logs (
                    audit_id, organization_id, actor_id, action, before_data, after_data, request_id, created_at
                ) VALUES (?, ?, ?, ?, CAST(? AS JSON), CAST(? AS JSON), ?, NOW())
                """,
                "oaudit_" + UUID.randomUUID().toString().replace("-", ""),
                orgId,
                actorId,
                action,
                before == null ? null : toJson(before),
                after == null ? null : toJson(after),
                requestId
        );
    }

    private Map<String, Object> formatWorkspaceRow(Map<String, Object> row) {
        Map<String, Object> out = new LinkedHashMap<>(row);
        Object rawFlag = row.get("reviewer_can_run_agent");
        boolean flag = (rawFlag instanceof Boolean b) ? b : (rawFlag instanceof Number n && n.intValue() != 0);
        out.put("reviewer_can_run_agent", flag);
        return out;
    }

    private static String validateRole(String role, Set<String> allowed) {
        if (role == null || !allowed.contains(role.trim().toLowerCase(Locale.ROOT))) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "不支持的角色: " + role);
        }
        return role.trim().toLowerCase(Locale.ROOT);
    }

    private String toJson(Object obj) {
        try {
            return objectMapper.writeValueAsString(obj);
        } catch (Exception ex) {
            return "{}";
        }
    }

    private static boolean isBlank(String s) {
        return s == null || s.isBlank();
    }
}
