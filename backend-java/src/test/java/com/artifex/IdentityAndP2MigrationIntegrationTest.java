package com.artifex;

import com.artifex.auth.Argon2idPasswordHasher;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * End-to-end integration tests against real MySQL 8.4 for:
 * - Argon2id PHC hashing & Auth login/me/logout/invitations/invite-links/SSO identities
 * - Organizations, Workspaces, Members, Invitations, Invite Links, and Workspace API Keys (Bearer auth)
 * - P2 Resumes control plane (list/get/progress/versions/retry/cancel/ignore/manual-entry/archive/delete->resume_file_deletions)
 * - P2 Resume Workbench & Resume Skills
 * - P2 Extraction Runs, Job Extraction Revisions (If-Match + Idempotency-Key + quality_status='pending' + restore)
 * - P2 Ecosystem Trends (latest + evidence)
 */
@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "artifex.redis.enabled=false",
                "artifex.kafka.enabled=false",
                "artifex.cdc.target-database=artifex",
                "artifex.neo4j.enabled=false"
        }
)
class IdentityAndP2MigrationIntegrationTest {

    @Autowired
    private TestRestTemplate restTemplate;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Autowired
    private Argon2idPasswordHasher passwordHasher;

    @Test
    void argon2idLoginSessionCookiesInvitationsApiKeysAndOrganizationsEndToEnd() {
        String tag = UUID.randomUUID().toString().substring(0, 8);
        String ownerUserId = "usr_it_" + tag;
        String ownerEmail = "owner_" + tag + "@example.com";
        String ownerPass = "ArtifexSecurePass2026!";
        String memberEmail = "member_" + tag + "@example.com";
        String joinerEmail = "joiner_" + tag + "@example.com";
        String orgId = null;
        String wsId = null;
        String memberUserId = null;
        String joinerUserId = null;

        try {
            // 1. Verify PHC Argon2id format and verification
            String phc = passwordHasher.hash(ownerPass);
            assertThat(phc).startsWith("$argon2id$v=19$m=19456,t=2,p=1$");
            assertThat(passwordHasher.verify(ownerPass, phc)).isTrue();
            assertThat(passwordHasher.verify("WrongPassword12345!", phc)).isFalse();

            // Seed local owner user
            String identId = "ident_it_" + tag;
            jdbcTemplate.update(
                    "INSERT INTO users (user_id, email, email_normalized, display_name, status, created_via, created_at, updated_at) VALUES (?, ?, ?, 'IT Owner', 'active', 'local', NOW(), NOW())",
                    ownerUserId, ownerEmail, ownerEmail
            );
            jdbcTemplate.update(
                    "INSERT INTO auth_identities (identity_id, user_id, provider, subject, email_at_link, email_verified, display_name, created_at, updated_at) VALUES (?, ?, 'local', ?, ?, 1, 'IT Owner', NOW(), NOW())",
                    identId, ownerUserId, ownerEmail, ownerEmail
            );
            jdbcTemplate.update(
                    "INSERT INTO local_password_credentials (identity_id, password_hash, bootstrap, password_changed_at) VALUES (?, ?, 0, NOW())",
                    identId, phc
            );

            // 2. Auth methods & login
            ResponseEntity<Map<String, Object>> methods = exchange("/api/v1/auth/methods", HttpMethod.GET, new HttpHeaders(), null);
            assertThat(methods.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat((List<?>) dataMap(methods).get("methods")).isNotEmpty();

            ResponseEntity<Map<String, Object>> loginResp = exchange(
                    "/api/v1/auth/login",
                    HttpMethod.POST,
                    jsonHeaders(),
                    Map.of("email", ownerEmail, "password", ownerPass)
            );
            assertThat(loginResp.getStatusCode()).isEqualTo(HttpStatus.OK);
            String csrfToken = (String) dataMap(loginResp).get("csrf_token");
            String sessionCookie = extractCookieValue(loginResp.getHeaders().get(HttpHeaders.SET_COOKIE), "artifex_session");
            assertThat(csrfToken).isNotBlank();
            assertThat(sessionCookie).isNotBlank();

            HttpHeaders sessionHeaders = sessionHeaders(sessionCookie, csrfToken, null);

            // 3. /auth/me & /users/me/sso-identities
            ResponseEntity<Map<String, Object>> me = exchange("/api/v1/auth/me", HttpMethod.GET, sessionHeaders, null);
            assertThat(me.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(me).get("user_id")).isEqualTo(ownerUserId);

            ResponseEntity<Map<String, Object>> ssoIdents = exchange("/api/v1/users/me/sso-identities", HttpMethod.GET, sessionHeaders, null);
            assertThat(ssoIdents.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat((List<?>) dataMap(ssoIdents).get("identities")).hasSize(3);

            // 4. Create organization (idempotent) + list + update
            HttpHeaders orgHeaders = sessionHeaders(sessionCookie, csrfToken, null);
            orgHeaders.set("Idempotency-Key", "idem-org-" + tag);
            ResponseEntity<Map<String, Object>> createdOrg = exchange(
                    "/api/v1/organizations",
                    HttpMethod.POST,
                    orgHeaders,
                    Map.of("name", "IT Org " + tag, "default_workspace_name", "IT WS " + tag)
            );
            assertThat(createdOrg.getStatusCode()).isEqualTo(HttpStatus.CREATED);
            @SuppressWarnings("unchecked")
            Map<String, Object> orgMap = (Map<String, Object>) dataMap(createdOrg).get("organization");
            @SuppressWarnings("unchecked")
            Map<String, Object> wsMap = (Map<String, Object>) dataMap(createdOrg).get("default_workspace");
            orgId = (String) orgMap.get("organization_id");
            wsId = (String) wsMap.get("workspace_id");

            // Replay idempotent org creation returns same org
            ResponseEntity<Map<String, Object>> replayOrg = exchange(
                    "/api/v1/organizations",
                    HttpMethod.POST,
                    orgHeaders,
                    Map.of("name", "IT Org " + tag, "default_workspace_name", "IT WS " + tag)
            );
            assertThat(replayOrg.getStatusCode()).isEqualTo(HttpStatus.CREATED);
            @SuppressWarnings("unchecked")
            Map<String, Object> replayOrgMap = (Map<String, Object>) dataMap(replayOrg).get("organization");
            assertThat(replayOrgMap.get("organization_id")).isEqualTo(orgId);

            // 5. Invite member -> accept invitation
            ResponseEntity<Map<String, Object>> invResp = exchange(
                    "/api/v1/workspaces/" + wsId + "/invitations",
                    HttpMethod.POST,
                    sessionHeaders,
                    Map.of("email", memberEmail, "role", "analyst")
            );
            assertThat(invResp.getStatusCode()).isEqualTo(HttpStatus.CREATED);
            String inviteToken = (String) dataMap(invResp).get("token");

            ResponseEntity<Map<String, Object>> accepted = exchange(
                    "/api/v1/auth/invitations/accept",
                    HttpMethod.POST,
                    jsonHeaders(),
                    Map.of("token", inviteToken, "password", "MemberSecurePass2026!", "display_name", "IT Analyst")
            );
            assertThat(accepted.getStatusCode()).isEqualTo(HttpStatus.OK);
            memberUserId = (String) dataMap(accepted).get("user_id");

            // 6. Invite link -> preview -> join
            ResponseEntity<Map<String, Object>> linkResp = exchange(
                    "/api/v1/workspaces/" + wsId + "/invite-links",
                    HttpMethod.POST,
                    sessionHeaders,
                    Map.of("label", "Team Join", "role", "viewer", "max_uses", 5, "expires_in_hours", 24)
            );
            assertThat(linkResp.getStatusCode()).isEqualTo(HttpStatus.CREATED);
            String linkCode = (String) dataMap(linkResp).get("code");

            ResponseEntity<Map<String, Object>> preview = exchange(
                    "/api/v1/auth/invite-links/preview",
                    HttpMethod.POST,
                    jsonHeaders(),
                    Map.of("code", linkCode)
            );
            assertThat(preview.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(preview).get("role")).isEqualTo("viewer");

            ResponseEntity<Map<String, Object>> joined = exchange(
                    "/api/v1/auth/invite-links/join",
                    HttpMethod.POST,
                    jsonHeaders(),
                    Map.of("code", linkCode, "email", joinerEmail, "password", "JoinerSecurePass2026!", "display_name", "IT Viewer")
            );
            assertThat(joined.getStatusCode()).isEqualTo(HttpStatus.OK);
            joinerUserId = (String) dataMap(joined).get("user_id");

            // 7. Create Workspace API Key and authenticate with Bearer token
            ResponseEntity<Map<String, Object>> apiKeyResp = exchange(
                    "/api/v1/workspaces/" + wsId + "/api-keys",
                    HttpMethod.POST,
                    sessionHeaders,
                    Map.of("name", "CI Key", "role", "viewer", "expires_in_days", 7)
            );
            assertThat(apiKeyResp.getStatusCode()).isEqualTo(HttpStatus.CREATED);
            String apiKeyToken = (String) dataMap(apiKeyResp).get("token");
            String apiKeyId = (String) dataMap(apiKeyResp).get("api_key_id");

            HttpHeaders bearerHeaders = jsonHeaders();
            bearerHeaders.setBearerAuth(apiKeyToken);
            bearerHeaders.set("X-Workspace-ID", wsId);
            ResponseEntity<Map<String, Object>> jobsWithKey = exchange("/api/v1/jobs?page=1&page_size=5", HttpMethod.GET, bearerHeaders, null);
            assertThat(jobsWithKey.getStatusCode()).isEqualTo(HttpStatus.OK);

            // Viewer API key cannot write (RBAC 403)
            ResponseEntity<Map<String, Object>> forbiddenWrite = exchange(
                    "/api/v1/fields",
                    HttpMethod.POST,
                    bearerHeaders,
                    Map.of("code", "forbidden_field_" + tag, "display_name", "Should Fail")
            );
            assertThat(forbiddenWrite.getStatusCode()).isEqualTo(HttpStatus.FORBIDDEN);

            // Revoke API key -> 401
            ResponseEntity<Void> revokeKey = restTemplate.exchange(
                    "/api/v1/workspaces/" + wsId + "/api-keys/" + apiKeyId,
                    HttpMethod.DELETE,
                    new HttpEntity<>(sessionHeaders),
                    Void.class
            );
            assertThat(revokeKey.getStatusCode()).isEqualTo(HttpStatus.NO_CONTENT);
            ResponseEntity<Map<String, Object>> revokedCall = exchange("/api/v1/jobs?page=1&page_size=5", HttpMethod.GET, bearerHeaders, null);
            assertThat(revokedCall.getStatusCode()).isEqualTo(HttpStatus.UNAUTHORIZED);

            // 8. Logout -> session invalidated
            ResponseEntity<Void> logout = restTemplate.exchange(
                    "/api/v1/auth/logout",
                    HttpMethod.POST,
                    new HttpEntity<>(sessionHeaders),
                    Void.class
            );
            assertThat(logout.getStatusCode()).isEqualTo(HttpStatus.NO_CONTENT);
            ResponseEntity<Map<String, Object>> afterLogout = exchange("/api/v1/auth/me", HttpMethod.GET, sessionHeaders, null);
            assertThat(afterLogout.getStatusCode()).isEqualTo(HttpStatus.UNAUTHORIZED);
        } finally {
            if (wsId != null) {
                jdbcTemplate.update("DELETE FROM workspace_api_keys WHERE workspace_id = ?", wsId);
                jdbcTemplate.update("DELETE FROM workspace_invite_links WHERE workspace_id = ?", wsId);
                jdbcTemplate.update("DELETE FROM workspace_invitations WHERE workspace_id = ?", wsId);
                jdbcTemplate.update("DELETE FROM workspace_memberships WHERE workspace_id = ?", wsId);
                jdbcTemplate.update("DELETE FROM workspaces WHERE workspace_id = ?", wsId);
            }
            if (orgId != null) {
                jdbcTemplate.update("DELETE FROM organization_audit_logs WHERE organization_id = ?", orgId);
                jdbcTemplate.update("DELETE FROM organization_creation_idempotency WHERE organization_id = ?", orgId);
                jdbcTemplate.update("DELETE FROM organization_memberships WHERE organization_id = ?", orgId);
                jdbcTemplate.update("DELETE FROM organizations WHERE organization_id = ?", orgId);
            }
            for (String uid : List.of(ownerUserId, memberUserId == null ? "" : memberUserId, joinerUserId == null ? "" : joinerUserId)) {
                if (uid.isBlank()) continue;
                jdbcTemplate.update("DELETE FROM auth_sessions WHERE user_id = ?", uid);
                jdbcTemplate.update("DELETE FROM auth_audit_logs WHERE user_id = ?", uid);
                jdbcTemplate.update("DELETE FROM local_password_credentials WHERE identity_id IN (SELECT identity_id FROM auth_identities WHERE user_id = ?)", uid);
                jdbcTemplate.update("DELETE FROM auth_identities WHERE user_id = ?", uid);
                jdbcTemplate.update("DELETE FROM users WHERE user_id = ?", uid);
            }
            jdbcTemplate.update("DELETE FROM auth_login_throttles WHERE 1 = 1");
        }
    }

    @Test
    void p2ResumesWorkbenchExtractionsAndEcosystemTrendsEndToEnd() {
        String ws = "ws_p2_it_" + UUID.randomUUID().toString().substring(0, 8);
        String tag = UUID.randomUUID().toString().substring(0, 8);
        String resumeId = "res_" + tag;
        String parseRunId = "rpr_" + tag;
        String resumeSkillId = "rsk_" + tag;
        String jobId = "job_p2_" + tag;
        String revId1 = "erev_1_" + tag;
        String extRunId = "extr_" + tag;
        String scanRunId = "escan_" + tag;
        String topicId = "etopic_" + tag;
        String snapId = "esnap_" + tag;
        String ecoEvId = "eev_" + tag;

        HttpHeaders wsHeaders = devHeaders(ws);
        try {
            // 1. Seed resume + parse run + resume_skill
            jdbcTemplate.update(
                    """
                    INSERT INTO resumes (
                        resume_id, workspace_id, original_file_name, detected_content_type,
                        file_size, file_sha256, object_key, workflow_disposition, created_at, updated_at
                    ) VALUES (?, ?, 'alice_cv.pdf', 'application/pdf', 12345, ?, ?, 'active', NOW(), NOW())
                    """,
                    resumeId, ws, "sha_" + tag, "resumes/" + resumeId + "/original.pdf"
            );
            jdbcTemplate.update(
                    """
                    INSERT INTO resume_parse_runs (
                        parse_run_id, workspace_id, resume_id, run_no, status, stage, progress,
                        completed_stages, stage_updated_at, state_version, source_object_key,
                        source_file_name, source_content_type, source_file_sha256, source_file_size,
                        model_name, parser_version, prompt_version, schema_version, extractor_version,
                        extraction_fingerprint, warnings, created_at, updated_at
                    ) VALUES (
                        ?, ?, ?, 1, 'failed', 'extracting', 0.5,
                        CAST('["cleaning"]' AS JSON), NOW(), 1, ?,
                        'alice_cv.pdf', 'application/pdf', ?, 12345,
                        'qwen3.5', 'v1', 'v1', 'v1', 'v1', ?, CAST('[]' AS JSON), NOW(), NOW()
                    )
                    """,
                    parseRunId, ws, resumeId, "resumes/" + resumeId + "/original.pdf", "sha_" + tag, "fp_" + tag
            );
            jdbcTemplate.update(
                    """
                    INSERT INTO resume_skills (
                        resume_skill_id, workspace_id, name, normalized_name, category, source, is_active, created_at, updated_at
                    ) VALUES (?, ?, 'Spring Boot', 'spring boot', 'software_development', 'resume', 1, NOW(), NOW())
                    """,
                    resumeSkillId, ws
            );

            // Resume reads & workflow transitions
            assertThat(exchange("/api/v1/resumes?page=1&page_size=10", HttpMethod.GET, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resumes/" + resumeId, HttpMethod.GET, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resumes/" + resumeId + "/progress", HttpMethod.GET, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resumes/" + resumeId + "/versions", HttpMethod.GET, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resumes/" + resumeId + "/versions/1", HttpMethod.GET, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);

            // Retry -> creates run_no=2 pending -> Cancel
            ResponseEntity<Map<String, Object>> retry = exchange("/api/v1/resumes/" + resumeId + "/retry", HttpMethod.POST, wsHeaders, null);
            assertThat(retry.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
            assertThat(dataMap(retry).get("run_no")).isEqualTo(2);

            assertThat(exchange("/api/v1/resumes/" + resumeId + "/cancel", HttpMethod.POST, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resumes/" + resumeId + "/ignore", HttpMethod.POST, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resumes/" + resumeId + "/manual-entry", HttpMethod.POST, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resumes/" + resumeId + "/archive", HttpMethod.POST, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resumes/" + resumeId + "/unarchive", HttpMethod.POST, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);

            // Resume Workbench + Resume Skills
            assertThat(exchange("/api/v1/resume-workbench/stats/today", HttpMethod.GET, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resume-workbench/queue?page=1&page_size=10", HttpMethod.GET, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resume-workbench/talents?page=1&page_size=10", HttpMethod.GET, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resume-skills/" + resumeSkillId + "/archive", HttpMethod.POST, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(exchange("/api/v1/resume-skills/" + resumeSkillId + "/unarchive", HttpMethod.POST, wsHeaders, null).getStatusCode()).isEqualTo(HttpStatus.OK);

            // Hard delete -> enqueues resume_file_deletions for ResumeWorker
            ResponseEntity<Void> delResume = restTemplate.exchange(
                    "/api/v1/resumes/" + resumeId, HttpMethod.DELETE, new HttpEntity<>(wsHeaders), Void.class
            );
            assertThat(delResume.getStatusCode()).isEqualTo(HttpStatus.NO_CONTENT);
            Integer deletionRows = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM resume_file_deletions WHERE workspace_id = ? AND resume_id = ?",
                    Integer.class, ws, resumeId
            );
            assertThat(deletionRows).isGreaterThanOrEqualTo(1);

            // 2. Extraction Runs + Job Extraction Revisions (If-Match, Idempotency-Key, quality_status='pending', restore)
            jdbcTemplate.update(
                    """
                    INSERT INTO extraction_runs (
                        extraction_id, workspace_id, raw_posting_id, cleaned_posting_id,
                        model_name, prompt_version, schema_version, extraction_fingerprint,
                        status, created_at
                    ) VALUES (?, ?, 'rjp_x', 'cjp_x', 'qwen3.5', 'v1', 'v1', ?, 'succeeded', NOW())
                    """,
                    extRunId, ws, "efp_" + tag
            );
            ResponseEntity<Map<String, Object>> runsList = exchange("/api/v1/extraction-runs?page=1&page_size=10", HttpMethod.GET, wsHeaders, null);
            assertThat(runsList.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(((Number) dataMap(runsList).get("total")).longValue()).isEqualTo(1L);

            ResponseEntity<Map<String, Object>> clearRuns = exchange("/api/v1/extraction-runs", HttpMethod.DELETE, wsHeaders, null);
            assertThat(clearRuns.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(((Number) dataMap(clearRuns).get("deleted_count")).intValue()).isEqualTo(1);

            jdbcTemplate.update(
                    """
                    INSERT INTO jobs (
                        job_id, workspace_id, job_number, normalized_name, field, level,
                        status, current_version, published_version, current_extraction_revision_id,
                        extraction_revision_no, created_at, updated_at
                    ) VALUES (?, ?, ?, 'staff java', 'backend', 'senior', 'published', 1, 1, ?, 1, NOW(), NOW())
                    """,
                    jobId, ws, "JOB-IT-" + tag, revId1
            );
            jdbcTemplate.update(
                    """
                    INSERT INTO extraction_revisions (
                        revision_id, workspace_id, job_id, resource_type, resource_id, revision_no,
                        source, created_at, payload, payload_digest, schema_version, normalizer_version,
                        diff_version, diff_summary, quality_status, quality_attempt, quality_retries
                    ) VALUES (?, ?, ?, 'job', ?, 1, 'llm', NOW(), CAST('{"job_name":"Staff Java"}' AS JSON),
                              'digest_v1', 'v1', 'v1', 'v1', 'initial', 'succeeded', 1, 0)
                    """,
                    revId1, ws, jobId, jobId
            );

            ResponseEntity<Map<String, Object>> currExt = exchange("/api/v1/jobs/" + jobId + "/extraction", HttpMethod.GET, wsHeaders, null);
            assertThat(currExt.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(currExt.getHeaders().getETag()).isEqualTo("\"1\"");

            // Missing If-Match -> 428
            HttpHeaders noIfMatch = devHeaders(ws);
            noIfMatch.set("Idempotency-Key", "ext-idem-1-" + tag);
            ResponseEntity<Map<String, Object>> precond = exchange(
                    "/api/v1/jobs/" + jobId + "/extraction",
                    HttpMethod.PUT,
                    noIfMatch,
                    Map.of("payload", Map.of("job_name", "Staff Java 21"), "reason", "修正标题")
            );
            assertThat(precond.getStatusCode()).isEqualTo(HttpStatus.PRECONDITION_REQUIRED);

            // Valid PUT with If-Match "1" -> creates rev 2 with quality_status='pending'
            HttpHeaders putHeaders = devHeaders(ws);
            putHeaders.set("Idempotency-Key", "ext-idem-2-" + tag);
            putHeaders.set(HttpHeaders.IF_MATCH, "\"1\"");
            ResponseEntity<Map<String, Object>> updatedExt = exchange(
                    "/api/v1/jobs/" + jobId + "/extraction",
                    HttpMethod.PUT,
                    putHeaders,
                    Map.of("payload", Map.of("job_name", "Staff Java 21"), "reason", "修正标题")
            );
            assertThat(updatedExt.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(updatedExt.getHeaders().getETag()).isEqualTo("\"2\"");
            String qStatus = jdbcTemplate.queryForObject(
                    "SELECT quality_status FROM extraction_revisions WHERE workspace_id = ? AND resource_id = ? AND revision_no = 2",
                    String.class, ws, jobId
            );
            assertThat(qStatus).isEqualTo("pending");

            // Restore revision 1 -> creates rev 3
            HttpHeaders restoreHeaders = devHeaders(ws);
            restoreHeaders.set("Idempotency-Key", "ext-restore-" + tag);
            restoreHeaders.set(HttpHeaders.IF_MATCH, "\"2\"");
            ResponseEntity<Map<String, Object>> restored = exchange(
                    "/api/v1/jobs/" + jobId + "/extraction/revisions/1/restore",
                    HttpMethod.POST,
                    restoreHeaders,
                    Map.of("reason", "回滚")
            );
            assertThat(restored.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(restored.getHeaders().getETag()).isEqualTo("\"3\"");

            // 3. Ecosystem Trends (latest + evidence)
            jdbcTemplate.update(
                    """
                    INSERT INTO ecosystem_trend_scan_runs (
                        scan_run_id, status, taxonomy_version, source_policy_version,
                        requested_sources, source_results, evidence_count, topic_count,
                        stage_timings_ms, started_at, finished_at, created_at
                    ) VALUES (?, 'succeeded', 'v1', 'v1', CAST('["github"]' AS JSON), CAST('[]' AS JSON),
                              1, 1, CAST('{}' AS JSON), NOW(), NOW(), NOW())
                    """,
                    scanRunId
            );
            jdbcTemplate.update(
                    """
                    INSERT INTO ecosystem_trend_topics (
                        topic_id, canonical_name, normalized_name, display_name, description, topic_type,
                        lifecycle_state, confidence, created_by, discovery_method,
                        first_seen_at, last_seen_at, created_at, updated_at
                    ) VALUES (?, 'MCP Protocol', ?, 'MCP Protocol', 'Model Context Protocol', 'protocol',
                              'rising', 0.92, 'system', 'trend', NOW(), NOW(), NOW(), NOW())
                    """,
                    topicId, "mcp-protocol-" + tag
            );
            jdbcTemplate.update(
                    """
                    INSERT INTO ecosystem_trend_topic_snapshots (
                        topic_snapshot_id, scan_run_id, topic_id, lifecycle_state, confidence, signal_payload, created_at
                    ) VALUES (?, ?, ?, 'rising', 0.92, CAST('{"momentum":0.88}' AS JSON), NOW())
                    """,
                    snapId, scanRunId, topicId
            );
            jdbcTemplate.update(
                    """
                    INSERT INTO ecosystem_trend_evidence (
                        evidence_id, source_type, source_role, source_item_id, url, canonical_url,
                        title, raw_text, collected_at, time_window, metrics, tags, source_weight,
                        content_digest, first_seen_at, last_seen_at
                    ) VALUES (?, 'github', 'primary', ?, 'https://example.com/mcp', 'https://example.com/mcp',
                              'MCP Adoption', 'Rapid adoption across IDEs', NOW(), '30d',
                              CAST('{}' AS JSON), CAST('["mcp"]' AS JSON), 0.9, ?, NOW(), NOW())
                    """,
                    ecoEvId, "item_" + tag, "dig_" + tag
            );

            ResponseEntity<Map<String, Object>> ecoLatest = exchange("/api/v1/ecosystem-trends/latest", HttpMethod.GET, wsHeaders, null);
            assertThat(ecoLatest.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat((List<?>) dataMap(ecoLatest).get("topics")).isNotEmpty();

            ResponseEntity<Map<String, Object>> ecoEv = exchange("/api/v1/ecosystem-trends/evidence/" + ecoEvId, HttpMethod.GET, wsHeaders, null);
            assertThat(ecoEv.getStatusCode()).isEqualTo(HttpStatus.OK);
            assertThat(dataMap(ecoEv).get("title")).isEqualTo("MCP Adoption");
        } finally {
            jdbcTemplate.update("DELETE FROM ecosystem_trend_evidence WHERE evidence_id = ?", ecoEvId);
            jdbcTemplate.update("DELETE FROM ecosystem_trend_topic_snapshots WHERE topic_snapshot_id = ?", snapId);
            jdbcTemplate.update("DELETE FROM ecosystem_trend_topics WHERE topic_id = ?", topicId);
            jdbcTemplate.update("DELETE FROM ecosystem_trend_scan_runs WHERE scan_run_id = ?", scanRunId);
            jdbcTemplate.update("DELETE FROM extraction_revision_idempotency WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM extraction_revisions WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM extraction_runs WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM jobs WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM resume_file_deletions WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM resume_skills WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM resume_parse_runs WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM resumes WHERE workspace_id = ?", ws);
        }
    }

    private static HttpHeaders jsonHeaders() {
        HttpHeaders h = new HttpHeaders();
        h.setContentType(MediaType.APPLICATION_JSON);
        return h;
    }

    private static HttpHeaders devHeaders(String ws) {
        HttpHeaders h = jsonHeaders();
        h.set("X-Workspace-ID", ws);
        return h;
    }

    private static HttpHeaders sessionHeaders(String sessionCookie, String csrfToken, String ws) {
        HttpHeaders h = jsonHeaders();
        h.add(HttpHeaders.COOKIE, "artifex_session=" + sessionCookie);
        h.set("X-CSRF-Token", csrfToken);
        if (ws != null) h.set("X-Workspace-ID", ws);
        return h;
    }

    private static String extractCookieValue(List<String> setCookies, String name) {
        if (setCookies == null) return null;
        String prefix = name + "=";
        for (String header : setCookies) {
            if (header.startsWith(prefix)) {
                int semi = header.indexOf(';');
                return semi > 0 ? header.substring(prefix.length(), semi) : header.substring(prefix.length());
            }
        }
        return null;
    }

    private ResponseEntity<Map<String, Object>> exchange(
            String path,
            HttpMethod method,
            HttpHeaders headers,
            Object body
    ) {
        HttpEntity<Object> entity = body == null ? new HttpEntity<>(headers) : new HttpEntity<>(body, headers);
        return restTemplate.exchange(path, method, entity, new ParameterizedTypeReference<>() {});
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> dataMap(ResponseEntity<Map<String, Object>> resp) {
        assertThat(resp.getBody()).isNotNull();
        assertThat(resp.getBody().get("success")).isEqualTo(true);
        return (Map<String, Object>) resp.getBody().get("data");
    }
}
