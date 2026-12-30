package com.artifex;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.test.context.EmbeddedKafka;

import java.util.UUID;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * Verifies Plan B (Canal Outbox Event Router -> Unified 5-Topic Kafka Bus):
 * Spring Kafka listener (OutboxDomainEventConsumer) with MANUAL_IMMEDIATE ACK
 * consumes Canal Outbox Router snake_case domain events from artifex.events.catalog
 * and artifex.events.tasks, marks outbox_events processed, enforces consumed_events
 * idempotency, and refreshes MySQL 8.4 workspace aggregation projections.
 */
@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.NONE,
        properties = {
                "artifex.redis.enabled=false",
                "artifex.neo4j.enabled=false",
                "artifex.kafka.enabled=true",
                "artifex.outbox.relay-enabled=false",
                "artifex.cdc.target-database=artifex",
                "spring.kafka.bootstrap-servers=${spring.embedded.kafka.brokers}",
                "spring.kafka.consumer.group-id=artifex-outbox-router-it",
                "artifex.kafka.consumer-group=artifex-outbox-router-it"
        }
)
@EmbeddedKafka(
        partitions = 1,
        topics = {
                "artifex.events.catalog",
                "artifex.events.tasks",
                "artifex.events.matching",
                "artifex.events.audit",
                "artifex.events.DLQ"
        }
)
class CanalKafkaRoundTripTest {

    @Autowired
    private KafkaTemplate<String, String> kafkaTemplate;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Test
    void canalOutboxRouterEventsFlowThroughUnifiedKafkaIntoMysqlConsumedAndAggregations() throws Exception {
        String tag = UUID.randomUUID().toString().substring(0, 8);
        String ws = "ws_router_it_" + tag;
        String eventId = "evt_router_" + tag;
        String jobId = "job_router_" + tag;

        // Seed workspace + published job + pending outbox row (as Java @Transactional service writes)
        jdbcTemplate.update(
                "INSERT INTO workspaces (workspace_id, organization_id, name, slug) VALUES (?, 'org_default', ?, ?)",
                ws, "Router Test " + tag, "slug-" + tag
        );
        jdbcTemplate.update(
                "INSERT INTO jobs (job_id, workspace_id, job_number, normalized_name, field, level, status) VALUES (?, ?, ?, 'Staff Platform Engineer', 'backend', 'senior', 'published')",
                jobId, ws, "JOB-" + tag
        );
        jdbcTemplate.update(
                """
                INSERT INTO outbox_events (
                    event_id, workspace_id, topic, event_type, aggregate_type, aggregate_id,
                    payload, status, retry_count, created_at
                ) VALUES (?, ?, 'artifex.events.catalog', 'job.created', 'job', ?, CAST('{"job_id":"%s"}' AS JSON), 'pending', 0, NOW(6))
                """.formatted(jobId),
                eventId, ws, jobId
        );

        // Publish the exact snake_case envelope produced by Canal Adapter KafkaOuterAdapter (outbox_router mode)
        String routerPayload = """
                {
                  "event_id": "%s",
                  "workspace_id": "%s",
                  "topic": "artifex.events.catalog",
                  "event_type": "job.created",
                  "aggregate_type": "job",
                  "aggregate_id": "%s",
                  "payload": {"job_id": "%s"},
                  "retry_count": 0,
                  "created_at": "2026-12-30T08:00:00Z"
                }
                """.formatted(eventId, ws, jobId, jobId);

        try {
            kafkaTemplate.send("artifex.events.catalog", jobId, routerPayload).get(10, TimeUnit.SECONDS);

            // Poll until OutboxDomainEventConsumer processes event, marks consumed_events, and reconciles agg_workspace_summary
            long deadline = System.currentTimeMillis() + 10_000L;
            Long pubCount = 0L;
            while (System.currentTimeMillis() < deadline) {
                var rows = jdbcTemplate.queryForList(
                        "SELECT published_jobs FROM agg_workspace_summary WHERE workspace_id = ?",
                        Long.class,
                        ws
                );
                if (!rows.isEmpty() && rows.getFirst() >= 1L) {
                    pubCount = rows.getFirst();
                    break;
                }
                Thread.sleep(100L);
            }
            assertThat(pubCount).isEqualTo(1L);

            Integer consumed = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM consumed_events WHERE consumer_group = 'artifex-outbox-router-it' AND event_id = ?",
                    Integer.class,
                    eventId
            );
            assertThat(consumed).isEqualTo(1);

            String outboxStatus = jdbcTemplate.queryForObject(
                    "SELECT status FROM outbox_events WHERE event_id = ?",
                    String.class,
                    eventId
            );
            assertThat(outboxStatus).isEqualTo("processed");
        } finally {
            jdbcTemplate.update("DELETE FROM agg_workspace_summary WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM agg_field_job_stats WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM agg_skill_demand_stats WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM consumed_events WHERE consumer_group = 'artifex-outbox-router-it'");
            jdbcTemplate.update("DELETE FROM outbox_events WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM jobs WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM workspaces WHERE workspace_id = ?", ws);
        }
    }
}
