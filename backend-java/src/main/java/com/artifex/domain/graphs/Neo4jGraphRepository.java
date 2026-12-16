package com.artifex.domain.graphs;

import com.artifex.config.ArtifexProperties;
import org.neo4j.driver.Driver;
import org.neo4j.driver.Record;
import org.neo4j.driver.Result;
import org.neo4j.driver.Session;
import org.neo4j.driver.SessionConfig;
import org.neo4j.driver.Value;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.stereotype.Repository;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Executes ARTIFEX Cypher queries from database/neo4j/queries/ via neo4j-java-driver.
 * Supports both read queries (Phase 1) and transactional Outbox projection writes (Phase 2).
 */
@Repository
public class Neo4jGraphRepository {

    private static final Logger log = LoggerFactory.getLogger(Neo4jGraphRepository.class);

    private final ObjectProvider<Driver> driverProvider;
    private final ArtifexProperties properties;
    private final Map<String, String> cypherCache = new ConcurrentHashMap<>();

    public Neo4jGraphRepository(ObjectProvider<Driver> driverProvider, ArtifexProperties properties) {
        this.driverProvider = driverProvider;
        this.properties = properties;
    }

    public boolean isAvailable() {
        return properties.neo4j().enabled() && driverProvider.getIfAvailable() != null;
    }

    public Optional<Map<String, Object>> readJobGraph(String workspaceId, String jobId) {
        if (!isAvailable()) {
            return Optional.empty();
        }
        String jobCypher = loadCypher("read_job_graph.cypher", """
                MATCH (job:Job {workspace_id: $workspace_id, job_id: $job_id})
                OPTIONAL MATCH (job)-[:BELONGS_TO_FIELD]->(field:Field {workspace_id: $workspace_id})
                RETURN properties(job) AS job, properties(field) AS field
                """);
        String skillsCypher = loadCypher("read_job_skills.cypher", """
                MATCH (job:Job {workspace_id: $workspace_id, job_id: $job_id})
                      -[r:REQUIRES|PREFERS]->(skill:Skill {workspace_id: $workspace_id})
                RETURN type(r) AS rel_type, properties(r) AS rel, properties(skill) AS skill
                ORDER BY r.weight DESC, skill.name ASC
                """);

        try (Session session = openSession()) {
            return session.executeRead(tx -> {
                Result headerRes = tx.run(jobCypher, Map.of("workspace_id", workspaceId, "job_id", jobId));
                if (!headerRes.hasNext()) {
                    return Optional.empty();
                }
                Record rec = headerRes.next();
                Map<String, Object> job = toMap(rec.get("job"));
                Map<String, Object> field = toMap(rec.get("field"));

                List<Map<String, Object>> skills = tx.run(
                        skillsCypher,
                        Map.of("workspace_id", workspaceId, "job_id", jobId)
                ).list(r -> {
                    Map<String, Object> item = new LinkedHashMap<>();
                    item.put("rel_type", r.get("rel_type").asString("REQUIRES"));
                    item.put("relationship", toMap(r.get("rel")));
                    item.put("skill", toMap(r.get("skill")));
                    return item;
                });

                Map<String, Object> graph = new LinkedHashMap<>();
                graph.put("source", "neo4j");
                graph.put("job", job);
                graph.put("field", field);
                graph.put("skills", skills);
                return Optional.of(graph);
            });
        }
    }

    public Optional<Map<String, Object>> readFieldGraph(String workspaceId, String fieldCode) {
        if (!isAvailable()) {
            return Optional.empty();
        }
        String cypher = loadCypher("read_field_graph.cypher", """
                MATCH (field:Field {workspace_id: $workspace_id, code: $field})
                OPTIONAL MATCH (job:Job {workspace_id: $workspace_id})-[:BELONGS_TO_FIELD]->(field)
                RETURN properties(field) AS field, collect(properties(job)) AS jobs
                """);
        try (Session session = openSession()) {
            return session.executeRead(tx -> {
                Result res = tx.run(cypher, Map.of("workspace_id", workspaceId, "field", fieldCode));
                if (!res.hasNext()) {
                    return Optional.empty();
                }
                Record rec = res.next();
                Map<String, Object> out = new LinkedHashMap<>();
                out.put("source", "neo4j");
                out.put("field", toMap(rec.get("field")));
                out.put("jobs", rec.get("jobs").asList(Value::asMap));
                return Optional.of(out);
            });
        }
    }

