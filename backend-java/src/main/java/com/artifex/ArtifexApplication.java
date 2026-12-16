package com.artifex;

import com.artifex.config.ArtifexProperties;
import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.scheduling.annotation.EnableScheduling;

@SpringBootApplication
@EnableScheduling
@EnableConfigurationProperties(ArtifexProperties.class)
@MapperScan("com.artifex.domain")
public class ArtifexApplication {

    public static void main(String[] args) {
        SpringApplication.run(ArtifexApplication.class, args);
    }
}
