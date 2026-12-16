package com.artifex.common.api;

import org.springframework.http.HttpStatus;

import java.util.List;
import java.util.Map;

public class ApiException extends RuntimeException {

    private final HttpStatus status;
    private final String code;
    private final List<Map<String, Object>> details;
    private final Map<String, String> headers;

    public ApiException(HttpStatus status, String code, String message) {
        this(status, code, message, null, Map.of());
    }

    public ApiException(
            HttpStatus status,
            String code,
            String message,
            List<Map<String, Object>> details,
            Map<String, String> headers
    ) {
        super(message);
        this.status = status;
        this.code = code;
        this.details = details;
        this.headers = headers == null ? Map.of() : headers;
    }

    public HttpStatus getStatus() {
        return status;
    }

    public String getCode() {
        return code;
    }

    public List<Map<String, Object>> getDetails() {
        return details;
    }

    public Map<String, String> getHeaders() {
        return headers;
    }
}
