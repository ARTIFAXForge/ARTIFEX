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
 * Transactional Outbox Relay:
 * - Claims pending outbox_events via FOR UPDATE SKIP LOCKED.
 * - Publishes to Kafka with Key = aggregate_id to guarantee per-entity ordering.
 * - Marks outbox_events.status = 'processed' only after Broker ACK.
 */
@Component
public class OutboxRelayScheduler {

    private static final Logger log = LoggerFactory.getLogger(OutboxRelayScheduler.class);
    private static final int MAX_RELAY_RETRIES = 5;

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
        List<OutboxEventRecord> batch = outboxRepository.claimPendingBatch(
                workerId,
                properties.outbox().batchSize(),
                properties.outbox().leaseSeconds()
        );
        if (batch.isEmpty()) {
            return 0;
        }

        int published = 0;
        for (OutboxEventRecord event : batch) {
            long start = System.nanoTime();
            try {
                String topic = resolveTopic(event.eventType());
                String key = event.aggregateId();
                String value = objectMapper.writeValueAsString(event);
                kafkaTemplate.send(topic, key, value).get(10, TimeUnit.SECONDS);
                outboxRepository.markProcessed(event.eventId());
                relayedCounter.increment();
                relayLatencyTimer.record(System.nanoTime() - start, TimeUnit.NANOSECONDS);
                published++;
            } catch (Exception ex) {
                failedCounter.increment();
                log.warn("Outbox relay failed for event_id={} type={}: {}", event.eventId(), event.eventType(), ex.getMessage());
                outboxRepository.markRetryOrFailed(event.eventId(), event.retryCount(), MAX_RELAY_RETRIES, ex.getMessage());
            }
        }
        return published;
    }

    public String resolveTopic(String eventType) {
        if (eventType != null && eventType.contains(".retrieval.")) {
            return properties.kafka().retrievalEventsTopic();
        }
        return properties.kafka().graphEventsTopic();
    }

    private static String buildWorkerId() {
        String host = "local";
        try {
            host = InetAddress.getLocalHost().getHostName();
        } catch (Exception ignored) {
        }
        return host + ":java-relay:" + UUID.randomUUID().toString().substring(0, 8);
    }
}