    public int replaceJobProjectionsBatch(List<Map<String, Object>> jobsPayload) {
        if (!isAvailable() || jobsPayload.isEmpty()) {
            return 0;
        }
        String cypher = loadCypher("replace_job_projections_batch.cypher", """
                UNWIND $jobs AS job_data
                MERGE (job:Job {workspace_id: job_data.workspace_id, job_id: job_data.job_id})
                SET job.job_version_id = job_data.job_version_id,
                    job.version = job_data.version,
                    job.normalized_name = job_data.normalized_name,
                    job.name = job_data.name,
                    job.definition = job_data.definition,
                    job.field = job_data.field,
                    job.level = job_data.level,
                    job.status = job_data.status,
                    job.confidence = job_data.confidence,
                    job.projected_at = datetime()
                RETURN count(*) AS projected_job_count
                """);
        try (Session session = openSession()) {
            return session.executeWrite(tx -> {
                Result res = tx.run(cypher, Map.of("jobs", jobsPayload));
                return res.hasNext() ? res.next().get("projected_job_count").asInt(0) : 0;
            });
        }
    }

    public void deleteJobProjection(String workspaceId, String jobId, String jobVersionId) {
        if (!isAvailable()) {
            return;
        }
        String cypher = loadCypher("delete_job_projection.cypher", """
                MATCH (job:Job {workspace_id: $workspace_id, job_id: $job_id, job_version_id: $job_version_id})
                DETACH DELETE job
                """);
        try (Session session = openSession()) {
            session.executeWrite(tx -> {
                tx.run(cypher, Map.of(
                        "workspace_id", workspaceId,
                        "job_id", jobId,
                        "job_version_id", jobVersionId
                )).consume();
                return null;
            });
        }
    }

    public int deleteMergedSkills(String workspaceId, List<String> skillIds) {
        if (!isAvailable() || skillIds == null || skillIds.isEmpty()) {
            return 0;
        }
        String cypher = loadCypher("delete_merged_skills.cypher", """
                UNWIND $skill_ids AS skill_id
                MATCH (skill:Skill {workspace_id: $workspace_id, skill_id: skill_id})
                WHERE NOT EXISTS { MATCH (:Job {workspace_id: $workspace_id})-[:REQUIRES|PREFERS]->(skill) }
                DETACH DELETE skill
                RETURN count(*) AS deleted_skill_count
                """);
        try (Session session = openSession()) {
            return session.executeWrite(tx -> {
                Result res = tx.run(cypher, Map.of("workspace_id", workspaceId, "skill_ids", skillIds));
                return res.hasNext() ? res.next().get("deleted_skill_count").asInt(0) : 0;
            });
        }
    }

    private Session openSession() {
        Driver driver = driverProvider.getObject();
        return driver.session(SessionConfig.forDatabase(properties.neo4j().database()));
    }

    private String loadCypher(String filename, String fallback) {
        return cypherCache.computeIfAbsent(filename, name -> {
            Path path = Path.of(properties.neo4j().cypherDir(), name);
            if (Files.isRegularFile(path)) {
                try {
                    return Files.readString(path);
                } catch (IOException ex) {
                    log.warn("Failed reading Cypher file {}, using built-in fallback: {}", path, ex.getMessage());
                }
            }
            return fallback;
        });
    }

    private static Map<String, Object> toMap(Value value) {
        if (value == null || value.isNull()) {
            return Map.of();
        }
        return value.asMap();
    }
}
