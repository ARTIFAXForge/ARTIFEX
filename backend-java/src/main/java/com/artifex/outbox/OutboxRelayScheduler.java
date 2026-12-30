package com.artifex.outbox;

import com.artifex.config.ArtifexProperties;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.net.InetAddress;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

/**
 * Multi-Topic Transactional Outbox Relay:
 * - Claims pending outbox_events via MySQL 8.4 FOR UPDATE SKIP LOCKED.
 * - Publishes synchronously to each event's target Kafka topic with Key = aggregateId.
 * - Marks outbox_events.status = 'processed' ONLY after Kafka Broker ACK.
 * - Exhausted events are recorded into outbox_dlq_events (and sent to artifex.outbox.DLQ when available).
 */
@Component
public class OutboxRelayScheduler {

    private static final Logger log = LoggerFactory.getLogger(OutboxRelayScheduler.class);

    private final OutboxRepository outboxRepository;
    private final ObjectProvider<KafkaTemplate<String, String>> kafkaTemplateProvider;
    private final ArtifexProperties properties;
    private final ObjectMapper objectMapper;
    private final String workerId;
    private final Counter relayedCounter;
    private final Counter failedCounter;
    private final Timer relayLatencyTimer;

    public OutboxRelayScheduler(
            OutboxRepository outboxRepository,
            ObjectProvider<KafkaTemplate<String, String>> kafkaTemplateProvider,
            ArtifexProperties properties,
            ObjectMapper objectMapper,
            MeterRegistry meterRegistry
    ) {
        this.outboxRepository = outboxRepository;
        this.kafkaTemplateProvider = kafkaTemplateProvider;
        this.properties = properties;
        this.objectMapper = objectMapper;
        this.workerId = buildWorkerId();
        this.relayedCounter = Counter.builder("artifex.outbox.relayed").register(meterRegistry);
        this.failedCounter = Counter.builder("artifex.outbox.relay_failed").register(meterRegistry);
        this.relayLatencyTimer = Timer.builder("artifex.outbox.relay.latency").register(meterRegistry);
    }

    @Scheduled(fixedDelayString = "${artifex.outbox.poll-interval-ms:500}")
    public void scheduledPoll() {
        if (!properties.outbox().relayEnabled() || !properties.kafka().enabled()) {
            return;
        }
        relayBatchOnce();
    }

    public int relayBatchOnce() {
        KafkaTemplate<String, String> kafkaTemplate = kafkaTemplateProvider.getIfAvailable();
        if (kafkaTemplate == null) {
            return 0;
        }
        return relayBatchWithTemplate(kafkaTemplate);
    }

    public int relayBatchWithTemplate(KafkaTemplate<String, String> kafkaTemplate) {
        List<OutboxEventRecord> batch = outboxRepository.claimPendingBatch(
                workerId,
                properties.outbox().batchSize(),
                properties.outbox().leaseSeconds()
        );
        if (batch.isEmpty()) {
            return 0;
        }

        int maxRetries = Math.max(1, properties.outbox().maxRetries());
        int published = 0;
        for (OutboxEventRecord event : batch) {
            long start = System.nanoTime();
            try {
                String topic = resolveTopic(event);
                String key = event.aggregateId();
                String value = objectMapper.writeValueAsString(event);
                kafkaTemplate.send(topic, key, value).get(10, TimeUnit.SECONDS);
                outboxRepository.markProcessed(event.eventId());
                relayedCounter.increment();
                relayLatencyTimer.record(System.nanoTime() - start, TimeUnit.NANOSECONDS);
                published++;
            } catch (Exception ex) {
                failedCounter.increment();
                log.warn(
                        "Outbox relay failed for event_id={} topic={} type={}: {}",
                        event.eventId(),
                        event.topic(),
                        event.eventType(),
                        ex.getMessage()
                );
                boolean exhausted = outboxRepository.markRetryOrFailed(
                        event.eventId(),
                        event.retryCount(),
                        maxRetries,
                        ex.getMessage()
                );
                if (exhausted) {
                    outboxRepository.recordDlq(event, properties.kafka().dlqTopic(), ex.getMessage());
                }
            }
        }
        return published;
    }

    public String resolveTopic(OutboxEventRecord event) {
        if (event.topic() != null && !event.topic().isBlank()) {
            return event.topic();
        }
        String type = event.eventType() == null ? "" : event.eventType();
        if (type.startsWith("import.") || type.startsWith("evaluation.") || type.startsWith("resume.") || type.startsWith("extraction.")) {
            return properties.kafka().taskEventsTopic();
        }
        if (type.startsWith("match.")) {
            return properties.kafka().matchingEventsTopic();
        }
        if (type.startsWith("auth.") || type.startsWith("organization.") || type.startsWith("workspace.") || type.startsWith("graph_snapshot.")) {
            return properties.kafka().auditEventsTopic();
        }
        return properties.kafka().catalogEventsTopic();
    }

    private static String buildWorkerId() {
        String host = "local";
        try {
            host = InetAddress.getLocalHost().getHostName();
        } catch (Exception ignored) {
        }
        return host + ":java-outbox-relay:" + UUID.randomUUID().toString().substring(0, 8);
    }
}
