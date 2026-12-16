package com.artifex.common.api;

import com.fasterxml.jackson.annotation.JsonInclude;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/**
 * Shared ARTIFEX API response envelope matching backend/src/artifex/api/responses.py
 * and contracts/api/openapi.yaml.
 */
public record ApiEnvelope<T>(
        boolean success,
        T data,
        ApiError error,
        ApiMeta meta
) {

    public static <T> ApiEnvelope<T> ok(T data) {
        return new ApiEnvelope<>(true, data, null, ApiMeta.now());
    }

    public static <T> ApiEnvelope<T> error(String code, String message) {
        return new ApiEnvelope<>(false, null, new ApiError(code, message, null), ApiMeta.now());
    }

    public static <T> ApiEnvelope<T> error(String code, String message, List<Map<String, Object>> details) {
        return new ApiEnvelope<>(false, null, new ApiError(code, message, details), ApiMeta.now());
    }

    public record ApiError(
            String code,
            String message,
            @JsonInclude(JsonInclude.Include.NON_NULL)
            List<Map<String, Object>> details
    ) {}

    public record ApiMeta(
            String requestId,
            Instant timestamp
    ) {
        public static ApiMeta now() {
            String reqId = RequestIdFilter.currentRequestId();
            if (reqId == null || reqId.isBlank()) {
                reqId = "req_" + UUID.randomUUID().toString().replace("-", "");
            }
            return new ApiMeta(reqId, Instant.now());
        }
    }
}
