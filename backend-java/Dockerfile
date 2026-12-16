FROM maven:3.9.9-eclipse-temurin-21-alpine AS builder
WORKDIR /build

COPY backend-java/pom.xml ./pom.xml
RUN mvn -B -q dependency:go-offline

COPY backend-java/src ./src
RUN mvn -B -q clean package -DskipTests

FROM eclipse-temurin:21-jre-alpine
WORKDIR /opt/artifex

RUN apk add --no-cache curl \
    && addgroup -S artifex \
    && adduser -S artifex -G artifex

COPY --from=builder /build/target/artifex-backend-java-*.jar /opt/artifex/app.jar
COPY database/neo4j/queries /opt/artifex/cypher

RUN chown -R artifex:artifex /opt/artifex
USER artifex

ENV JAVA_OPTS="-XX:+UseG1GC -XX:MaxGCPauseMillis=100 -XX:+UseStringDeduplication -Xlog:gc*:stdout:time,uptime,level,tags"
EXPOSE 8081

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=6 \
    CMD curl -fsS http://127.0.0.1:8081/api/v1/health/java || exit 1

ENTRYPOINT ["sh", "-c", "exec java $JAVA_OPTS -jar /opt/artifex/app.jar"]
