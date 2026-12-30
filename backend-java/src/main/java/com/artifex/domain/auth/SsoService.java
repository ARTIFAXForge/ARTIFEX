package com.artifex.domain.auth;

import com.artifex.auth.Argon2idPasswordHasher;
import com.artifex.auth.SessionAuthFilter;
import com.artifex.auth.SessionPrincipal;
import com.artifex.common.api.ApiException;
import com.artifex.common.context.WorkspaceContext;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.sql.Timestamp;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

@Service
public class SsoService {

    private static final List<ProviderSpec> PROVIDERS = List.of(
            new ProviderSpec("feishu", "飞书登录", "https://accounts.feishu.cn/open-apis/authen/v1/authorize"),
            new ProviderSpec("dingtalk", "钉钉登录", "https://login.dingtalk.com/oauth2/auth"),
            new ProviderSpec("wechat", "微信登录", "https://open.weixin.qq.com/connect/qrconnect")
    );

    private record ProviderSpec(String id, String displayName, String authorizeBaseUrl) {}

    public record SsoAuthorizationResult(
            String provider,
            String operation,
            String authorizationUrl,
            String browserState,
            Instant expiresAt
    ) {}

    private final JdbcTemplate jdbcTemplate;
    private final AuthService authService;
    private final Argon2idPasswordHasher hasher;

    public SsoService(JdbcTemplate jdbcTemplate, AuthService authService, Argon2idPasswordHasher hasher) {
        this.jdbcTemplate = jdbcTemplate;
        this.authService = authService;
        this.hasher = hasher;
    }

    public String parseProvider(String raw) {
        String normalized = raw == null ? "" : raw.trim().toLowerCase(Locale.ROOT);
        for (ProviderSpec spec : PROVIDERS) {
            if (spec.id().equals(normalized)) {
                return normalized;
            }
        }
        throw new ApiException(HttpStatus.BAD_REQUEST, "UNSUPPORTED_SSO_PROVIDER", "不支持的 SSO 提供方: " + raw);
    }

    @Transactional
    public SsoAuthorizationResult startAuthorization(String rawProvider, String operation, String userId) {
        String provider = parseProvider(rawProvider);
        if (!authService.isMethodEnabled(provider)) {
            throw new ApiException(HttpStatus.FORBIDDEN, "AUTH_METHOD_DISABLED", "登录方式 " + provider + " 当前未启用");
        }
        ProviderSpec spec = PROVIDERS.stream().filter(p -> p.id().equals(provider)).findFirst().orElseThrow();
        String clientId = envFor(provider, "CLIENT_ID", "APP_ID");
        String redirectUri = envFor(provider, "REDIRECT_URI", "CALLBACK_URL");
        if (clientId == null || redirectUri == null) {
            throw new ApiException(HttpStatus.BAD_REQUEST, "SSO_PROVIDER_MISCONFIGURED", "SSO 提供方未完成服务端配置: " + provider);
        }

        String rawState = hasher.newSecret(24);
        String stateHash = SessionAuthFilter.sha256Hex(rawState);
        String stateId = hasher.newIdentifier("ssost");
        Instant expiresAt = Instant.now().plus(Duration.ofMinutes(10));

        jdbcTemplate.update(
                """
                INSERT INTO sso_oauth_states (
                    state_id, state_hash, provider, operation, user_id,
                    redirect_target, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, NOW(), ?)
                """,
                stateId,
                stateHash,
                provider,
                operation,
                userId,
                System.getenv("ARTIFEX_SSO_SUCCESS_REDIRECT_URI"),
                Timestamp.from(expiresAt)
        );

        String url = spec.authorizeBaseUrl()
                + "?client_id=" + enc(clientId)
                + "&redirect_uri=" + enc(redirectUri)
                + "&response_type=code"
                + "&state=" + enc(rawState);

        return new SsoAuthorizationResult(provider, operation, url, rawState, expiresAt);
    }

    public List<Map<String, Object>> listMyIdentities() {
        String userId = requireUserId();
        List<Map<String, Object>> boundRows = jdbcTemplate.queryForList(
                """
                SELECT provider, display_name, created_at
                FROM auth_identities
                WHERE user_id = ? AND provider <> 'local'
                """,
                userId
        );
        Map<String, Map<String, Object>> boundByProvider = new LinkedHashMap<>();
        for (Map<String, Object> r : boundRows) {
            boundByProvider.put(String.valueOf(r.get("provider")), r);
        }

        List<Map<String, Object>> out = new ArrayList<>();
        for (ProviderSpec spec : PROVIDERS) {
            Map<String, Object> bound = boundByProvider.get(spec.id());
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("provider", spec.id());
            item.put("display_name", spec.displayName());
            item.put("enabled", authService.isMethodEnabled(spec.id()));
            item.put("bound", bound != null);
            if (bound != null) {
                Map<String, Object> ident = new LinkedHashMap<>();
                ident.put("display_name", maskName(bound.get("display_name")));
                ident.put("bound_at", bound.get("created_at"));
                item.put("identity", ident);
            } else {
                item.put("identity", null);
            }
            out.add(item);
        }
        return out;
    }

    @Transactional
    public Map<String, Object> unbindMyIdentity(String rawProvider) {
        String provider = parseProvider(rawProvider);
        String userId = requireUserId();

        List<Map<String, Object>> allIdentities = jdbcTemplate.queryForList(
                "SELECT identity_id, provider FROM auth_identities WHERE user_id = ?",
                userId
        );
        Map<String, Object> target = allIdentities.stream()
                .filter(r -> provider.equals(r.get("provider")))
                .findFirst()
                .orElse(null);
        if (target == null) {
            return Map.of("provider", provider, "removed", false);
        }
        if (allIdentities.size() <= 1) {
            throw new ApiException(
                    HttpStatus.CONFLICT,
                    "CANNOT_REMOVE_LAST_LOGIN_METHOD",
                    "不能解绑最后一种可用登录方式"
            );
        }
        jdbcTemplate.update(
                "DELETE FROM auth_identities WHERE identity_id = ? AND user_id = ?",
                target.get("identity_id"),
                userId
        );
        return Map.of("provider", provider, "removed", true);
    }

    private String requireUserId() {
        SessionPrincipal principal = WorkspaceContext.getPrincipal();
        if (principal == null || principal.userId() == null || "development".equals(principal.authKind())) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "UNAUTHORIZED", "需要登录会话");
        }
        return principal.userId();
    }

    private static String envFor(String provider, String primarySuffix, String altSuffix) {
        String prefix = "ARTIFEX_SSO_" + provider.toUpperCase(Locale.ROOT) + "_";
        String val = System.getenv(prefix + primarySuffix);
        if (val == null || val.isBlank()) {
            val = System.getenv(prefix + altSuffix);
        }
        return (val == null || val.isBlank()) ? null : val.trim();
    }

    private static String maskName(Object raw) {
        if (raw == null) return null;
        String s = String.valueOf(raw).trim();
        if (s.length() <= 2) return s;
        return s.charAt(0) + "***" + s.charAt(s.length() - 1);
    }

    private static String enc(String val) {
        return URLEncoder.encode(val, StandardCharsets.UTF_8);
    }
}
