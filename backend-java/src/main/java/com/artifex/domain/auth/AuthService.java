package com.artifex.domain.auth;

import com.artifex.auth.Argon2idPasswordHasher;
import com.artifex.auth.SessionAuthFilter;
import com.artifex.auth.SessionPrincipal;
import com.artifex.common.api.ApiException;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.cache.CacheKeys;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import com.artifex.outbox.OutboxPublisher;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import javax.imageio.ImageIO;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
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
public class AuthService {

    public static final int MAX_AVATAR_BYTES = 1024 * 1024;
    public static final int MAX_AVATAR_DIM = 4096;
    public static final int AVATAR_OUTPUT_DIM = 512;
    private static final int SESSION_TTL_HOURS = 24 * 7;
    private static final int LOGIN_WINDOW_SECONDS = 300;
    private static final int LOGIN_MAX_ATTEMPTS = 10;

    private static final Set<String> SUPPORTED_AVATAR_TYPES = Set.of(
            "image/jpeg", "image/png", "image/webp"
    );

    private static final Map<String, Map<String, String>> METHOD_META = Map.of(
            "password", Map.of("id", "password", "type", "local", "display_name", "密码登录"),
            "feishu", Map.of("id", "feishu", "type", "sso", "display_name", "飞书登录"),
            "dingtalk", Map.of("id", "dingtalk", "type", "sso", "display_name", "钉钉登录"),
            "wechat", Map.of("id", "wechat", "type", "sso", "display_name", "微信登录")
    );

    private final JdbcTemplate jdbcTemplate;
    private final Argon2idPasswordHasher passwordHasher;
    private final ArtifexCacheService cacheService;
    private final OutboxPublisher outboxPublisher;
    private final ArtifexProperties properties;

    public AuthService(
            JdbcTemplate jdbcTemplate,
            Argon2idPasswordHasher passwordHasher,
            ArtifexCacheService cacheService,
            OutboxPublisher outboxPublisher,
            ArtifexProperties properties
    ) {
        this.jdbcTemplate = jdbcTemplate;
        this.passwordHasher = passwordHasher;
        this.cacheService = cacheService;
        this.outboxPublisher = outboxPublisher;
        this.properties = properties;
    }

    public record IssuedSession(
            String sessionId,
            String userId,
            String email,
            String displayName,
            String sessionToken,
            String csrfToken,
            Instant expiresAt,
            boolean bootstrapRestricted
    ) {
        public Map<String, Object> toResponseData() {
            Map<String, Object> out = new LinkedHashMap<>();
            out.put("user_id", userId);
            out.put("email", email);
            out.put("display_name", displayName);
            out.put("csrf_token", csrfToken);
            out.put("expires_at", expiresAt);
            out.put("requires_bootstrap_completion", bootstrapRestricted);
            return out;
        }
    }

    public record AvatarData(
            String contentType,
            byte[] content,
            String checksumSha256,
            int sizeBytes,
            Instant updatedAt
    ) {}

    public List<Map<String, String>> listAuthMethods() {
        String raw = System.getenv("ARTIFEX_AUTH_ENABLED_METHODS");
        if (raw == null || raw.isBlank()) {
            raw = "password";
        }
        List<Map<String, String>> out = new ArrayList<>();
        for (String token : raw.split(",")) {
            String key = token.trim().toLowerCase(Locale.ROOT);
            if (METHOD_META.containsKey(key)) {
                out.add(METHOD_META.get(key));
            }
        }
        if (out.isEmpty()) {
            out.add(METHOD_META.get("password"));
        }
        return out;
    }

    public boolean isMethodEnabled(String methodId) {
        return listAuthMethods().stream().anyMatch(m -> methodId.equals(m.get("id")));
    }

