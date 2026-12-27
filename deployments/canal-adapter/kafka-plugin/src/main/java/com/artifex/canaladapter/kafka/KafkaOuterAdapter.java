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
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;

/**
 * Canal Adapter outer adapter that publishes FlatMessage-compatible JSON into
 * Kafka after the adapter has consumed TCP messages from Canal Server.
 *
 * <p>Every Kafka send is settled synchronously (broker ack) before returning
 * to Canal Adapter, so the adapter only ACKs its Canal batch after Kafka
 * accepted the records. The event id and partition key are deterministic, so
 * adapter retries or restarts replay idempotently downstream.</p>
 */
@SPI("kafka")
public class KafkaOuterAdapter implements OuterAdapter {

    private static final Logger logger = LoggerFactory.getLogger(KafkaOuterAdapter.class);

    private KafkaProducer<String, String> producer;
    private String topic;
    private long sendTimeoutMs;
    private List<PartitionRule> partitionRules = Collections.emptyList();

    @Override
    public void init(OuterAdapterConfig configuration, Properties envProperties) {
        Map<String, String> props = configuration == null || configuration.getProperties() == null
                ? Collections.emptyMap()
                : configuration.getProperties();
        String bootstrapServers = value(props, "bootstrap.servers", "127.0.0.1:9092");
        topic = value(props, "topic", "artifex.canal.binlog");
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
        kafka.put(ProducerConfig.CLIENT_ID_CONFIG, value(props, "client.id", "artifex-canal-adapter"));

        partitionRules = parsePartitionRules(props.get("partitionHash"));
        producer = new KafkaProducer<>(kafka);
        logger.info("ARTIFEX Canal Kafka adapter initialized: bootstrap={}, topic={}, partitionsRules={}",
                bootstrapServers, topic, partitionRules.size());
    }

    @Override
    public void sync(List<Dml> dmls) {
        if (dmls == null || dmls.isEmpty()) {
            return;
        }
        List<Future<RecordMetadata>> futures = new ArrayList<>(dmls.size());
        List<String> keys = new ArrayList<>(dmls.size());
        for (Dml dml : dmls) {
            String key = partitionKey(dml);
            Map<String, Object> message = flatMessage(dml);
            String payload = JSON.toJSONString(message);
            keys.add(key);
            futures.add(producer.send(new ProducerRecord<>(topic, key, payload)));
        }
        for (int i = 0; i < futures.size(); i++) {
            try {
                futures.get(i).get(sendTimeoutMs, TimeUnit.MILLISECONDS);
            } catch (Exception error) {
                throw new IllegalStateException(
                        "Failed to publish Canal DML to Kafka topic " + topic + " key=" + keys.get(i),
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

    /**
     * Stable numeric id derived from the DML content that does not change when
     * Canal Adapter replays the same batch after a failure. The Kafka broker
     * topic/partition/offset is intentionally absent (it changes on replay).
     */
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

    private static final class PartitionRule {
        private final Pattern pattern;
        private final List<String> columns;

        private PartitionRule(Pattern pattern, List<String> columns) {
            this.pattern = pattern;
            this.columns = columns;
        }

        @Override
        public String toString() {
            return pattern.pattern() + ":" + columns;
        }
    }
}
