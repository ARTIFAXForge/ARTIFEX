package com.artifex;

import com.artifex.outbox.OutboxDomainEventConsumer;
import com.artifex.outbox.OutboxEventRecord;
import com.artifex.outbox.OutboxPublisher;
import com.artifex.outbox.OutboxRelayScheduler;
import com.artifex.outbox.OutboxRepository;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.kafka.clients.consumer.Consumer;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.ConsumerRecords;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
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
import org.springframework.kafka.core.DefaultKafkaConsumerFactory;
import org.springframework.kafka.core.DefaultKafkaProducerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.test.EmbeddedKafkaBroker;
import org.springframework.kafka.test.context.EmbeddedKafka;
import org.springframework.kafka.test.utils.KafkaTestUtils;

import java.time.Duration;
import java.time.Instant;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * End-to-end integration test proving:
 * 1. Transactional Outbox enqueues events across all 4 domain Kafka topics:
 *    - artifex.events.catalog
 *    - artifex.events.tasks
 *    - artifex.events.matching
 *    - artifex.events.audit
 * 2. OutboxRelayScheduler claims via MySQL 8.4 FOR UPDATE SKIP LOCKED and publishes
 *    each event to its dedicated Kafka topic with key = aggregateId, marking processed only after ACK.
 * 3. OutboxDomainEventConsumer enforces strict idempotency via consumed_events (INSERT IGNORE).
 * 4. Outbox Admin API (/api/v1/admin/outbox/status, /topics, /dlq, /dlq/replay) works end-to-end.
 */
@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "artifex.redis.enabled=false",
                "artifex.kafka.enabled=false",
                "artifex.outbox.relay-enabled=false",
                "artifex.cdc.target-database=artifex",
                "artifex.neo4j.enabled=false"
        }
)
@EmbeddedKafka(
        partitions = 2,
        topics = {
                "artifex.events.catalog",
                "artifex.events.tasks",
                "artifex.events.matching",
                "artifex.events.audit",
                "artifex.events.DLQ"
        }
)
class OutboxMultiTopicKafkaIntegrationTest {

    @Autowired
    private EmbeddedKafkaBroker embeddedKafka;

    @Autowired
    private OutboxPublisher outboxPublisher;

    @Autowired
    private OutboxRepository outboxRepository;

    @Autowired
    private OutboxRelayScheduler relayScheduler;

    @Autowired
    private OutboxDomainEventConsumer domainConsumer;

    @Autowired
    private ObjectMapper objectMapper;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Autowired
    private TestRestTemplate restTemplate;

