package com.artifex.domain.auth;

import com.artifex.auth.SessionPrincipal;
import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.context.WorkspaceContext;
import com.artifex.config.ArtifexProperties;
import jakarta.servlet.http.Cookie;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseCookie;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.time.Duration;
import java.time.Instant;
import java.util.Map;

@RestController
@RequestMapping("/api/v1/auth")
public class AuthController {

    private static final String CSRF_COOKIE_NAME = "artifex_csrf";

    private final AuthService authService;
    private final ArtifexProperties properties;

    public AuthController(AuthService authService, ArtifexProperties properties) {
        this.authService = authService;
        this.properties = properties;
    }

    public record LoginRequest(String email, String password) {}

    public record BootstrapCompleteRequest(
            String email,
            String password,
            String displayName,
            String organizationName,
            String workspaceName
    ) {}

    public record InvitationAcceptRequest(String token, String password, String displayName) {}

    public record InviteLinkPreviewRequest(String code) {}

    public record InviteLinkJoinRequest(String code, String email, String password, String displayName) {}

    @GetMapping("/methods")
    public ApiEnvelope<Map<String, Object>> listAuthMethods() {
        return ApiEnvelope.ok(Map.of("methods", authService.listAuthMethods()));
    }

    @PostMapping("/login")
    public ApiEnvelope<Map<String, Object>> login(
            @RequestBody LoginRequest request,
            HttpServletRequest httpRequest,
            HttpServletResponse httpResponse
    ) {
        AuthService.IssuedSession issued = authService.login(
                request == null ? null : request.email(),
                request == null ? null : request.password(),
                httpRequest.getRemoteAddr(),
                httpRequest.getHeader(HttpHeaders.USER_AGENT),
                httpRequest.getHeader("X-Request-ID")
        );
        attachSessionCookies(httpResponse, issued);
        return ApiEnvelope.ok(issued.toResponseData());
    }

    @PostMapping("/logout")
    public ResponseEntity<Void> logout(
            HttpServletRequest httpRequest,
            HttpServletResponse httpResponse
    ) {
        SessionPrincipal principal = WorkspaceContext.getPrincipal();
        String sessionId = principal == null ? null : principal.sessionId();
        String rawCookie = extractCookie(httpRequest, properties.auth().sessionCookieName());
        authService.logout(sessionId, rawCookie);
        clearSessionCookies(httpResponse);
        return ResponseEntity.noContent().build();
    }

    @GetMapping("/me")
    public ApiEnvelope<Map<String, Object>> getCurrentUser() {
        return ApiEnvelope.ok(authService.getCurrentUser());
    }

    @GetMapping("/me/avatar")
    public ResponseEntity<byte[]> getCurrentUserAvatar(
            @RequestHeader(name = HttpHeaders.IF_NONE_MATCH, required = false) String ifNoneMatch
    ) {
        AuthService.AvatarData avatar = authService.getCurrentUserAvatar();
        String etag = "\"" + avatar.checksumSha256() + "\"";
        HttpHeaders headers = new HttpHeaders();
        headers.setETag(etag);
        headers.setCacheControl(CacheControl.maxAge(Duration.ofDays(365)).cachePrivate().immutable());
        headers.set(HttpHeaders.CONTENT_DISPOSITION, "inline");
        headers.set("X-Content-Type-Options", "nosniff");
        if (etag.equals(ifNoneMatch)) {
            return ResponseEntity.status(HttpStatus.NOT_MODIFIED).headers(headers).build();
        }
        headers.setContentType(MediaType.parseMediaType(avatar.contentType()));
        return ResponseEntity.ok().headers(headers).body(avatar.content());
    }

