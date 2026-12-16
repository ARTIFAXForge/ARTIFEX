package com.artifex.auth;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Optional;

/**
 * Queries auth_sessions, users, and workspace_memberships directly to stay
 * 100% compatible with the existing Python session cookies.
 */
@Repository
public class AuthSessionRepository {

    private final JdbcTemplate jdbcTemplate;

    public AuthSessionRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    public record SessionRecord(
            String sessionId,
            String userId,
            String csrfTokenHash,
            boolean bootstrapRestricted,
            Instant expiresAt,
            Instant revokedAt,
            String userStatus
    ) {}

    public Optional<SessionRecord> findByTokenHash(String tokenHash) {
        String sql = """
                SELECT s.session_id,
                       s.user_id,
                       s.csrf_token_hash,
                       s.bootstrap_restricted,
                       s.expires_at,
                       s.revoked_at,
                       u.status AS user_status
                FROM auth_sessions s
                JOIN users u ON u.user_id = s.user_id
                WHERE s.token_hash = ?
                LIMIT 1
                """;
        List<SessionRecord> rows = jdbcTemplate.query(sql, (rs, i) -> {
            Timestamp exp = rs.getTimestamp("expires_at");
            Timestamp rev = rs.getTimestamp("revoked_at");
            return new SessionRecord(
                    rs.getString("session_id"),
                    rs.getString("user_id"),
                    rs.getString("csrf_token_hash"),
                    rs.getBoolean("bootstrap_restricted"),
                    exp != null ? exp.toInstant() : Instant.EPOCH,
                    rev != null ? rev.toInstant() : null,
                    rs.getString("user_status")
            );
        }, tokenHash);
        return rows.stream().findFirst();
    }

    public Optional<String> findWorkspaceRole(String userId, String workspaceId) {
        String sql = """
                SELECT role
                FROM workspace_memberships
                WHERE user_id = ? AND workspace_id = ?
                LIMIT 1
                """;
        List<String> roles = jdbcTemplate.queryForList(sql, String.class, userId, workspaceId);
        return roles.stream().findFirst();
    }

    public Optional<String> findDefaultWorkspaceForUser(String userId) {
        String sql = """
                SELECT workspace_id
                FROM workspace_memberships
                WHERE user_id = ?
                ORDER BY joined_at ASC
                LIMIT 1
                """;
        List<String> ids = jdbcTemplate.queryForList(sql, String.class, userId);
        return ids.stream().findFirst();
    }
}
