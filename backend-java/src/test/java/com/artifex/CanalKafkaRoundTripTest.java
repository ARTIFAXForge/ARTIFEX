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
 * Verifies real Spring Kafka listener (CanalKafkaCdcConsumer) with MANUAL_IMMEDIATE ACK
 * consuming Canal FlatMessage JSON from artifex.canal.binlog into MySQL 8.4 incremental
 * aggregation tables & cdc_consumer_checkpoints.
 */
@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.NONE,
        properties = {
                "artifex.redis.enabled=false",
                "artifex.neo4j.enabled=false",
                "artifex.kafka.enabled=true",
                "artifex.cdc.target-database=artifex",
                "spring.kafka.bootstrap-servers=${spring.embedded.kafka.brokers}",
                "spring.kafka.consumer.group-id=artifex-cdc-it-embedded",
                "artifex.kafka.consumer-group=artifex-cdc-it-embedded"
        }
)
@EmbeddedKafka(partitions = 1, topics = {"artifex.canal.binlog", "artifex.canal.binlog.DLQ"})
class CanalKafkaRoundTripTest {

    @Autowired
    private KafkaTemplate<String, String> kafkaTemplate;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Test
    void canalFlatMessageFlowsThroughKafkaIntoMysqlIncrementalAggregationAndCheckpoint() throws Exception {
        String ws = "ws_kafka_it_" + UUID.randomUUID().toString().substring(0, 8);
        long pos = 700000L + (System.nanoTime() % 100000L);
        String payload = """
                {
                  "id": 777,
                  "database": "artifex",
                  "table": "jobs",
                  "type": "INSERT",
                  "es": 1735291000000,
                  "ts": 1735291000020,
                  "isDdl": false,
                  "pkNames": ["job_id"],
                  "data": [
                    {"job_id": "job_k1", "workspace_id": "%s", "field": "ai_ml_engineering", "level": "senior", "status": "published"},
                    {"job_id": "job_k2", "workspace_id": "%s", "field": "ai_ml_engineering", "level": "senior", "status": "published"}
                  ],
                  "logfileName": "mysql-bin.000001",
                  "logfileOffset": %d,
                  "gtid": "gtid-kafka-it:%d"
                }
                """.formatted(ws, ws, pos, pos);

        kafkaTemplate.send("artifex.canal.binlog", ws, payload).get(10, TimeUnit.SECONDS);

        // Poll MySQL agg_workspace_summary until consumer commits
        long deadline = System.currentTimeMillis() + 10_000L;
        Long pubCount = 0L;
        while (System.currentTimeMillis() < deadline) {
            var rows = jdbcTemplate.queryForList(
                    "SELECT published_jobs FROM agg_workspace_summary WHERE workspace_id = ?",
                    Long.class,
                    ws
            );
            if (!rows.isEmpty() && rows.getFirst() >= 2L) {
                pubCount = rows.getFirst();
                break;
            }
            Thread.sleep(100L);
        }
        assertThat(pubCount).isEqualTo(2L);

        // Verify checkpoint persisted with binlog coordinates
        Long checkpointOffset = jdbcTemplate.queryForObject(
                "SELECT binlog_offset FROM cdc_consumer_checkpoints WHERE consumer_group = 'artifex-cdc-it-embedded' AND topic = 'artifex.canal.binlog' AND partition_id = 0",
                Long.class
        );
        assertThat(checkpointOffset).isEqualTo(pos);

        // Cleanup
        jdbcTemplate.update("DELETE FROM agg_workspace_summary WHERE workspace_id = ?", ws);
        jdbcTemplate.update("DELETE FROM agg_field_job_stats WHERE workspace_id = ?", ws);
        jdbcTemplate.update("DELETE FROM cdc_consumed_events WHERE consumer_group = 'artifex-cdc-it-embedded'");
        jdbcTemplate.update("DELETE FROM cdc_consumer_checkpoints WHERE consumer_group = 'artifex-cdc-it-embedded'");
    }
}