    @PutMapping(value = "/me/avatar", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ApiEnvelope<Map<String, Object>> uploadCurrentUserAvatar(
            @RequestParam("file") MultipartFile file
    ) throws IOException {
        return ApiEnvelope.ok(authService.uploadCurrentUserAvatar(file.getBytes(), file.getContentType()));
    }

    @DeleteMapping("/me/avatar")
    public ResponseEntity<Void> deleteCurrentUserAvatar() {
        authService.deleteCurrentUserAvatar();
        return ResponseEntity.noContent().build();
    }

    @PostMapping("/bootstrap/complete")
    public ApiEnvelope<Map<String, Object>> completeBootstrap(
            @RequestBody BootstrapCompleteRequest request,
            HttpServletResponse httpResponse
    ) {
        AuthService.IssuedSession issued = authService.completeBootstrap(
                request.email(),
                request.password(),
                request.displayName(),
                request.organizationName(),
                request.workspaceName()
        );
        attachSessionCookies(httpResponse, issued);
        return ApiEnvelope.ok(issued.toResponseData());
    }

    @PostMapping("/invitations/accept")
    public ApiEnvelope<Map<String, Object>> acceptInvitation(
            @RequestBody InvitationAcceptRequest request,
            HttpServletRequest httpRequest,
            HttpServletResponse httpResponse
    ) {
        AuthService.IssuedSession issued = authService.acceptInvitation(
                request == null ? null : request.token(),
                request == null ? null : request.password(),
                request == null ? null : request.displayName(),
                httpRequest.getRemoteAddr()
        );
        attachSessionCookies(httpResponse, issued);
        return ApiEnvelope.ok(issued.toResponseData());
    }

    @PostMapping("/invite-links/preview")
    public ApiEnvelope<Map<String, Object>> previewInviteLink(
            @RequestBody InviteLinkPreviewRequest request
    ) {
        return ApiEnvelope.ok(authService.previewInviteLink(request == null ? null : request.code()));
    }

    @PostMapping("/invite-links/join")
    public ApiEnvelope<Map<String, Object>> joinViaInviteLink(
            @RequestBody InviteLinkJoinRequest request,
            HttpServletRequest httpRequest,
            HttpServletResponse httpResponse
    ) {
        AuthService.IssuedSession issued = authService.joinViaInviteLink(
                request == null ? null : request.code(),
                request == null ? null : request.email(),
                request == null ? null : request.password(),
                request == null ? null : request.displayName(),
                httpRequest.getRemoteAddr()
        );
        attachSessionCookies(httpResponse, issued);
        return ApiEnvelope.ok(issued.toResponseData());
    }

    private void attachSessionCookies(HttpServletResponse response, AuthService.IssuedSession issued) {
        boolean secure = "true".equalsIgnoreCase(System.getenv("ARTIFEX_AUTH_COOKIE_SECURE"));
        long maxAge = Math.max(60L, Duration.between(Instant.now(), issued.expiresAt()).getSeconds());
        ResponseCookie sessionCookie = ResponseCookie.from(properties.auth().sessionCookieName(), issued.sessionToken())
                .httpOnly(true)
                .secure(secure)
                .sameSite("Lax")
                .path("/api/v1")
                .maxAge(maxAge)
                .build();
        ResponseCookie csrfCookie = ResponseCookie.from(CSRF_COOKIE_NAME, issued.csrfToken())
                .httpOnly(false)
                .secure(secure)
                .sameSite("Lax")
                .path("/")
                .maxAge(maxAge)
                .build();
        response.addHeader(HttpHeaders.SET_COOKIE, sessionCookie.toString());
        response.addHeader(HttpHeaders.SET_COOKIE, csrfCookie.toString());
    }

    private void clearSessionCookies(HttpServletResponse response) {
        boolean secure = "true".equalsIgnoreCase(System.getenv("ARTIFEX_AUTH_COOKIE_SECURE"));
        response.addHeader(HttpHeaders.SET_COOKIE, ResponseCookie.from(properties.auth().sessionCookieName(), "")
                .httpOnly(true).secure(secure).sameSite("Lax").path("/api/v1").maxAge(0).build().toString());
        response.addHeader(HttpHeaders.SET_COOKIE, ResponseCookie.from(CSRF_COOKIE_NAME, "")
                .httpOnly(false).secure(secure).sameSite("Lax").path("/").maxAge(0).build().toString());
    }

    private static String extractCookie(HttpServletRequest request, String name) {
        Cookie[] cookies = request.getCookies();
        if (cookies == null) return null;
        for (Cookie c : cookies) {
            if (name.equals(c.getName())) return c.getValue();
        }
        return null;
    }
}
