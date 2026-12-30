package com.artifex.canaladapter.kafka;

import com.alibaba.fastjson2.JSON;
import com.alibaba.otter.canal.client.adapter.OuterAdapter;
import com.alibaba.otter.canal.client.adapter.support.Dml;
import com.alibaba.otter.canal.client.adapter.support.OuterAdapterConfig;
import com.alibaba.otter.canal.client.adapter.support.SPI;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.clients.producer.RecordMetadata;
import org.apache.kafka.common.serialization.StringSerializer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Properties;
import java.util.UUID;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

/**
 * Pure Canal Outbox Event Router plugin for ARTIFEX.
 *
 * <p>Listens strictly to INSERT DMLs on {@code outbox_events}, extracts each row's
 * target Kafka {@code topic} and partition key ({@code aggregate_id}), and publishes
 * a standardized {@code snake_case} domain event envelope JSON. Non-INSERT DMLs
 * (status updates, cleanup deletes) and DDL statements are ignored.</p>
 *
 * <p>Every Kafka send awaits broker ACK synchronously so Canal Adapter only ACKs its
 * binlog batch after Kafka durably accepts every record.</p>
 */
@SPI("kafka")
public class KafkaOuterAdapter implements OuterAdapter {

    private static final Logger logger = LoggerFactory.getLogger(KafkaOuterAdapter.class);

    private KafkaProducer<String, String> producer;
    private String outboxTable = "outbox_events";
    private String defaultTopic = "artifex.events.catalog";
    private long sendTimeoutMs = 120_000L;

    @Override
    public void init(OuterAdapterConfig configuration, Properties envProperties) {
        Map<String, String> props = configuration == null || configuration.getProperties() == null
                ? Collections.emptyMap()
                : configuration.getProperties();
        String bootstrapServers = value(props, "bootstrap.servers", "127.0.0.1:9092");
        outboxTable = value(props, "outboxTable", "outbox_events").toLowerCase(Locale.ROOT);
        defaultTopic = value(props, "topic", "artifex.events.catalog");
        sendTimeoutMs = Long.parseLong(value(props, "send.timeout.ms", "120000"));

        Properties kafka = new Properties();
        kafka.put(ProducerConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrapServers);
        kafka.put(ProducerConfig.KEY_SERIALIZER_CLASS_CONFIG, StringSerializer.class.getName());
        kafka.put(ProducerConfig.VALUE_SERIALIZER_CLASS_CONFIG, StringSerializer.class.getName());
        kafka.put(ProducerConfig.ACKS_CONFIG, value(props, "acks", "all"));
        kafka.put(ProducerConfig.ENABLE_IDEMPOTENCE_CONFIG, value(props, "enable.idempotence", "true"));
        kafka.put(ProducerConfig.RETRIES_CONFIG, value(props, "retries", "2147483647"));
        kafka.put(ProducerConfig.LINGER_MS_CONFIG, value(props, "linger.ms", "5"));
        kafka.put(ProducerConfig.MAX_BLOCK_MS_CONFIG, value(props, "max.block.ms", "60000"));
        kafka.put(ProducerConfig.DELIVERY_TIMEOUT_MS_CONFIG, value(props, "delivery.timeout.ms", "120000"));
        kafka.put(ProducerConfig.CLIENT_ID_CONFIG, value(props, "client.id", "artifex-canal-outbox-router"));

        producer = new KafkaProducer<>(kafka);
        logger.info("ARTIFEX Canal Outbox Event Router initialized: bootstrap={}, outboxTable={}, defaultTopic={}",
                bootstrapServers, outboxTable, defaultTopic);
    }

    @Override
    public void sync(List<Dml> dmls) {
        if (dmls == null || dmls.isEmpty()) {
            return;
        }
        List<ProducerRecord<String, String>> outbound = new ArrayList<>(dmls.size());
        for (Dml dml : dmls) {
            collectOutboxRecords(dml, outbound);
        }
        if (outbound.isEmpty()) {
            return;
        }
        List<Future<RecordMetadata>> futures = new ArrayList<>(outbound.size());
        for (ProducerRecord<String, String> record : outbound) {
            futures.add(producer.send(record));
        }
        for (int i = 0; i < futures.size(); i++) {
            ProducerRecord<String, String> record = outbound.get(i);
            try {
                futures.get(i).get(sendTimeoutMs, TimeUnit.MILLISECONDS);
            } catch (Exception error) {
                throw new IllegalStateException(
                        "Failed to publish Outbox event to Kafka topic " + record.topic() + " key=" + record.key(),
                        error);
            }
        }
    }

