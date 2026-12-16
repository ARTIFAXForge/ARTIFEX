package com.artifex.auth;

import java.time.Instant;

public record SessionPrincipal(
        String authKind,
        String userId,
        String actorId,
        String sessionId,
        String workspaceId,
        String role,
        boolean bootstrapRestricted,
        Instant expiresAt
) {}
