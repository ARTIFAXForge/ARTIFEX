package com.artifex.cdc;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.kafka.support.Acknowledgment;
import org.springframework.stereotype.Component;

/**
 * Kafka Consumer for Alibaba Canal FlatMessage binlog stream (artifex.canal.binlog).
 *
 * Uses MANUAL_IMMEDIATE acknowledgment: Kafka offsets are committed only after
 * IncrementalAggregationService commits both the incremental aggregation deltas
 * and the cdc_consumed_events / cdc_consumer_checkpoints rows inside MySQL.
 */
@Component
public class CanalKafkaCdcConsumer {

    private static final Logger log = LoggerFactory.getLogger(CanalKafkaCdcConsumer.class);

    private final IncrementalAggregationService aggregationService;
    private final ObjectMapper objectMapper;

    public CanalKafkaCdcConsumer(
            IncrementalAggregationService aggregationService,
            ObjectMapper objectMapper
    ) {
        this.aggregationService = aggregationService;
        this.objectMapper = objectMapper;
    }

    @KafkaListener(
            topics = "${artifex.kafka.binlog-topic:artifex.canal.binlog}",
            groupId = "${artifex.kafka.consumer-group:artifex-cdc-aggregator}",
            autoStartup = "${artifex.kafka.enabled:false}"
    )
    public void onBinlogRecord(ConsumerRecord<String, String> record, Acknowledgment ack) throws Exception {
        CanalBinlogMessage message = objectMapper.readValue(record.value(), CanalBinlogMessage.class);
        IncrementalAggregationService.ProcessResult result = aggregationService.processMessage(
                message,
                record.topic(),
                record.partition(),
                record.offset()
        );
        ack.acknowledge();
        if (result.appliedRows() > 0) {
            log.debug(
                    "Canal CDC applied {} rows (skipped {} dupes) table={} op={} topic={} partition={} offset={}",
                    result.appliedRows(),
                    result.skippedDuplicates(),
                    message.table(),
                    message.normalizedType(),
                    record.topic(),
                    record.partition(),
                    record.offset()
            );
        }
    }
}
