package com.artifex.config;

import org.redisson.Redisson;
import org.redisson.api.RedissonClient;
import org.redisson.config.Config;
import org.redisson.config.SingleServerConfig;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
@ConditionalOnProperty(prefix = "artifex.redis", name = "enabled", havingValue = "true")
public class RedisConfig {

    @Bean(destroyMethod = "shutdown")
    public RedissonClient redissonClient(ArtifexProperties properties) {
        Config config = new Config();
        SingleServerConfig single = config.useSingleServer()
                .setAddress("redis://" + properties.redis().host() + ":" + properties.redis().port())
                .setConnectionMinimumIdleSize(4)
                .setConnectionPoolSize(24)
                .setConnectTimeout(3000)
                .setTimeout(3000)
                .setRetryAttempts(2);
        if (properties.redis().password() != null && !properties.redis().password().isBlank()) {
            single.setPassword(properties.redis().password());
        }
        return Redisson.create(config);
    }
}
