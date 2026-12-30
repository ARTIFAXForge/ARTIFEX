package com.artifex.domain.workspaces;

import com.artifex.common.api.ApiEnvelope;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/v1")
public class WorkspaceController {

    private final WorkspaceService workspaceService;

    public WorkspaceController(WorkspaceService workspaceService) {
        this.workspaceService = workspaceService;
    }

    public record CreateOrganizationRequest(String name, String defaultWorkspaceName) {}
    public record UpdateOrganizationRequest(String name) {}
    public record CreateWorkspaceRequest(String name, String slug) {}
    public record TransferWorkspaceRequest(String targetUserId) {}
    public record ChangeMemberRoleRequest(String role) {}
    public record InviteMemberRequest(String email, String role) {}
    public record BatchInviteRequest(List<Map<String, String>> invitations) {}
    public record CreateInviteLinkRequest(String label, String role, Integer maxUses, Integer expiresInHours) {}
    public record CreateApiKeyRequest(String name, String role, Integer expiresInDays) {}

    // Organizations

    @GetMapping("/organizations")
    public ApiEnvelope<Map<String, Object>> listOrganizations() {
        return ApiEnvelope.ok(Map.of("items", workspaceService.listOrganizations()));
    }

    @PostMapping("/organizations")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createOrganization(
            @RequestBody CreateOrganizationRequest request,
            @RequestHeader(name = "Idempotency-Key", required = false) String idempotencyKey,
            HttpServletRequest httpRequest
    ) {
        Map<String, Object> created = workspaceService.createOrganization(
                request == null ? null : request.name(),
                request == null ? null : request.defaultWorkspaceName(),
                idempotencyKey,
                httpRequest.getHeader("X-Request-ID")
        );
        return ResponseEntity.status(HttpStatus.CREATED).body(ApiEnvelope.ok(created));
    }

    @GetMapping("/organizations/{organizationId}")
    public ApiEnvelope<Map<String, Object>> getOrganization(@PathVariable String organizationId) {
        return ApiEnvelope.ok(workspaceService.getOrganization(organizationId));
    }

    @PatchMapping("/organizations/{organizationId}")
    public ApiEnvelope<Map<String, Object>> updateOrganization(
            @PathVariable String organizationId,
            @RequestBody UpdateOrganizationRequest request,
            HttpServletRequest httpRequest
    ) {
        return ApiEnvelope.ok(workspaceService.updateOrganization(
                organizationId,
                request == null ? null : request.name(),
                httpRequest.getHeader("X-Request-ID")
        ));
    }

    @DeleteMapping("/organizations/{organizationId}")
    public ResponseEntity<Void> deleteOrganization(
            @PathVariable String organizationId,
            HttpServletRequest httpRequest
    ) {
        workspaceService.deleteOrganization(organizationId, httpRequest.getHeader("X-Request-ID"));
        return ResponseEntity.noContent().build();
    }

    @GetMapping("/organizations/{organizationId}/workspaces")
    public ApiEnvelope<Map<String, Object>> listOrganizationWorkspaces(@PathVariable String organizationId) {
        return ApiEnvelope.ok(Map.of("items", workspaceService.listOrganizationWorkspaces(organizationId)));
    }

    @PostMapping("/organizations/{organizationId}/workspaces")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createWorkspace(
            @PathVariable String organizationId,
            @RequestBody CreateWorkspaceRequest request
    ) {
        Map<String, Object> created = workspaceService.createWorkspace(
                organizationId,
                request == null ? null : request.name(),
                request == null ? null : request.slug()
        );
        return ResponseEntity.status(HttpStatus.CREATED).body(ApiEnvelope.ok(created));
    }

    // Workspaces

    @GetMapping("/workspaces/{workspaceId}")
    public ApiEnvelope<Map<String, Object>> getWorkspace(@PathVariable String workspaceId) {
        return ApiEnvelope.ok(workspaceService.getWorkspace(workspaceId));
    }

    @PatchMapping("/workspaces/{workspaceId}")
    public ApiEnvelope<Map<String, Object>> updateWorkspace(
            @PathVariable String workspaceId,
            @RequestBody Map<String, Object> body
    ) {
        return ApiEnvelope.ok(workspaceService.updateWorkspace(workspaceId, body));
    }

    @DeleteMapping("/workspaces/{workspaceId}")
    public ResponseEntity<Void> deleteWorkspace(@PathVariable String workspaceId) {
        workspaceService.deleteWorkspace(workspaceId);
        return ResponseEntity.noContent().build();
    }

    @PostMapping("/workspaces/{workspaceId}/transfer")
    public ApiEnvelope<Map<String, Object>> transferWorkspace(
            @PathVariable String workspaceId,
            @RequestBody TransferWorkspaceRequest request
    ) {
        return ApiEnvelope.ok(workspaceService.transferWorkspace(
                workspaceId,
                request == null ? null : request.targetUserId()
        ));
    }

    // Members

    @GetMapping("/workspaces/{workspaceId}/members")
    public ApiEnvelope<Map<String, Object>> listMembers(@PathVariable String workspaceId) {
        return ApiEnvelope.ok(Map.of("items", workspaceService.listMembers(workspaceId)));
    }

