package com.artifex.config;

import com.artifex.outbox.OutboxEventRecord;
import com.artifex.outbox.OutboxRepository;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.kafka.common.TopicPartition;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.kafka.config.ConcurrentKafkaListenerContainerFactory;
import org.springframework.kafka.core.ConsumerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.listener.ContainerProperties;
import org.springframework.kafka.listener.DeadLetterPublishingRecoverer;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.kafka.support.ExponentialBackOffWithMaxRetries;

import java.time.Instant;
import java.util.Map;
import java.util.UUID;

@Configuration
@ConditionalOnProperty(prefix = "artifex.kafka", name = "enabled", havingValue = "true")
public class KafkaConfig {

    private static final Logger log = LoggerFactory.getLogger(KafkaConfig.class);

    @Bean
    public DefaultErrorHandler kafkaErrorHandler(
            KafkaTemplate<String, String> kafkaTemplate,
            ArtifexProperties properties,
            OutboxRepository outboxRepository,
            ObjectMapper objectMapper
    ) {
        DeadLetterPublishingRecoverer recoverer = new DeadLetterPublishingRecoverer(
                kafkaTemplate,
                (record, ex) -> {
                    String dlqTopic = properties.kafka().dlqTopic();
                    String rawValue = record.value() == null ? "{}" : record.value().toString();
                    String key = record.key() == null ? "unknown" : record.key().toString();
                    log.error(
                            "Kafka record exhausted retries, routing to unified DLQ {}: sourceTopic={}, key={}, offset={}, error={}",
                            dlqTopic,
                            record.topic(),
                            key,
                            record.offset(),
                            ex.getMessage()
                    );
                    OutboxEventRecord fallback = parseOrFallback(objectMapper, record.topic(), key, rawValue);
                    outboxRepository.recordDlq(fallback, dlqTopic, ex.getMessage());
                    return new TopicPartition(dlqTopic, record.partition());
                }
        );

        int maxRetries = Math.max(1, properties.kafka().maxRetries());
        ExponentialBackOffWithMaxRetries backOff = new ExponentialBackOffWithMaxRetries(maxRetries);
        backOff.setInitialInterval(1_000L);
        backOff.setMultiplier(2.0);
        backOff.setMaxInterval(10_000L);

        DefaultErrorHandler errorHandler = new DefaultErrorHandler(recoverer, backOff);
        errorHandler.addNotRetryableExceptions(IllegalArgumentException.class);
        return errorHandler;
    }

    @Bean
    public ConcurrentKafkaListenerContainerFactory<String, String> kafkaListenerContainerFactory(
            ConsumerFactory<String, String> consumerFactory,
            DefaultErrorHandler kafkaErrorHandler
    ) {
        ConcurrentKafkaListenerContainerFactory<String, String> factory =
                new ConcurrentKafkaListenerContainerFactory<>();
        factory.setConsumerFactory(consumerFactory);
        factory.setCommonErrorHandler(kafkaErrorHandler);
        factory.getContainerProperties().setAckMode(ContainerProperties.AckMode.MANUAL_IMMEDIATE);
        return factory;
    }

    private static OutboxEventRecord parseOrFallback(
            ObjectMapper objectMapper,
            String sourceTopic,
            String key,
            String rawValue
    ) {
        try {
            OutboxEventRecord parsed = objectMapper.readValue(rawValue, OutboxEventRecord.class);
            if (parsed != null && parsed.eventId() != null) {
                return parsed;
            }
        } catch (Exception ignored) {
        }
        return new OutboxEventRecord(
                "evt_dlq_" + UUID.randomUUID().toString().substring(0, 8),
                "ws_default",
                sourceTopic,
                "unknown.event",
                "unknown",
                key,
                Map.of("raw", rawValue),
                0,
                Instant.now()
        );
    }
}
