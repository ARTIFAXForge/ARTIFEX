package com.artifex.common.client;

import com.artifex.common.api.ApiException;
import com.artifex.common.context.WorkspaceContext;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientResponseException;

import java.util.List;
import java.util.function.Supplier;

/**
 * Virtual-thread-friendly proxy client for forwarding specialized AI/filesystem-backed
 * control-plane endpoints to internal backend-python while preserving auth, tenant,
 * CSRF, idempotency, and response status codes.
 */
@Component
public class PythonBackendProxyClient {

    private static final Logger log = LoggerFactory.getLogger(PythonBackendProxyClient.class);
    private static final List<String> FORWARDED_HEADERS = List.of(
            HttpHeaders.COOKIE,
            "X-CSRF-Token",
            "Idempotency-Key",
            "X-Request-ID"
    );

    private final RestClient restClient;
    private final CircuitBreaker circuitBreaker;

    public PythonBackendProxyClient(
            RestClient pythonBackendRestClient,
            CircuitBreaker pythonWorkerCircuitBreaker
    ) {
        this.restClient = pythonBackendRestClient;
        this.circuitBreaker = pythonWorkerCircuitBreaker;
    }

    public ResponseEntity<String> forwardGet(String pathAndQuery, HttpServletRequest incoming) {
        return forward(HttpMethod.GET, pathAndQuery, null, incoming);
    }

    public ResponseEntity<String> forwardPost(String pathAndQuery, Object body, HttpServletRequest incoming) {
        return forward(HttpMethod.POST, pathAndQuery, body, incoming);
    }

    public ResponseEntity<String> forwardPatch(String pathAndQuery, Object body, HttpServletRequest incoming) {
        return forward(HttpMethod.PATCH, pathAndQuery, body, incoming);
    }

    private ResponseEntity<String> forward(
            HttpMethod method,
            String pathAndQuery,
            Object body,
            HttpServletRequest incoming
    ) {
        String workspaceId = WorkspaceContext.requireWorkspaceId();
        Supplier<ResponseEntity<String>> call = () -> {
            RestClient.RequestBodySpec spec = restClient.method(method)
                    .uri(pathAndQuery)
                    .header("X-Workspace-ID", workspaceId);
            if (incoming != null) {
                for (String headerName : FORWARDED_HEADERS) {
                    String value = incoming.getHeader(headerName);
                    if (value != null && !value.isBlank()) {
                        spec = spec.header(headerName, value);
                    }
                }
            }
            if (body != null) {
                spec = spec.contentType(MediaType.APPLICATION_JSON).body(body);
            }
            try {
                ResponseEntity<String> upstream = spec.retrieve().toEntity(String.class);
                return ResponseEntity.status(upstream.getStatusCode())
                        .contentType(MediaType.APPLICATION_JSON)
                        .body(upstream.getBody());
            } catch (RestClientResponseException ex) {
                // Preserve 4xx/5xx business envelopes returned by Python verbatim.
                return ResponseEntity.status(ex.getStatusCode())
                        .contentType(MediaType.APPLICATION_JSON)
                        .body(ex.getResponseBodyAsString());
            }
        };

        try {
            return CircuitBreaker.decorateSupplier(circuitBreaker, call).get();
        } catch (Exception ex) {
            log.warn("Python backend proxy failed for {} {}: {}", method, pathAndQuery, ex.getMessage());
            throw new ApiException(
                    HttpStatus.SERVICE_UNAVAILABLE,
                    "PYTHON_BACKEND_UNAVAILABLE",
                    "上游 Python AI 服务暂不可用"
            );
        }
    }
}
