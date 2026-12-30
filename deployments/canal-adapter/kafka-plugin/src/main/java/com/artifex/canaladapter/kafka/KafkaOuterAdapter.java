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

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;

/**
 * Canal Adapter outer adapter supporting two modes:
 *
 * <ol>
 *   <li><b>outbox_router</b> (default for ARTIFEX): Industrial Outbox Event Router pattern.
 *       Listens strictly to INSERT DMLs on {@code outbox_events}, extracts the target Kafka
 *       {@code topic} and partition key ({@code aggregate_id}) from each row, and publishes
 *       a clean domain event envelope JSON without leaking raw database table schemas.
 *       UPDATE/DELETE/DDL on {@code outbox_events} are ignored.</li>
 *   <li><b>flat_message</b>: Legacy raw FlatMessage forwarding mode.</li>
 * </ol>
 *
 * <p>Every Kafka send is settled synchronously (broker ACK) before returning to Canal
 * Adapter, so the adapter only ACKs its Canal batch after Kafka durably accepts all records.</p>
 */
@SPI("kafka")
public class KafkaOuterAdapter implements OuterAdapter {

    private static final Logger logger = LoggerFactory.getLogger(KafkaOuterAdapter.class);

    public static final String MODE_OUTBOX_ROUTER = "outbox_router";
    public static final String MODE_FLAT_MESSAGE = "flat_message";

    private KafkaProducer<String, String> producer;
    private String mode = MODE_OUTBOX_ROUTER;
    private String outboxTable = "outbox_events";
    private String defaultTopic = "artifex.events.catalog";
    private long sendTimeoutMs = 120_000L;
    private List<TopicRoute> topicRoutes = Collections.emptyList();
    private List<PartitionRule> partitionRules = Collections.emptyList();

    @Override
    public void init(OuterAdapterConfig configuration, Properties envProperties) {
        Map<String, String> props = configuration == null || configuration.getProperties() == null
                ? Collections.emptyMap()
                : configuration.getProperties();
        String bootstrapServers = value(props, "bootstrap.servers", "127.0.0.1:9092");
        mode = value(props, "mode", MODE_OUTBOX_ROUTER).toLowerCase(Locale.ROOT);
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

        topicRoutes = parseTopicRoutes(props.get("topicRoutes"));
        partitionRules = parsePartitionRules(props.get("partitionHash"));
        producer = new KafkaProducer<>(kafka);
        logger.info("ARTIFEX Canal Kafka adapter initialized: mode={}, bootstrap={}, outboxTable={}, defaultTopic={}",
                mode, bootstrapServers, outboxTable, defaultTopic);
    }

