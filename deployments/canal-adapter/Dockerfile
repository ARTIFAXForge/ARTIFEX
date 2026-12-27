# Build the ARTIFEX Kafka output adapter plugin for Canal Adapter 1.1.8.
# Upstream Canal Adapter 1.1.8 has no Kafka output plugin; this image adds a
# small OuterAdapter JAR under /home/admin/canal-adapter/plugin so CDC remains
# MySQL -> Canal Server (TCP) -> Canal Adapter -> Kafka.
FROM maven:3.9-eclipse-temurin-11 AS plugin-build
WORKDIR /build
COPY deployments/canal-adapter/kafka-plugin/pom.xml pom.xml
COPY deployments/canal-adapter/kafka-plugin/src src
RUN mvn -q -DskipTests package

FROM canal/canal-adapter:v1.1.8
COPY --from=plugin-build /build/target/artifex-canal-kafka-adapter.jar /home/admin/canal-adapter/plugin/artifex-canal-kafka-adapter.jar
