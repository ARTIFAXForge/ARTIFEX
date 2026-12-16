package com.artifex.config;

import org.neo4j.driver.AuthTokens;
import org.neo4j.driver.Config;
import org.neo4j.driver.Driver;
import org.neo4j.driver.GraphDatabase;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import java.util.concurrent.TimeUnit;

@Configuration
@ConditionalOnProperty(prefix = "artifex.neo4j", name = "enabled", havingValue = "true")
public class Neo4jConfig {

    @Bean(destroyMethod = "close")
    public Driver neo4jDriver(ArtifexProperties properties) {
        Config config = Config.builder()
                .withMaxConnectionPoolSize(30)
                .withConnectionAcquisitionTimeout(10, TimeUnit.SECONDS)
                .withConnectionTimeout(5, TimeUnit.SECONDS)
                .build();
        return GraphDatabase.driver(
                properties.neo4j().uri(),
                AuthTokens.basic(properties.neo4j().username(), properties.neo4j().password()),
                config
        );
    }
}
