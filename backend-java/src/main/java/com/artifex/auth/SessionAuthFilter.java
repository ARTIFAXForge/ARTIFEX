package com.artifex.auth;

import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.cache.ArtifexCacheService;
import com.artifex.common.cache.CacheKeys;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.Cookie;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.time.Instant;
import java.util.HexFormat;
import java.util.Optional;
import java.util.Set;

/**
 * Session, Workspace API Key, and dev_auto_login authentication filter compatible
 * with ARTIFEX auth_sessions, workspace_api_keys, X-Workspace-ID, and CSRF checks.
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 10)
public class SessionAuthFilter extends OncePerRequestFilter {

    private static final Set<String> SAFE_METHODS = Set.of("GET", "HEAD", "OPTIONS", "TRACE");

    private final AuthSessionRepository sessionRepository;
    private final ArtifexCacheService cacheService;
    private final ArtifexProperties properties;
    private final ObjectMapper objectMapper;

    public SessionAuthFilter(
            AuthSessionRepository sessionRepository,
            ArtifexCacheService cacheService,
            ArtifexProperties properties,
            ObjectMapper objectMapper
    ) {
        this.sessionRepository = sessionRepository;
        this.cacheService = cacheService;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getRequestURI();
        return path.startsWith("/actuator")
                || path.equals("/api/v1/health")
                || path.equals("/api/v1/health/java")
                || path.equals("/api/v1/auth/methods")
                || path.equals("/api/v1/auth/login")
                || path.equals("/api/v1/auth/invitations/accept")
                || path.equals("/api/v1/auth/invite-links/preview")
                || path.equals("/api/v1/auth/invite-links/join")
                || (path.startsWith("/api/v1/auth/sso/") && (path.endsWith("/authorize") || path.endsWith("/callback")));
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain
    ) throws ServletException, IOException {
        try {
            String path = request.getRequestURI();
            boolean userLevelEndpoint = isUserLevelEndpoint(path);
            String requestedWorkspace = request.getHeader("X-Workspace-ID");

            // 1. Bearer Workspace API Key authentication
            String bearer = extractBearerToken(request);
            if (bearer != null) {
                Optional<SessionPrincipal> apiKeyPrincipal = authenticateApiKey(bearer, requestedWorkspace);
                if (apiKeyPrincipal.isEmpty()) {
                    writeError(response, HttpServletResponse.SC_UNAUTHORIZED, "UNAUTHORIZED", "API Key 无效或已失效");
                    return;
                }
                SessionPrincipal resolved = apiKeyPrincipal.get();
                if (resolved.workspaceId() == null || resolved.workspaceId().isBlank()) {
                    writeError(response, HttpServletResponse.SC_FORBIDDEN, "WORKSPACE_FORBIDDEN", "当前 API Key 无权访问指定 Workspace");
                    return;
                }
                WorkspaceContext.setPrincipal(resolved);
                WorkspaceContext.setWorkspaceId(resolved.workspaceId());
                filterChain.doFilter(request, response);
                return;
            }

            // 2. Session cookie authentication
            String rawCookie = extractSessionCookie(request);
            if (rawCookie != null && !rawCookie.isBlank()) {
                Optional<SessionPrincipal> principal = authenticateSessionCookie(
                        request, rawCookie, requestedWorkspace
                );
                if (principal.isEmpty()) {
                    writeError(response, HttpServletResponse.SC_UNAUTHORIZED, "UNAUTHORIZED", "登录会话无效或已过期");
                    return;
                }
                SessionPrincipal resolved = principal.get();
                if (!userLevelEndpoint && (resolved.workspaceId() == null || resolved.workspaceId().isBlank())) {
                    writeError(response, HttpServletResponse.SC_FORBIDDEN, "WORKSPACE_FORBIDDEN", "当前账号无权访问指定 Workspace");
                    return;
                }
                WorkspaceContext.setPrincipal(resolved);
                if (resolved.workspaceId() != null && !resolved.workspaceId().isBlank()) {
                    WorkspaceContext.setWorkspaceId(resolved.workspaceId());
                }
                filterChain.doFilter(request, response);
                return;
            }

            // 3. Development auto-login mode
            if ("dev_auto_login".equalsIgnoreCase(properties.auth().mode())) {
                String workspaceId = (requestedWorkspace != null && !requestedWorkspace.isBlank())
                        ? requestedWorkspace.trim()
                        : properties.auth().devWorkspaceId();
                SessionPrincipal devPrincipal = new SessionPrincipal(
                        "development",
                        "dev:local",
                        "dev:local",
                        null,
                        workspaceId,
                        "owner",
                        false,
                        Instant.now().plus(Duration.ofHours(12))
                );
                WorkspaceContext.setPrincipal(devPrincipal);
                WorkspaceContext.setWorkspaceId(workspaceId);
                filterChain.doFilter(request, response);
                return;
            }

            writeError(response, HttpServletResponse.SC_UNAUTHORIZED, "UNAUTHORIZED", "需要登录");
        } finally {
            WorkspaceContext.clear();
        }
    }

    private static boolean isUserLevelEndpoint(String path) {
        return path.startsWith("/api/v1/auth/")
                || path.startsWith("/api/v1/users/me")
                || path.startsWith("/api/v1/organizations")
                || path.startsWith("/api/v1/workspaces");
    }

    private Optional<SessionPrincipal> authenticateApiKey(String rawToken, String requestedWorkspace) {
        String tokenHash = sha256Hex(rawToken);
        Optional<AuthSessionRepository.ApiKeyRecord> opt = sessionRepository.findApiKeyByTokenHash(tokenHash);
        if (opt.isEmpty()) {
            return Optional.empty();
        }
        AuthSessionRepository.ApiKeyRecord rec = opt.get();
        if (rec.revokedAt() != null || (rec.expiresAt() != null && !rec.expiresAt().isAfter(Instant.now()))) {
            return Optional.empty();
        }
        if (requestedWorkspace != null && !requestedWorkspace.isBlank()
                && !requestedWorkspace.trim().equals(rec.workspaceId())) {
            return Optional.of(new SessionPrincipal(
                    "api_key",
                    null,
                    "api_key:" + rec.apiKeyId(),
                    null,
                    null,
                    rec.role(),
                    false,
                    rec.expiresAt()
            ));
        }
        try {
            sessionRepository.touchApiKeyLastUsed(rec.apiKeyId());
        } catch (Exception ignored) {
            // best effort
        }
        return Optional.of(new SessionPrincipal(
                "api_key",
                null,
                "api_key:" + rec.apiKeyId(),
                null,
                rec.workspaceId(),
                rec.role(),
                false,
                rec.expiresAt()
        ));
    }

    private Optional<SessionPrincipal> authenticateSessionCookie(
            HttpServletRequest request,
            String rawToken,
            String requestedWorkspace
    ) {
        String tokenHash = sha256Hex(rawToken);
        String cacheKey = CacheKeys.session(tokenHash);
        Duration cacheTtl = Duration.ofSeconds(Math.max(10L, properties.auth().sessionCacheTtlSeconds()));

        Optional<AuthSessionRepository.SessionRecord> recordOpt = cacheService.getOrLoad(
                cacheKey,
                new TypeReference<>() {},
                cacheTtl,
                () -> sessionRepository.findByTokenHash(tokenHash)
        );
        if (recordOpt.isEmpty()) {
            return Optional.empty();
        }
        AuthSessionRepository.SessionRecord record = recordOpt.get();
        if (record.revokedAt() != null
                || !record.expiresAt().isAfter(Instant.now())
                || !"active".equals(record.userStatus())) {
            cacheService.evict(cacheKey);
            return Optional.empty();
        }

        if (!SAFE_METHODS.contains(request.getMethod())) {
            String csrfHeader = request.getHeader("X-CSRF-Token");
            if (csrfHeader == null || !MessageDigest.isEqual(
                    sha256Hex(csrfHeader).getBytes(StandardCharsets.UTF_8),
                    record.csrfTokenHash().getBytes(StandardCharsets.UTF_8)
            )) {
                return Optional.empty();
            }
        }

        String workspaceId = (requestedWorkspace != null && !requestedWorkspace.isBlank())
                ? requestedWorkspace.trim()
                : sessionRepository.findDefaultWorkspaceForUser(record.userId())
                .orElse(null);

        if (workspaceId == null) {
            return Optional.of(new SessionPrincipal(
                    "session",
                    record.userId(),
                    "user:" + record.userId(),
                    record.sessionId(),
                    null,
                    null,
                    record.bootstrapRestricted(),
                    record.expiresAt()
            ));
        }

        Optional<String> role = sessionRepository.findWorkspaceRole(record.userId(), workspaceId);
        if (role.isEmpty()) {
            return Optional.of(new SessionPrincipal(
                    "session",
                    record.userId(),
                    "user:" + record.userId(),
                    record.sessionId(),
                    null,
                    null,
                    record.bootstrapRestricted(),
                    record.expiresAt()
            ));
        }

        return Optional.of(new SessionPrincipal(
                "session",
                record.userId(),
                "user:" + record.userId(),
                record.sessionId(),
                workspaceId,
                role.get(),
                record.bootstrapRestricted(),
                record.expiresAt()
        ));
    }

    private String extractBearerToken(HttpServletRequest request) {
        String auth = request.getHeader(HttpHeaders.AUTHORIZATION);
        if (auth != null && auth.regionMatches(true, 0, "Bearer ", 0, 7)) {
            String token = auth.substring(7).trim();
            return token.isEmpty() ? null : token;
        }
        return null;
    }

    private String extractSessionCookie(HttpServletRequest request) {
        Cookie[] cookies = request.getCookies();
        if (cookies == null) {
            return null;
        }
        String cookieName = properties.auth().sessionCookieName();
        for (Cookie cookie : cookies) {
            if (cookieName.equals(cookie.getName())) {
                return cookie.getValue();
            }
        }
        return null;
    }

    private void writeError(HttpServletResponse response, int status, String code, String message) throws IOException {
        response.setStatus(status);
        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        response.setCharacterEncoding(StandardCharsets.UTF_8.name());
        objectMapper.writeValue(response.getWriter(), ApiEnvelope.error(code, message));
    }

    public static String sha256Hex(String value) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(md.digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }
}
