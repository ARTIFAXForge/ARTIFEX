package com.artifex.domain.matching;

import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.retry.Retry;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import java.util.Map;
import java.util.Optional;
import java.util.function.Supplier;

/**
 * Virtual-thread-friendly RestClient calling internal backend-python AI matching
 * with Resilience4j CircuitBreaker and Retry protection.
 */
@Component
public class PythonMatchingClient {

    private static final Logger log = LoggerFactory.getLogger(PythonMatchingClient.class);

    private final RestClient restClient;
    private final CircuitBreaker circuitBreaker;
    private final Retry retry;

    public PythonMatchingClient(
            RestClient pythonBackendRestClient,
            CircuitBreaker pythonWorkerCircuitBreaker,
            Retry pythonWorkerRetry
    ) {
        this.restClient = pythonBackendRestClient;
        this.circuitBreaker = pythonWorkerCircuitBreaker;
        this.retry = pythonWorkerRetry;
    }

    public Optional<Map<String, Object>> delegateMatchToPython(
            String workspaceId,
            Map<String, Object> requestPayload
    ) {
        Supplier<Map<String, Object>> call = () -> restClient.post()
                .uri("/api/v1/matches")
                .header("X-Workspace-ID", workspaceId)
                .contentType(MediaType.APPLICATION_JSON)
                .body(requestPayload)
                .retrieve()
                .body(new ParameterizedTypeReference<>() {});

        Supplier<Map<String, Object>> decorated = CircuitBreaker.decorateSupplier(
                circuitBreaker,
                Retry.decorateSupplier(retry, call)
        );
        try {
            Map<String, Object> envelope = decorated.get();
            if (envelope != null && Boolean.TRUE.equals(envelope.get("success"))
                    && envelope.get("data") instanceof Map<?, ?> data) {
                @SuppressWarnings("unchecked")
                Map<String, Object> typed = (Map<String, Object>) data;
                return Optional.of(typed);
            }
            return Optional.empty();
        } catch (Exception ex) {
            log.warn("Python AI matching worker unavailable (cb={}): {}", circuitBreaker.getState(), ex.getMessage());
            return Optional.empty();
        }
    }

    public String circuitBreakerState() {
        return circuitBreaker.getState().name();
    }
}
