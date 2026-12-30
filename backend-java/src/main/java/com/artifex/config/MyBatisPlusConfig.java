package com.artifex.config;

import com.artifex.common.context.WorkspaceContext;
import com.baomidou.mybatisplus.annotation.DbType;
import com.baomidou.mybatisplus.extension.plugins.MybatisPlusInterceptor;
import com.baomidou.mybatisplus.extension.plugins.handler.TenantLineHandler;
import com.baomidou.mybatisplus.extension.plugins.inner.PaginationInnerInterceptor;
import com.baomidou.mybatisplus.extension.plugins.inner.TenantLineInnerInterceptor;
import net.sf.jsqlparser.expression.Expression;
import net.sf.jsqlparser.expression.StringValue;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import java.util.Locale;
import java.util.Set;

/**
 * Enforces automatic workspace_id tenant isolation on every MyBatis-Plus query
 * against MySQL 8.4 (InnoDB).
 */
@Configuration
public class MyBatisPlusConfig {

    /**
     * Global tables in MySQL that do NOT carry a workspace_id column
     * (plus CDC idempotency/checkpoint/DLQ tables).
     */
    public static final Set<String> GLOBAL_IGNORED_TABLES = Set.of(
            "alembic_version",
            "auth_audit_logs",
            "auth_identities",
            "auth_login_throttles",
            "auth_sessions",
            "cdc_consumed_events",
            "cdc_consumer_checkpoints",
            "cdc_dlq_events",
            "checkpoint_blobs",
            "checkpoint_migrations",
            "checkpoint_writes",
            "checkpoints",
            "consumed_events",
            "ecosystem_semantic_cache",
            "ecosystem_skill_candidate_evidence",
            "ecosystem_skill_candidate_topics",
            "ecosystem_skill_candidates",
            "ecosystem_source_response_cache",
            "ecosystem_trend_evidence",
            "ecosystem_trend_evidence_semantics",
            "ecosystem_trend_novelty_candidates",
            "ecosystem_trend_scan_evidence",
            "ecosystem_trend_scan_runs",
            "ecosystem_trend_topic_aliases",
            "ecosystem_trend_topic_evidence",
            "ecosystem_trend_topic_snapshots",
            "ecosystem_trend_topics",
            "local_password_credentials",
            "organization_audit_logs",
            "organization_creation_idempotency",
            "organization_memberships",
            "organizations",
            "outbox_dlq_events",
            "outbox_events",
            "sso_oauth_states",
            "user_avatars",
            "users",
            "workspaces"
    );

    @Bean
    public MybatisPlusInterceptor mybatisPlusInterceptor() {
        MybatisPlusInterceptor interceptor = new MybatisPlusInterceptor();
        interceptor.addInnerInterceptor(new TenantLineInnerInterceptor(new TenantLineHandler() {
            @Override
            public Expression getTenantId() {
                return new StringValue(WorkspaceContext.requireWorkspaceId());
            }

            @Override
            public String getTenantIdColumn() {
                return "workspace_id";
            }

            @Override
            public boolean ignoreTable(String tableName) {
                if (WorkspaceContext.isBypass()) {
                    return true;
                }
                if (tableName == null) {
                    return true;
                }
                String normalized = tableName.replace("`", "").replace("\"", "").toLowerCase(Locale.ROOT);
                int dot = normalized.lastIndexOf('.');
                if (dot >= 0) {
                    normalized = normalized.substring(dot + 1);
                }
                return GLOBAL_IGNORED_TABLES.contains(normalized);
            }
        }));
        interceptor.addInnerInterceptor(new PaginationInnerInterceptor(DbType.MYSQL));
        return interceptor;
    }
}
