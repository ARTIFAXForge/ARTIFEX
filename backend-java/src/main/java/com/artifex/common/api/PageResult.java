package com.artifex.common.api;

import java.util.List;

public record PageResult<T>(
        List<T> items,
        int page,
        int pageSize,
        long total,
        boolean hasNext
) {
    public static <T> PageResult<T> of(List<T> items, int page, int pageSize, long total) {
        boolean hasNext = ((long) page * pageSize) < total;
        return new PageResult<>(items, page, pageSize, total, hasNext);
    }
}
