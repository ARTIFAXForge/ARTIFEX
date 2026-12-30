package com.artifex.domain.auth;

import com.artifex.auth.SessionPrincipal;
import com.artifex.common.api.ApiEnvelope;
import com.artifex.common.client.PythonBackendProxyClient;
import com.artifex.common.context.WorkspaceContext;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseCookie;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.time.Duration;
import java.time.Instant;
import java.util.Map;

@RestController
@RequestMapping("/api/v1")
public class SsoController {

    private final SsoService ssoService;
    private final PythonBackendProxyClient pythonProxyClient;

    public SsoController(SsoService ssoService, PythonBackendProxyClient pythonProxyClient) {
        this.ssoService = ssoService;
        this.pythonProxyClient = pythonProxyClient;
    }

    @GetMapping("/auth/sso/{provider}/authorize")
    public ApiEnvelope<Map<String, Object>> authorizeLogin(
            @PathVariable String provider,
            HttpServletResponse response
    ) {
        SsoService.SsoAuthorizationResult res = ssoService.startAuthorization(provider, "login", null);
        setStateCookie(response, res);
        return ApiEnvelope.ok(Map.of(
                "provider", res.provider(),
                "operation", res.operation(),
                "authorization_url", res.authorizationUrl(),
                "expires_at", res.expiresAt()
        ));
    }

    @GetMapping("/auth/sso/{provider}/callback")
    public ResponseEntity<String> completeCallback(
            @PathVariable String provider,
            HttpServletRequest request
    ) {
        ssoService.parseProvider(provider);
        String query = request.getQueryString();
        String uri = "/api/v1/auth/sso/" + provider + "/callback" + (query != null ? "?" + query : "");
        return pythonProxyClient.forwardGet(uri, request);
    }

    @PostMapping("/users/me/sso-identities/{provider}/authorize")
    public ApiEnvelope<Map<String, Object>> authorizeBinding(
            @PathVariable String provider,
            HttpServletResponse response
    ) {
        SessionPrincipal principal = WorkspaceContext.getPrincipal();
        String userId = principal == null ? null : principal.userId();
        SsoService.SsoAuthorizationResult res = ssoService.startAuthorization(provider, "bind", userId);
        setStateCookie(response, res);
        return ApiEnvelope.ok(Map.of(
                "provider", res.provider(),
                "operation", res.operation(),
                "authorization_url", res.authorizationUrl(),
                "expires_at", res.expiresAt()
        ));
    }

    @GetMapping("/users/me/sso-identities")
    public ApiEnvelope<Map<String, Object>> listMyIdentities() {
        return ApiEnvelope.ok(Map.of("identities", ssoService.listMyIdentities()));
    }

    @DeleteMapping("/users/me/sso-identities/{provider}")
    public ApiEnvelope<Map<String, Object>> unbindMyIdentity(@PathVariable String provider) {
        return ApiEnvelope.ok(ssoService.unbindMyIdentity(provider));
    }

    private static void setStateCookie(HttpServletResponse response, SsoService.SsoAuthorizationResult res) {
        boolean secure = "true".equalsIgnoreCase(System.getenv("ARTIFEX_AUTH_COOKIE_SECURE"));
        long maxAge = Math.max(60L, Duration.between(Instant.now(), res.expiresAt()).getSeconds());
        ResponseCookie cookie = ResponseCookie.from("artifex_sso_" + res.provider() + "_state", res.browserState())
                .httpOnly(true)
                .secure(secure)
                .sameSite("Lax")
                .path("/api/v1/auth/sso/" + res.provider() + "/callback")
                .maxAge(maxAge)
                .build();
        response.addHeader(HttpHeaders.SET_COOKIE, cookie.toString());
    }
}