    @Override
    public void destroy() {
        if (producer != null) {
            try {
                producer.flush();
            } finally {
                producer.close();
                producer = null;
            }
        }
    }

    void collectOutboxRecords(Dml dml, List<ProducerRecord<String, String>> out) {
        if (dml == null || Boolean.TRUE.equals(dml.getIsDdl())) {
            return;
        }
        String table = dml.getTable() == null ? "" : dml.getTable().toLowerCase(Locale.ROOT);
        if (!outboxTable.equals(table)) {
            return;
        }
        String type = dml.getType() == null ? "" : dml.getType().toUpperCase(Locale.ROOT);
        if (!"INSERT".equals(type)) {
            return;
        }
        List<Map<String, Object>> rows = dml.getData();
        if (rows == null || rows.isEmpty()) {
            return;
        }
        for (Map<String, Object> row : rows) {
            if (row == null || row.isEmpty()) {
                continue;
            }
            String topic = nonBlank(row.get("topic"), defaultTopic);
            String eventId = nonBlank(row.get("event_id"), "evt_" + UUID.randomUUID().toString().replace("-", ""));
            String aggregateId = nonBlank(row.get("aggregate_id"), eventId);

            Map<String, Object> envelope = new LinkedHashMap<>();
            envelope.put("event_id", eventId);
            envelope.put("workspace_id", nonBlank(row.get("workspace_id"), "ws_default"));
            envelope.put("topic", topic);
            envelope.put("event_type", nonBlank(row.get("event_type"), "domain.event"));
            envelope.put("aggregate_type", nonBlank(row.get("aggregate_type"), "unknown"));
            envelope.put("aggregate_id", aggregateId);
            envelope.put("payload", parsePayload(row.get("payload")));
            envelope.put("retry_count", parseInt(row.get("retry_count"), 0));
            envelope.put("created_at", normalizeTimestamp(row.get("created_at"), dml.getEs()));

            out.add(new ProducerRecord<>(topic, aggregateId, JSON.toJSONString(envelope)));
        }
    }

    private static Object parsePayload(Object raw) {
        if (raw == null) {
            return Collections.emptyMap();
        }
        if (raw instanceof Map || raw instanceof List) {
            return raw;
        }
        String text = String.valueOf(raw).trim();
        if (text.isEmpty()) {
            return Collections.emptyMap();
        }
        try {
            Object parsed = JSON.parse(text);
            return parsed == null ? Collections.emptyMap() : parsed;
        } catch (Exception ignored) {
            return Collections.singletonMap("raw", text);
        }
    }

    private static String normalizeTimestamp(Object raw, Long esMillis) {
        if (raw != null) {
            String text = String.valueOf(raw).trim();
            if (!text.isEmpty()) {
                return text.contains("T") ? text : text.replace(' ', 'T') + "Z";
            }
        }
        if (esMillis != null && esMillis > 0) {
            return Instant.ofEpochMilli(esMillis).toString();
        }
        return Instant.now().toString();
    }

    private static String nonBlank(Object raw, String fallback) {
        if (raw == null) {
            return fallback;
        }
        String text = String.valueOf(raw).trim();
        return text.isEmpty() ? fallback : text;
    }

    private static int parseInt(Object raw, int fallback) {
        if (raw == null) {
            return fallback;
        }
        if (raw instanceof Number) {
            return ((Number) raw).intValue();
        }
        try {
            return Integer.parseInt(String.valueOf(raw).trim());
        } catch (Exception ignored) {
            return fallback;
        }
    }

    private static String value(Map<String, String> props, String key, String fallback) {
        String val = props.get(key);
        return val == null || val.trim().isEmpty() ? fallback : val.trim();
    }
}