    @Transactional
    public IssuedSession login(
            String rawEmail,
            String password,
            String clientIp,
            String userAgent,
            String requestId
    ) {
        if (!isMethodEnabled("password")) {
            throw new ApiException(HttpStatus.FORBIDDEN, "AUTH_METHOD_DISABLED", "登录方式 password 当前未启用");
        }
        String email = Argon2idPasswordHasher.normalizeEmail(rawEmail);
        checkAndRecordThrottle("email:" + email);
        if (clientIp != null && !clientIp.isBlank()) {
            checkAndRecordThrottle("ip:" + clientIp);
        }

        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT u.user_id, u.email, u.display_name, u.status,
                       lpc.identity_id, lpc.password_hash, lpc.bootstrap,
                       lpc.bootstrap_expires_at, lpc.bootstrap_consumed_at
                FROM users u
                JOIN auth_identities ai
                  ON ai.user_id = u.user_id AND ai.provider = 'local'
                JOIN local_password_credentials lpc
                  ON lpc.identity_id = ai.identity_id
                WHERE u.email_normalized = ?
                LIMIT 1
                """,
                email
        );

        if (rows.isEmpty()) {
            passwordHasher.verify(password == null ? "" : password, passwordHasher.dummyHash());
            writeAuthAudit(null, "login", "failed", "password", "local", requestId, clientIp, userAgent, "INVALID_CREDENTIALS");
            throw new ApiException(HttpStatus.UNAUTHORIZED, "INVALID_CREDENTIALS", "邮箱或密码错误");
        }

        Map<String, Object> row = rows.getFirst();
        String userId = String.valueOf(row.get("user_id"));
        String storedHash = row.get("password_hash") == null ? "" : String.valueOf(row.get("password_hash"));
        boolean ok = passwordHasher.isUsableHash(storedHash) && passwordHasher.verify(password == null ? "" : password, storedHash);
        if (!ok || !"active".equals(row.get("status"))) {
            writeAuthAudit(userId, "login", "failed", "password", "local", requestId, clientIp, userAgent, "INVALID_CREDENTIALS");
            throw new ApiException(HttpStatus.UNAUTHORIZED, "INVALID_CREDENTIALS", "邮箱或密码错误");
        }

        boolean isBootstrap = toBool(row.get("bootstrap"));
        boolean bootstrapRestricted = false;
        if (isBootstrap && row.get("bootstrap_consumed_at") == null) {
            Instant bootExp = toInstant(row.get("bootstrap_expires_at"));
            if (bootExp != null && !bootExp.isAfter(Instant.now())) {
                writeAuthAudit(userId, "login", "failed", "password", "local", requestId, clientIp, userAgent, "BOOTSTRAP_EXPIRED");
                throw new ApiException(HttpStatus.UNAUTHORIZED, "INVALID_CREDENTIALS", "初始管理员口令已过期");
            }
            bootstrapRestricted = true;
        }

        clearThrottle("email:" + email);
        jdbcTemplate.update(
                "UPDATE auth_identities SET last_login_at = NOW(), updated_at = NOW() WHERE identity_id = ?",
                row.get("identity_id")
        );
        IssuedSession issued = issueSession(
                userId,
                publicEmail(row.get("email")),
                String.valueOf(row.get("display_name")),
                bootstrapRestricted
        );
        writeAuthAudit(userId, "login", "succeeded", "password", "local", requestId, clientIp, userAgent, null);
        outboxPublisher.publishAudit(
                properties.auth().devWorkspaceId(),
                "auth.login_succeeded",
                "user",
                userId,
                Map.of("user_id", userId, "auth_method", "password")
        );
        return issued;
    }

    @Transactional
    public void logout(String sessionId, String rawSessionToken) {
        if (sessionId != null && !sessionId.isBlank()) {
            jdbcTemplate.update(
                    "UPDATE auth_sessions SET revoked_at = NOW() WHERE session_id = ? AND revoked_at IS NULL",
                    sessionId
            );
        }
        if (rawSessionToken != null && !rawSessionToken.isBlank()) {
            cacheService.evict(CacheKeys.session(SessionAuthFilter.sha256Hex(rawSessionToken)));
        }
    }

    public Map<String, Object> getCurrentUser() {
        SessionPrincipal principal = WorkspaceContext.getPrincipal();
        if (principal == null) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "UNAUTHORIZED", "需要登录");
        }
        if ("development".equals(principal.authKind())) {
            Map<String, Object> ws = new LinkedHashMap<>();
            ws.put("organization_id", properties.auth().devOrganizationId());
            ws.put("organization_name", properties.auth().devOrganizationId());
            ws.put("workspace_id", properties.auth().devWorkspaceId());
            ws.put("workspace_name", properties.auth().devWorkspaceId());
            ws.put("role", "owner");
            ws.put("reviewer_can_run_agent", false);

            Map<String, Object> out = new LinkedHashMap<>();
            out.put("auth_kind", "development");
            out.put("user_id", principal.actorId());
            out.put("email", null);
            out.put("display_name", "本地开发者");
            out.put("avatar_url", null);
            out.put("bootstrap_restricted", false);
            out.put("workspaces", List.of(ws));
            return out;
        }

        List<Map<String, Object>> users = jdbcTemplate.queryForList(
                "SELECT user_id, email, display_name, status FROM users WHERE user_id = ? LIMIT 1",
                principal.userId()
        );
        if (users.isEmpty()) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "UNAUTHORIZED", "账号不存在");
        }
        Map<String, Object> user = users.getFirst();

        List<Map<String, Object>> avatarRows = jdbcTemplate.queryForList(
                "SELECT updated_at FROM user_avatars WHERE user_id = ? LIMIT 1",
                principal.userId()
        );
        String avatarUrl = null;
        if (!avatarRows.isEmpty() && avatarRows.getFirst().get("updated_at") != null) {
            Instant upd = toInstant(avatarRows.getFirst().get("updated_at"));
            if (upd != null) {
                long micros = upd.getEpochSecond() * 1_000_000L + upd.getNano() / 1_000L;
                avatarUrl = "/api/v1/auth/me/avatar?v=" + micros;
            }
        }

        List<Map<String, Object>> workspaces = jdbcTemplate.queryForList(
                """
                SELECT o.organization_id,
                       o.name AS organization_name,
                       w.workspace_id,
                       w.name AS workspace_name,
                       wm.role,
                       w.reviewer_can_run_agent
                FROM workspace_memberships wm
                JOIN workspaces w ON w.workspace_id = wm.workspace_id AND w.deleted_at IS NULL
                JOIN organizations o ON o.organization_id = w.organization_id AND o.deleted_at IS NULL
                WHERE wm.user_id = ?
                ORDER BY wm.joined_at ASC
                """,
                principal.userId()
        );
        List<Map<String, Object>> formattedWs = new ArrayList<>();
        for (Map<String, Object> w : workspaces) {
            Map<String, Object> item = new LinkedHashMap<>(w);
            item.put("reviewer_can_run_agent", toBool(w.get("reviewer_can_run_agent")));
            formattedWs.add(item);
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("auth_kind", principal.authKind());
        out.put("user_id", user.get("user_id"));
        out.put("email", publicEmail(user.get("email")));
        out.put("display_name", user.get("display_name"));
        out.put("avatar_url", avatarUrl);
        out.put("bootstrap_restricted", principal.bootstrapRestricted());
        out.put("workspaces", formattedWs);
        return out;
    }

    public AvatarData getCurrentUserAvatar() {
        String userId = requireRealUserId();
        List<AvatarData> rows = jdbcTemplate.query(
                """
                SELECT content_type, content, checksum_sha256, size_bytes, updated_at
                FROM user_avatars
                WHERE user_id = ?
                LIMIT 1
                """,
                (rs, idx) -> new AvatarData(
                        rs.getString("content_type"),
                        rs.getBytes("content"),
                        rs.getString("checksum_sha256"),
                        rs.getInt("size_bytes"),
                        rs.getTimestamp("updated_at").toInstant()
                ),
                userId
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.NOT_FOUND, "AVATAR_NOT_FOUND", "尚未设置头像");
        }
        return rows.getFirst();
    }

    @Transactional
    public Map<String, Object> uploadCurrentUserAvatar(byte[] content, String declaredContentType) {
        String userId = requireRealUserId();
        if (declaredContentType == null || !SUPPORTED_AVATAR_TYPES.contains(declaredContentType)) {
            throw new ApiException(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "UNSUPPORTED_AVATAR_TYPE", "头像仅支持 PNG、JPEG 或 WebP");
        }
        if (content == null || content.length == 0) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "INVALID_IMAGE", "头像文件为空");
        }
        if (content.length > MAX_AVATAR_BYTES) {
            throw new ApiException(HttpStatus.PAYLOAD_TOO_LARGE, "FILE_TOO_LARGE", "头像大小不能超过 1 MB");
        }

        byte[] normalizedBytes = normalizeAvatarImage(content, declaredContentType);
        if (normalizedBytes.length > MAX_AVATAR_BYTES) {
            throw new ApiException(HttpStatus.PAYLOAD_TOO_LARGE, "FILE_TOO_LARGE", "处理后的头像大小不能超过 1 MB");
        }
        String checksum = SessionAuthFilter.sha256Hex(new String(normalizedBytes, java.nio.charset.StandardCharsets.ISO_8859_1));
        Instant now = Instant.now();
        jdbcTemplate.update(
                """
                INSERT INTO user_avatars (user_id, content_type, content, size_bytes, checksum_sha256, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON DUPLICATE KEY UPDATE
                    content_type = VALUES(content_type),
                    content = VALUES(content),
                    size_bytes = VALUES(size_bytes),
                    checksum_sha256 = VALUES(checksum_sha256),
                    updated_at = VALUES(updated_at)
                """,
                userId,
                declaredContentType,
                normalizedBytes,
                normalizedBytes.length,
                checksum,
                Timestamp.from(now),
                Timestamp.from(now)
        );
        long micros = now.getEpochSecond() * 1_000_000L + now.getNano() / 1_000L;
        return Map.of(
                "avatar_url", "/api/v1/auth/me/avatar?v=" + micros,
                "content_type", declaredContentType,
                "size_bytes", normalizedBytes.length,
                "updated_at", now
        );
    }

    @Transactional
    public void deleteCurrentUserAvatar() {
        String userId = requireRealUserId();
        jdbcTemplate.update("DELETE FROM user_avatars WHERE user_id = ?", userId);
    }

    @Transactional
    public IssuedSession completeBootstrap(
            String rawEmail,
            String password,
            String displayName,
            String organizationName,
            String workspaceName
    ) {
        SessionPrincipal principal = WorkspaceContext.getPrincipal();
        if (principal == null || !principal.bootstrapRestricted()) {
            throw new ApiException(HttpStatus.CONFLICT, "BOOTSTRAP_ALREADY_COMPLETED", "owner 账号已经完成初始化");
        }
        String email = Argon2idPasswordHasher.normalizeEmail(rawEmail);
        String newHash = passwordHasher.hash(password);
        String cleanDisplayName = (displayName == null || displayName.isBlank()) ? "Owner" : displayName.trim();

        Integer emailTaken = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM users WHERE email_normalized = ? AND user_id <> ?",
                Integer.class,
                email,
                principal.userId()
        );
        if (emailTaken != null && emailTaken > 0) {
            throw new ApiException(HttpStatus.CONFLICT, "ACCOUNT_CONFLICT", "该邮箱已被使用");
        }

        jdbcTemplate.update(
                "UPDATE users SET email = ?, email_normalized = ?, display_name = ?, updated_at = NOW() WHERE user_id = ?",
                email,
                email,
                cleanDisplayName,
                principal.userId()
        );
        jdbcTemplate.update(
                "UPDATE auth_identities SET subject = ?, email_at_link = ?, updated_at = NOW() WHERE user_id = ? AND provider = 'local'",
                email,
                email,
                principal.userId()
        );
        jdbcTemplate.update(
                """
                UPDATE local_password_credentials lpc
                JOIN auth_identities ai ON ai.identity_id = lpc.identity_id
                SET lpc.password_hash = ?,
                    lpc.bootstrap = 0,
                    lpc.bootstrap_consumed_at = NOW(),
                    lpc.password_changed_at = NOW()
                WHERE ai.user_id = ? AND ai.provider = 'local'
                """,
                newHash,
                principal.userId()
        );
        if (organizationName != null && !organizationName.isBlank()) {
            jdbcTemplate.update(
                    """
                    UPDATE organizations o
                    JOIN organization_memberships om ON om.organization_id = o.organization_id
                    SET o.name = ?, o.updated_at = NOW()
                    WHERE om.user_id = ? AND om.role = 'owner' AND o.deleted_at IS NULL
                    """,
                    organizationName.trim(),
                    principal.userId()
            );
        }
        if (workspaceName != null && !workspaceName.isBlank()) {
            jdbcTemplate.update(
                    """
                    UPDATE workspaces w
                    JOIN workspace_memberships wm ON wm.workspace_id = w.workspace_id
                    SET w.name = ?, w.updated_at = NOW()
                    WHERE wm.user_id = ? AND wm.role = 'owner' AND w.deleted_at IS NULL
                    """,
                    workspaceName.trim(),
                    principal.userId()
            );
        }
        // Revoke old bootstrap session and issue full session
        if (principal.sessionId() != null) {
            jdbcTemplate.update("UPDATE auth_sessions SET revoked_at = NOW() WHERE session_id = ?", principal.sessionId());
        }
        return issueSession(principal.userId(), email, cleanDisplayName, false);
    }

    @Transactional
    public IssuedSession acceptInvitation(String rawToken, String password, String displayName, String clientIp) {
        if (!isMethodEnabled("password")) {
            throw new ApiException(HttpStatus.FORBIDDEN, "AUTH_METHOD_DISABLED", "登录方式 password 当前未启用");
        }
        if (rawToken == null || rawToken.isBlank()) {
            throw new ApiException(HttpStatus.GONE, "INVITATION_INVALID", "邀请无效或已过期");
        }
        checkAndRecordThrottle("invitation:" + SessionAuthFilter.sha256Hex(rawToken));
        if (clientIp != null && !clientIp.isBlank()) {
            checkAndRecordThrottle("ip:" + clientIp);
        }

        String tokenHash = SessionAuthFilter.sha256Hex(rawToken.trim());
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT i.invitation_id, i.workspace_id, i.email_normalized, i.role,
                       i.expires_at, i.accepted_at, i.revoked_at, w.organization_id
                FROM workspace_invitations i
                JOIN workspaces w ON w.workspace_id = i.workspace_id AND w.deleted_at IS NULL
                WHERE i.token_hash = ?
                LIMIT 1
                """,
                tokenHash
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.GONE, "INVITATION_INVALID", "邀请无效或已过期");
        }
        Map<String, Object> inv = rows.getFirst();
        Instant expiresAt = toInstant(inv.get("expires_at"));
        if (inv.get("revoked_at") != null || inv.get("accepted_at") != null
                || (expiresAt != null && !expiresAt.isAfter(Instant.now()))) {
            throw new ApiException(HttpStatus.GONE, "INVITATION_INVALID", "邀请无效或已过期");
        }