    @Override
    public void sync(List<Dml> dmls) {
        if (dmls == null || dmls.isEmpty()) {
            return;
        }
        List<ProducerRecord<String, String>> outbound = new ArrayList<>(dmls.size());
        for (Dml dml : dmls) {
            if (MODE_OUTBOX_ROUTER.equals(mode)) {
                collectOutboxRecords(dml, outbound);
            } else {
                String targetTopic = resolveTopic(dml);
                String key = partitionKey(dml);
                String payload = JSON.toJSONString(flatMessage(dml));
                outbound.add(new ProducerRecord<>(targetTopic, key, payload));
            }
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
                        "Failed to publish Canal event to Kafka topic " + record.topic() + " key=" + record.key(),
                        error);
            }
        }
    }

    /**
     * Converts an INSERT DML on {@code outbox_events} into one Kafka domain event record per inserted row.
     * Non-INSERT DMLs (e.g., status updates or retention deletes) and DDL statements are ignored.
     */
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
            String eventId = nonBlank(row.get("event_id"), "evt_" + stableId(dml));
            String aggregateId = nonBlank(row.get("aggregate_id"), eventId);
            String workspaceId = nonBlank(row.get("workspace_id"), "ws_default");
            String aggregateType = nonBlank(row.get("aggregate_type"), "unknown");
            String eventType = nonBlank(row.get("event_type"), "domain.event");
            Object parsedPayload = parsePayload(row.get("payload"));
            String createdAt = normalizeTimestamp(row.get("created_at"), dml.getEs());

            Map<String, Object> envelope = new LinkedHashMap<>();
            envelope.put("event_id", eventId);
            envelope.put("workspace_id", workspaceId);
            envelope.put("topic", topic);
            envelope.put("event_type", eventType);
            envelope.put("aggregate_type", aggregateType);
            envelope.put("aggregate_id", aggregateId);
            envelope.put("payload", parsedPayload);
            envelope.put("retry_count", parseInt(row.get("retry_count"), 0));
            envelope.put("created_at", createdAt);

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
                if (text.contains("T")) {
                    return text;
                }
                // MySQL DATETIME string "yyyy-MM-dd HH:mm:ss(.SSS)" -> ISO-8601 UTC
                return text.replace(' ', 'T') + "Z";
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

    private String resolveTopic(Dml dml) {
        String qualified = (dml.getDatabase() == null ? "artifex" : dml.getDatabase())
                + "." + (dml.getTable() == null ? "" : dml.getTable());
        for (TopicRoute route : topicRoutes) {
            if (route.pattern.matcher(qualified).matches()) {
                return route.topic;
            }
        }
        return defaultTopic;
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

    private Map<String, Object> flatMessage(Dml dml) {
        Map<String, Object> message = new LinkedHashMap<>();
        message.put("id", stableId(dml));
        message.put("database", dml.getDatabase());
        message.put("table", dml.getTable());
        message.put("type", dml.getType());
        message.put("es", dml.getEs());
        message.put("ts", dml.getTs());
        message.put("isDdl", dml.getIsDdl());
        message.put("pkNames", dml.getPkNames());
        message.put("data", dml.getData());
        message.put("old", dml.getOld());
        if (dml.getSql() != null) {
            message.put("sql", dml.getSql());
        }
        return message;
    }

    private String partitionKey(Dml dml) {
        String qualified = (dml.getDatabase() == null ? "artifex" : dml.getDatabase())
                + "." + (dml.getTable() == null ? "" : dml.getTable());
        Map<String, Object> row = firstRow(dml.getData());
        if (row != null) {
            for (PartitionRule rule : partitionRules) {
                if (rule.pattern.matcher(qualified).matches()) {
                    for (String column : rule.columns) {
                        Object value = row.get(column);
                        if (value != null && !String.valueOf(value).isEmpty()) {
                            return String.valueOf(value);
                        }
                    }
                }
            }
            if (dml.getPkNames() != null && !dml.getPkNames().isEmpty()) {
                StringBuilder joined = new StringBuilder();
                for (String pk : dml.getPkNames()) {
                    Object value = row.get(pk);
                    if (value == null) {
                        continue;
                    }
                    if (joined.length() > 0) {
                        joined.append(':');
                    }
                    joined.append(value);
                }
                if (joined.length() > 0) {
                    return joined.toString();
                }
            }
        }
        return null;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> firstRow(List<Map<String, Object>> data) {
        if (data == null || data.isEmpty() || !(data.get(0) instanceof Map)) {
            return null;
        }
        return (Map<String, Object>) data.get(0);
    }

    private static long stableId(Dml dml) {
        StringBuilder canonical = new StringBuilder();
        append(canonical, dml.getDatabase());
        append(canonical, dml.getTable());
        append(canonical, dml.getType());
        append(canonical, dml.getEs());
        append(canonical, dml.getIsDdl());
        append(canonical, dml.getPkNames());
        append(canonical, dml.getData());
        append(canonical, dml.getOld());
        append(canonical, dml.getSql());
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(canonical.toString().getBytes(StandardCharsets.UTF_8));
            long value = 0L;
            for (int i = 0; i < 8; i++) {
                value = (value << 8) | (digest[i] & 0xffL);
            }
            return value == Long.MIN_VALUE ? 0L : Math.abs(value);
        } catch (Exception error) {
            return canonical.toString().hashCode();
        }
    }

    private static void append(StringBuilder builder, Object value) {
        builder.append('|');
        if (value != null) {
            builder.append(JSON.toJSONString(value));
        }
    }

    private static String value(Map<String, String> props, String key, String fallback) {
        String value = props.get(key);
        return value == null || value.trim().isEmpty() ? fallback : value.trim();
    }

    private static List<PartitionRule> parsePartitionRules(String value) {
        if (value == null || value.trim().isEmpty()) {
            return Collections.emptyList();
        }
        List<PartitionRule> rules = new ArrayList<>();
        for (String rawToken : value.split("[,\\n]")) {
            String token = rawToken.trim();
            if (token.isEmpty()) {
                continue;
            }
            int split = token.lastIndexOf(':');
            if (split <= 0 || split == token.length() - 1) {
                throw new IllegalArgumentException("Invalid partitionHash token: " + token);
            }
            String pattern = token.substring(0, split).trim();
            String[] columns = token.substring(split + 1).trim().split("\\^");
            List<String> normalized = new ArrayList<>();
            for (String column : columns) {
                if (!column.trim().isEmpty()) {
                    normalized.add(column.trim());
                }
            }
            if (normalized.isEmpty()) {
                throw new IllegalArgumentException("partitionHash token has no columns: " + token);
            }
            rules.add(new PartitionRule(Pattern.compile(pattern), normalized));
        }
        return rules;
    }

    private static List<TopicRoute> parseTopicRoutes(String value) {
        if (value == null || value.trim().isEmpty()) {
            return Collections.emptyList();
        }
        List<TopicRoute> routes = new ArrayList<>();
        for (String rawToken : value.split("[,\\n]")) {
            String token = rawToken.trim();
            if (token.isEmpty()) {
                continue;
            }
            int split = token.lastIndexOf(':');
            if (split <= 0 || split == token.length() - 1) {
                throw new IllegalArgumentException("Invalid topicRoutes token: " + token);
            }
            String pattern = token.substring(0, split).trim();
            String topicName = token.substring(split + 1).trim();
            if (topicName.isEmpty()) {
                throw new IllegalArgumentException("topicRoutes token has empty topic: " + token);
            }
            routes.add(new TopicRoute(Pattern.compile(pattern), topicName));
        }
        return routes;
    }

    private static final class TopicRoute {
        private final Pattern pattern;
        private final String topic;

        private TopicRoute(Pattern pattern, String topic) {
            this.pattern = pattern;
            this.topic = topic;
        }
    }

    private static final class PartitionRule {
        private final Pattern pattern;
        private final List<String> columns;

        private PartitionRule(Pattern pattern, List<String> columns) {
            this.pattern = pattern;
            this.columns = columns;
        }
    }
}
