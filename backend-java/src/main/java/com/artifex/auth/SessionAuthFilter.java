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
 * Lightweight session authentication filter compatible with ARTIFEX Python auth_sessions,
 * X-Workspace-ID header, short-TTL Redis session caching, and ARTIFEX_AUTH_MODE=dev_auto_login.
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
                || path.equals("/api/v1/health/java");
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain
    ) throws ServletException, IOException {
        try {
            String rawCookie = extractSessionCookie(request);
            String requestedWorkspace = request.getHeader("X-Workspace-ID");

            if (rawCookie != null && !rawCookie.isBlank()) {
                Optional<SessionPrincipal> principal = authenticateSessionCookie(
                        request, rawCookie, requestedWorkspace
                );
                if (principal.isEmpty()) {
                    writeError(response, HttpServletResponse.SC_UNAUTHORIZED, "UNAUTHORIZED", "登录会话无效或已过期");
                    return;
                }
                SessionPrincipal resolved = principal.get();
                if (resolved.workspaceId() == null || resolved.workspaceId().isBlank()) {
                    writeError(response, HttpServletResponse.SC_FORBIDDEN, "WORKSPACE_FORBIDDEN", "当前账号无权访问指定 Workspace");
                    return;
                }
                WorkspaceContext.setPrincipal(resolved);
                WorkspaceContext.setWorkspaceId(resolved.workspaceId());
                filterChain.doFilter(request, response);
                return;
            }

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
                .orElse(properties.auth().devWorkspaceId());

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