    @PatchMapping("/workspaces/{workspaceId}/members/{userId}")
    public ApiEnvelope<Map<String, Object>> changeMemberRole(
            @PathVariable String workspaceId,
            @PathVariable String userId,
            @RequestBody ChangeMemberRoleRequest request
    ) {
        return ApiEnvelope.ok(workspaceService.changeMemberRole(
                workspaceId,
                userId,
                request == null ? null : request.role()
        ));
    }

    @DeleteMapping("/workspaces/{workspaceId}/members/{userId}")
    public ResponseEntity<Void> removeMember(
            @PathVariable String workspaceId,
            @PathVariable String userId
    ) {
        workspaceService.removeMember(workspaceId, userId);
        return ResponseEntity.noContent().build();
    }

    // Invitations

    @PostMapping("/workspaces/{workspaceId}/invitations")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> inviteMember(
            @PathVariable String workspaceId,
            @RequestBody InviteMemberRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED).body(ApiEnvelope.ok(
                workspaceService.inviteMember(
                        workspaceId,
                        request == null ? null : request.email(),
                        request == null ? null : request.role()
                )
        ));
    }

    @PostMapping("/workspaces/{workspaceId}/invitations/batch")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> inviteMembersBatch(
            @PathVariable String workspaceId,
            @RequestBody BatchInviteRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED).body(ApiEnvelope.ok(
                workspaceService.inviteMembersBatch(
                        workspaceId,
                        request == null ? List.of() : request.invitations()
                )
        ));
    }

    @GetMapping("/workspaces/{workspaceId}/invitations")
    public ApiEnvelope<Map<String, Object>> listInvitations(@PathVariable String workspaceId) {
        return ApiEnvelope.ok(Map.of("items", workspaceService.listInvitations(workspaceId)));
    }

    @PostMapping("/workspaces/{workspaceId}/invitations/{invitationId}/resend")
    public ApiEnvelope<Map<String, Object>> resendInvitation(
            @PathVariable String workspaceId,
            @PathVariable String invitationId
    ) {
        return ApiEnvelope.ok(workspaceService.resendInvitation(workspaceId, invitationId));
    }

    @DeleteMapping("/workspaces/{workspaceId}/invitations/{invitationId}")
    public ResponseEntity<Void> revokeInvitation(
            @PathVariable String workspaceId,
            @PathVariable String invitationId
    ) {
        workspaceService.revokeInvitation(workspaceId, invitationId);
        return ResponseEntity.noContent().build();
    }

    // Invite Links

    @PostMapping("/workspaces/{workspaceId}/invite-links")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createInviteLink(
            @PathVariable String workspaceId,
            @RequestBody CreateInviteLinkRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED).body(ApiEnvelope.ok(
                workspaceService.createInviteLink(
                        workspaceId,
                        request == null ? null : request.label(),
                        request == null ? null : request.role(),
                        request == null ? null : request.maxUses(),
                        request == null ? null : request.expiresInHours()
                )
        ));
    }

    @GetMapping("/workspaces/{workspaceId}/invite-links")
    public ApiEnvelope<Map<String, Object>> listInviteLinks(@PathVariable String workspaceId) {
        return ApiEnvelope.ok(Map.of("items", workspaceService.listInviteLinks(workspaceId)));
    }

    @PostMapping("/workspaces/{workspaceId}/invite-links/{inviteLinkId}/rotate")
    public ApiEnvelope<Map<String, Object>> rotateInviteLink(
            @PathVariable String workspaceId,
            @PathVariable String inviteLinkId
    ) {
        return ApiEnvelope.ok(workspaceService.rotateInviteLink(workspaceId, inviteLinkId));
    }

    @DeleteMapping("/workspaces/{workspaceId}/invite-links/{inviteLinkId}")
    public ResponseEntity<Void> revokeInviteLink(
            @PathVariable String workspaceId,
            @PathVariable String inviteLinkId
    ) {
        workspaceService.revokeInviteLink(workspaceId, inviteLinkId);
        return ResponseEntity.noContent().build();
    }

    // API Keys

    @PostMapping("/workspaces/{workspaceId}/api-keys")
    public ResponseEntity<ApiEnvelope<Map<String, Object>>> createApiKey(
            @PathVariable String workspaceId,
            @RequestBody CreateApiKeyRequest request
    ) {
        return ResponseEntity.status(HttpStatus.CREATED).body(ApiEnvelope.ok(
                workspaceService.createApiKey(
                        workspaceId,
                        request == null ? null : request.name(),
                        request == null ? null : request.role(),
                        request == null ? null : request.expiresInDays()
                )
        ));
    }

    @GetMapping("/workspaces/{workspaceId}/api-keys")
    public ApiEnvelope<Map<String, Object>> listApiKeys(@PathVariable String workspaceId) {
        return ApiEnvelope.ok(Map.of("items", workspaceService.listApiKeys(workspaceId)));
    }

    @DeleteMapping("/workspaces/{workspaceId}/api-keys/{apiKeyId}")
    public ResponseEntity<Void> revokeApiKey(
            @PathVariable String workspaceId,
            @PathVariable String apiKeyId
    ) {
        workspaceService.revokeApiKey(workspaceId, apiKeyId);
        return ResponseEntity.noContent().build();
    }
}