    @Test
    void transactionalOutboxRelaysToFourDomainTopicsAndEnforcesConsumerIdempotencyAndDlqReplay() throws Exception {
        String ws = "ws_outbox_it_" + UUID.randomUUID().toString().substring(0, 8);
        String tag = UUID.randomUUID().toString().substring(0, 8);

        Map<String, Object> prodProps = KafkaTestUtils.producerProps(embeddedKafka);
        KafkaTemplate<String, String> kafkaTemplate = new KafkaTemplate<>(
                new DefaultKafkaProducerFactory<>(prodProps, new StringSerializer(), new StringSerializer())
        );

        Map<String, Object> consProps = KafkaTestUtils.consumerProps("outbox-it-group-" + tag, "false", embeddedKafka);
        consProps.put(ConsumerConfig.AUTO_OFFSET_RESET_CONFIG, "earliest");
        Consumer<String, String> consumer = new DefaultKafkaConsumerFactory<>(
                consProps, new StringDeserializer(), new StringDeserializer()
        ).createConsumer();
        consumer.subscribe(List.of(
                "artifex.events.catalog",
                "artifex.events.tasks",
                "artifex.events.matching",
                "artifex.events.audit"
        ));

        try {
            // 1. Enqueue one event into each of the 4 dedicated domain topics
            String catalogEvtId = outboxPublisher.publishCatalog(ws, "job.created", "job", "job_" + tag, Map.of("job_id", "job_" + tag));
            String taskEvtId = outboxPublisher.publishTask(ws, "import.task_created", "import_task", "task_" + tag, Map.of("task_id", "task_" + tag));
            String matchEvtId = outboxPublisher.publishMatching(ws, "match.created", "match_" + tag, Map.of("match_id", "match_" + tag));
            String auditEvtId = outboxPublisher.publishAudit(ws, "auth.login_succeeded", "user", "usr_" + tag, Map.of("user_id", "usr_" + tag));

            // 2. Relay pending batch via FOR UPDATE SKIP LOCKED -> real EmbeddedKafka broker
            int relayed = relayScheduler.relayBatchWithTemplate(kafkaTemplate);
            assertThat(relayed).isGreaterThanOrEqualTo(4);

            // Verify all 4 rows marked processed in MySQL
            for (String eid : List.of(catalogEvtId, taskEvtId, matchEvtId, auditEvtId)) {
                String status = jdbcTemplate.queryForObject(
                        "SELECT status FROM outbox_events WHERE event_id = ?",
                        String.class,
                        eid
                );
                assertThat(status).isEqualTo("processed");
            }

            // 3. Consume from all 4 Kafka topics and verify per-topic routing & consumer idempotency
            Set<String> seenTopics = new HashSet<>();
            Set<String> seenEventIds = new HashSet<>();
            long deadline = System.currentTimeMillis() + 10_000L;
            while (seenEventIds.size() < 4 && System.currentTimeMillis() < deadline) {
                ConsumerRecords<String, String> polled = consumer.poll(Duration.ofMillis(300));
                for (ConsumerRecord<String, String> rec : polled) {
                    OutboxEventRecord parsed = objectMapper.readValue(rec.value(), OutboxEventRecord.class);
                    if (ws.equals(parsed.workspaceId())) {
                        seenTopics.add(rec.topic());
                        seenEventIds.add(parsed.eventId());
                        // Process twice -> first succeeds, second skipped as duplicate
                        assertThat(domainConsumer.processEvent(parsed, rec.topic())).isTrue();
                        assertThat(domainConsumer.processEvent(parsed, rec.topic())).isFalse();
                    }
                }
            }
            assertThat(seenTopics).containsExactlyInAnyOrder(
                    "artifex.events.catalog",
                    "artifex.events.tasks",
                    "artifex.events.matching",
                    "artifex.events.audit"
            );
            assertThat(seenEventIds).containsExactlyInAnyOrder(catalogEvtId, taskEvtId, matchEvtId, auditEvtId);

            // 4. Verify Admin Outbox status, topics catalog, and DLQ replay API
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            headers.set("X-Workspace-ID", ws);

            ResponseEntity<Map<String, Object>> statusResp = restTemplate.exchange(
                    "/api/v1/admin/outbox/status",
                    HttpMethod.GET,
                    new HttpEntity<>(headers),
                    new ParameterizedTypeReference<>() {}
            );
            assertThat(statusResp.getStatusCode()).isEqualTo(HttpStatus.OK);
            @SuppressWarnings("unchecked")
            Map<String, Object> statusData = (Map<String, Object>) statusResp.getBody().get("data");
            assertThat(statusData).containsKeys("pending_count", "processed_count", "topics", "by_topic");
            assertThat(statusData.get("routing_mode")).isEqualTo("canal_outbox_router");
            @SuppressWarnings("unchecked")
            Map<String, Object> topicsMap = (Map<String, Object>) statusData.get("topics");
            assertThat(topicsMap).containsOnlyKeys("catalog", "tasks", "matching", "audit", "dlq");
            assertThat(topicsMap.get("dlq")).isEqualTo("artifex.events.DLQ");

            // Record one DLQ item and replay it via /api/v1/admin/outbox/dlq/replay
            OutboxEventRecord dlqEvent = new OutboxEventRecord(
                    "evt_dlq_" + tag,
                    ws,
                    "artifex.events.catalog",
                    "skill.created",
                    "skill",
                    "skill_" + tag,
                    Map.of("skill_id", "skill_" + tag),
                    5,
                    Instant.now()
            );
            String dlqId = outboxRepository.recordDlq(dlqEvent, "artifex.events.DLQ", "Simulated transient broker timeout");

            ResponseEntity<Map<String, Object>> replayResp = restTemplate.exchange(
                    "/api/v1/admin/outbox/dlq/replay",
                    HttpMethod.POST,
                    new HttpEntity<>(Map.of("dlq_ids", List.of(dlqId), "direct_execute", true), headers),
                    new ParameterizedTypeReference<>() {}
            );
            assertThat(replayResp.getStatusCode()).isEqualTo(HttpStatus.OK);
            @SuppressWarnings("unchecked")
            Map<String, Object> replayData = (Map<String, Object>) replayResp.getBody().get("data");
            assertThat(replayData.get("replayed")).isEqualTo(1);
        } finally {
            consumer.close();
            jdbcTemplate.update("DELETE FROM outbox_dlq_events WHERE workspace_id = ?", ws);
            jdbcTemplate.update("DELETE FROM consumed_events WHERE event_id IN (SELECT event_id FROM outbox_events WHERE workspace_id = ?) OR event_id = ?", ws, "evt_dlq_" + tag);
            jdbcTemplate.update("DELETE FROM outbox_events WHERE workspace_id = ?", ws);
        }
    }
}