        String email = String.valueOf(inv.get("email_normalized"));
        String userId = findOrCreateLocalUser(email, password, displayName);
        ensureMemberships(userId, String.valueOf(inv.get("organization_id")), String.valueOf(inv.get("workspace_id")), String.valueOf(inv.get("role")));

        jdbcTemplate.update(
                "UPDATE workspace_invitations SET accepted_at = NOW() WHERE invitation_id = ?",
                inv.get("invitation_id")
        );
        clearThrottle("invitation:" + SessionAuthFilter.sha256Hex(rawToken));
        Map<String, Object> user = jdbcTemplate.queryForMap(
                "SELECT email, display_name FROM users WHERE user_id = ?",
                userId
        );
        return issueSession(userId, publicEmail(user.get("email")), String.valueOf(user.get("display_name")), false);
    }

    public Map<String, Object> previewInviteLink(String rawCode) {
        if (rawCode == null || rawCode.isBlank()) {
            throw new ApiException(HttpStatus.GONE, "INVITE_LINK_INVALID", "邀请码无效或已失效");
        }
        Map<String, Object> link = findActiveInviteLink(rawCode.trim());
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("workspace_name", link.get("workspace_name"));
        out.put("role", link.get("role"));
        out.put("expires_at", link.get("expires_at"));
        return out;
    }

    @Transactional
    public IssuedSession joinViaInviteLink(
            String rawCode,
            String rawEmail,
            String password,
            String displayName,
            String clientIp
    ) {
        if (!isMethodEnabled("password")) {
            throw new ApiException(HttpStatus.FORBIDDEN, "AUTH_METHOD_DISABLED", "登录方式 password 当前未启用");
        }
        String email = Argon2idPasswordHasher.normalizeEmail(rawEmail);
        checkAndRecordThrottle("email:" + email);
        if (clientIp != null && !clientIp.isBlank()) {
            checkAndRecordThrottle("ip:" + clientIp);
        }
        if (rawCode == null || rawCode.isBlank()) {
            throw new ApiException(HttpStatus.GONE, "INVITE_LINK_INVALID", "邀请码无效或已失效");
        }
        Map<String, Object> link = findActiveInviteLink(rawCode.trim());
        String userId = findOrCreateLocalUser(email, password, displayName);
        ensureMemberships(userId, String.valueOf(link.get("organization_id")), String.valueOf(link.get("workspace_id")), String.valueOf(link.get("role")));

        jdbcTemplate.update(
                "UPDATE workspace_invite_links SET used_count = used_count + 1, last_used_at = NOW() WHERE invite_link_id = ?",
                link.get("invite_link_id")
        );
        clearThrottle("email:" + email);
        Map<String, Object> user = jdbcTemplate.queryForMap(
                "SELECT email, display_name FROM users WHERE user_id = ?",
                userId
        );
        return issueSession(userId, publicEmail(user.get("email")), String.valueOf(user.get("display_name")), false);
    }

    public IssuedSession issueSession(String userId, String email, String displayName, boolean bootstrapRestricted) {
        String sessionId = passwordHasher.newIdentifier("sess");
        String sessionToken = passwordHasher.newSecret(32);
        String csrfToken = passwordHasher.newSecret(24);
        Instant expiresAt = Instant.now().plus(Duration.ofHours(SESSION_TTL_HOURS));

        jdbcTemplate.update(
                """
                INSERT INTO auth_sessions (
                    session_id, user_id, token_hash, csrf_token_hash,
                    bootstrap_restricted, expires_at, last_seen_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, NOW(), NOW())
                """,
                sessionId,
                userId,
                SessionAuthFilter.sha256Hex(sessionToken),
                SessionAuthFilter.sha256Hex(csrfToken),
                bootstrapRestricted ? 1 : 0,
                Timestamp.from(expiresAt)
        );
        return new IssuedSession(sessionId, userId, email, displayName, sessionToken, csrfToken, expiresAt, bootstrapRestricted);
    }

    // -------------------------------------------------------------------------
    // Helpers
    // -------------------------------------------------------------------------

    private Map<String, Object> findActiveInviteLink(String rawCode) {
        String codeHash = SessionAuthFilter.sha256Hex(rawCode);
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                """
                SELECT l.invite_link_id, l.workspace_id, l.role, l.max_uses, l.used_count,
                       l.expires_at, l.revoked_at, w.name AS workspace_name, w.organization_id
                FROM workspace_invite_links l
                JOIN workspaces w ON w.workspace_id = l.workspace_id AND w.deleted_at IS NULL
                WHERE l.code_hash = ?
                LIMIT 1
                """,
                codeHash
        );
        if (rows.isEmpty()) {
            throw new ApiException(HttpStatus.GONE, "INVITE_LINK_INVALID", "邀请码无效或已失效");
        }
        Map<String, Object> link = rows.getFirst();
        Instant expiresAt = toInstant(link.get("expires_at"));
        Integer maxUses = link.get("max_uses") instanceof Number n ? n.intValue() : null;
        int usedCount = link.get("used_count") instanceof Number n ? n.intValue() : 0;
        if (link.get("revoked_at") != null
                || (expiresAt != null && !expiresAt.isAfter(Instant.now()))
                || (maxUses != null && usedCount >= maxUses)) {
            throw new ApiException(HttpStatus.GONE, "INVITE_LINK_INVALID", "邀请码无效或已失效");
        }
        return link;
    }

    private String findOrCreateLocalUser(String normalizedEmail, String password, String displayName) {
        List<Map<String, Object>> existing = jdbcTemplate.queryForList(
                """
                SELECT u.user_id, u.status, lpc.password_hash
                FROM users u
                LEFT JOIN auth_identities ai ON ai.user_id = u.user_id AND ai.provider = 'local'
                LEFT JOIN local_password_credentials lpc ON lpc.identity_id = ai.identity_id
                WHERE u.email_normalized = ?
                LIMIT 1
                """,
                normalizedEmail
        );
        if (!existing.isEmpty()) {
            Map<String, Object> row = existing.getFirst();
            String storedHash = row.get("password_hash") == null ? "" : String.valueOf(row.get("password_hash"));
            if (!"active".equals(row.get("status"))
                    || !passwordHasher.isUsableHash(storedHash)
                    || !passwordHasher.verify(password == null ? "" : password, storedHash)) {
                throw new ApiException(HttpStatus.UNAUTHORIZED, "INVALID_CREDENTIALS", "已有账号密码错误");
            }
            return String.valueOf(row.get("user_id"));
        }

        String hash = passwordHasher.hash(password);
        String userId = passwordHasher.newIdentifier("usr");
        String identityId = passwordHasher.newIdentifier("ident");
        String name = (displayName == null || displayName.isBlank())
                ? normalizedEmail.substring(0, normalizedEmail.indexOf('@'))
                : displayName.trim();
        try {
            jdbcTemplate.update(
                    """
                    INSERT INTO users (user_id, email, email_normalized, display_name, status, created_via, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'active', 'local', NOW(), NOW())
                    """,
                    userId, normalizedEmail, normalizedEmail, name
            );
            jdbcTemplate.update(
                    """
                    INSERT INTO auth_identities (identity_id, user_id, provider, subject, email_at_link, email_verified, display_name, created_at, updated_at)
                    VALUES (?, ?, 'local', ?, ?, 1, ?, NOW(), NOW())
                    """,
                    identityId, userId, normalizedEmail, normalizedEmail, name
            );
            jdbcTemplate.update(
                    """
                    INSERT INTO local_password_credentials (identity_id, password_hash, bootstrap, password_changed_at)
                    VALUES (?, ?, 0, NOW())
                    """,
                    identityId, hash
            );
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(HttpStatus.CONFLICT, "ACCOUNT_CONFLICT", "账号已存在，请重试");
        }
        return userId;
    }

    private void ensureMemberships(String userId, String orgId, String workspaceId, String role) {
        jdbcTemplate.update(
                """
                INSERT IGNORE INTO organization_memberships (organization_id, user_id, role, joined_at)
                VALUES (?, ?, 'member', NOW())
                """,
                orgId,
                userId
        );
        jdbcTemplate.update(
                """
                INSERT INTO workspace_memberships (workspace_id, user_id, role, joined_at, updated_at)
                VALUES (?, ?, ?, NOW(), NOW())
                ON DUPLICATE KEY UPDATE updated_at = NOW()
                """,
                workspaceId,
                userId,
                role
        );
    }

    private void checkAndRecordThrottle(String rawKey) {
        String key = SessionAuthFilter.sha256Hex(rawKey);
        Instant now = Instant.now();
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT attempt_count, window_started_at, blocked_until FROM auth_login_throttles WHERE throttle_key = ? LIMIT 1",
                key
        );
        if (rows.isEmpty()) {
            jdbcTemplate.update(
                    """
                    INSERT INTO auth_login_throttles (throttle_key, attempt_count, window_started_at, blocked_until, updated_at)
                    VALUES (?, 1, ?, NULL, ?)
                    ON DUPLICATE KEY UPDATE attempt_count = attempt_count + 1, updated_at = VALUES(updated_at)
                    """,
                    key, Timestamp.from(now), Timestamp.from(now)
            );
            return;
        }
        Map<String, Object> row = rows.getFirst();
        Instant blockedUntil = toInstant(row.get("blocked_until"));
        if (blockedUntil != null && blockedUntil.isAfter(now)) {
            long retryAfter = Math.max(1L, Duration.between(now, blockedUntil).getSeconds());
            throw new ApiException(
                    HttpStatus.TOO_MANY_REQUESTS,
                    "LOGIN_RATE_LIMITED",
                    "登录尝试过于频繁，请稍后重试",
                    null,
                    Map.of("Retry-After", String.valueOf(retryAfter))
            );
        }
        Instant windowStart = toInstant(row.get("window_started_at"));
        int attempts = row.get("attempt_count") instanceof Number n ? n.intValue() : 0;
        if (windowStart == null || Duration.between(windowStart, now).getSeconds() >= LOGIN_WINDOW_SECONDS) {
            jdbcTemplate.update(
                    "UPDATE auth_login_throttles SET attempt_count = 1, window_started_at = ?, blocked_until = NULL, updated_at = ? WHERE throttle_key = ?",
                    Timestamp.from(now), Timestamp.from(now), key
            );
            return;
        }
        int nextAttempts = attempts + 1;
        Instant nextBlock = nextAttempts >= LOGIN_MAX_ATTEMPTS ? now.plusSeconds(LOGIN_WINDOW_SECONDS) : null;
        jdbcTemplate.update(
                "UPDATE auth_login_throttles SET attempt_count = ?, blocked_until = ?, updated_at = ? WHERE throttle_key = ?",
                nextAttempts, nextBlock == null ? null : Timestamp.from(nextBlock), Timestamp.from(now), key
        );
        if (nextBlock != null) {
            throw new ApiException(
                    HttpStatus.TOO_MANY_REQUESTS,
                    "LOGIN_RATE_LIMITED",
                    "登录尝试过于频繁，请稍后重试",
                    null,
                    Map.of("Retry-After", String.valueOf(LOGIN_WINDOW_SECONDS))
            );
        }
    }

    private void clearThrottle(String rawKey) {
        jdbcTemplate.update(
                "DELETE FROM auth_login_throttles WHERE throttle_key = ?",
                SessionAuthFilter.sha256Hex(rawKey)
        );
    }

    private void writeAuthAudit(
            String userId,
            String action,
            String result,
            String authMethod,
            String provider,
            String requestId,
            String clientIp,
            String userAgent,
            String errorCode
    ) {
        jdbcTemplate.update(
                """
                INSERT INTO auth_audit_logs (
                    audit_id, user_id, action, result, auth_method, provider,
                    request_id, client_ip, user_agent, error_code, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NOW())
                """,
                "aaudit_" + UUID.randomUUID().toString().replace("-", ""),
                userId,
                action,
                result,
                authMethod,
                provider,
                requestId,
                clientIp,
                userAgent != null && userAgent.length() > 500 ? userAgent.substring(0, 500) : userAgent,
                errorCode
        );
    }

    private byte[] normalizeAvatarImage(byte[] content, String contentType) {
        if ("image/webp".equals(contentType)) {
            if (content.length < 12
                    || content[0] != 'R' || content[1] != 'I' || content[2] != 'F' || content[3] != 'F'
                    || content[8] != 'W' || content[9] != 'E' || content[10] != 'B' || content[11] != 'P') {
                throw new ApiException(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "UNSUPPORTED_AVATAR_TYPE", "头像内容与文件类型不匹配");
            }
            return content;
        }
        if ("image/png".equals(contentType)) {
            if (content.length < 8 || (content[0] & 0xFF) != 0x89 || content[1] != 'P' || content[2] != 'N' || content[3] != 'G') {
                throw new ApiException(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "UNSUPPORTED_AVATAR_TYPE", "头像内容与文件类型不匹配");
            }
        } else if ("image/jpeg".equals(contentType)) {
            if (content.length < 3 || (content[0] & 0xFF) != 0xFF || (content[1] & 0xFF) != 0xD8) {
                throw new ApiException(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "UNSUPPORTED_AVATAR_TYPE", "头像内容与文件类型不匹配");
            }
        }
        try {
            BufferedImage src = ImageIO.read(new ByteArrayInputStream(content));
            if (src == null || src.getWidth() <= 0 || src.getHeight() <= 0
                    || src.getWidth() > MAX_AVATAR_DIM || src.getHeight() > MAX_AVATAR_DIM) {
                throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "INVALID_IMAGE", "头像尺寸无效或无法读取");
            }
            int w = src.getWidth();
            int h = src.getHeight();
            if (w > AVATAR_OUTPUT_DIM || h > AVATAR_OUTPUT_DIM) {
                double scale = Math.min((double) AVATAR_OUTPUT_DIM / w, (double) AVATAR_OUTPUT_DIM / h);
                w = Math.max(1, (int) Math.round(w * scale));
                h = Math.max(1, (int) Math.round(h * scale));
            }
            int imgType = "image/jpeg".equals(contentType) ? BufferedImage.TYPE_INT_RGB : BufferedImage.TYPE_INT_ARGB;
            BufferedImage dst = new BufferedImage(w, h, imgType);
            Graphics2D g = dst.createGraphics();
            g.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BILINEAR);
            g.drawImage(src, 0, 0, w, h, null);
            g.dispose();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            ImageIO.write(dst, "image/jpeg".equals(contentType) ? "jpg" : "png", out);
            return out.toByteArray();
        } catch (ApiException ex) {
            throw ex;
        } catch (Exception ex) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "INVALID_IMAGE", "无法读取这张头像图片");
        }
    }

    private String requireRealUserId() {
        SessionPrincipal principal = WorkspaceContext.getPrincipal();
        if (principal == null || principal.userId() == null || principal.userId().isBlank()
                || "development".equals(principal.authKind())) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "UNAUTHORIZED", "需要真实登录会话");
        }
        return principal.userId();
    }

    private static String publicEmail(Object raw) {
        if (raw == null) return null;
        String s = String.valueOf(raw);
        return s.endsWith(".invalid") ? null : s;
    }

    private static Instant toInstant(Object raw) {
        if (raw == null) return null;
        if (raw instanceof Timestamp ts) return ts.toInstant();
        if (raw instanceof java.time.LocalDateTime ldt) return ldt.toInstant(java.time.ZoneOffset.UTC);
        if (raw instanceof Instant i) return i;
        return Instant.parse(raw.toString());
    }

    private static boolean toBool(Object val) {
        if (val instanceof Boolean b) return b;
        if (val instanceof Number n) return n.intValue() != 0;
        return false;
    }
}
