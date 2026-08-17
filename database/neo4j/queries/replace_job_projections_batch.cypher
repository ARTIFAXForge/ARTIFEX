UNWIND $jobs AS job_data
MERGE (job:Job {
    workspace_id: job_data.workspace_id,
    job_id: job_data.job_id
})
WITH job, job_data
WHERE coalesce(job.projection_revision, 0)
      <= coalesce(job_data.projection_revision, job_data.version, 0)
SET job.job_version_id = job_data.job_version_id,
    job.version = job_data.version,
    job.normalized_name = job_data.normalized_name,
    job.name = job_data.name,
    job.definition = job_data.definition,
    job.field = job_data.field,
    job.level = job_data.level,
    job.status = job_data.status,
    job.confidence = job_data.confidence,
    job.published_at = job_data.published_at,
    job.projection_revision = coalesce(
        job_data.projection_revision,
        job_data.version,
        0
    ),
    job.projected_at = datetime()
WITH job, job_data
CALL (job) {
    MATCH (job)-[:SUPPORTED_BY]->(old_evidence:Evidence)
    RETURN collect(DISTINCT old_evidence.evidence_id) AS old_evidence_ids
}
CALL (job) {
    MATCH (job)-[:BELONGS_TO_FIELD]->(old_field:Field)
    RETURN collect(DISTINCT old_field.code) AS old_field_codes
}
CALL (old_evidence_ids) {
    UNWIND old_evidence_ids AS old_evidence_id
    MATCH (:Evidence {evidence_id: old_evidence_id})
          -[:FROM_SOURCE]->(old_source:Source)
    RETURN collect(DISTINCT old_source.source_id) AS old_source_ids
}
CALL (job) {
    MATCH (job)-[old_relationship:REQUIRES|PREFERS|SUPPORTED_BY|BELONGS_TO_FIELD]->()
    DELETE old_relationship
    RETURN count(*) AS removed_relationship_count
}
MERGE (field:Field {
    workspace_id: job_data.workspace_id,
    code: job_data.field
})
MERGE (job)-[field_relationship:BELONGS_TO_FIELD]->(field)
SET field_relationship.job_version_id = job_data.job_version_id
WITH job,
     job_data,
     old_evidence_ids,
     old_field_codes,
     old_source_ids,
     removed_relationship_count
CALL (job, job_data) {
    UNWIND job_data.skills AS skill_data
    MERGE (skill:Skill {
        workspace_id: job_data.workspace_id,
        skill_id: skill_data.skill_id
    })
    SET skill.name = skill_data.name,
        skill.normalized_name = skill_data.normalized_name,
        skill.category = skill_data.category,
        skill.description = skill_data.description,
        skill.status = skill_data.status,
        skill.projected_at = datetime()
    FOREACH (_ IN CASE skill_data.requirement_type
        WHEN 'required' THEN [1] ELSE [] END |
        MERGE (job)-[required:REQUIRES {edge_id: skill_data.edge_id}]->(skill)
        SET required.job_version_id = job_data.job_version_id,
            required.weight = skill_data.weight,
            required.confidence = skill_data.confidence,
            required.evidence_ids = skill_data.evidence_ids
    )
    FOREACH (_ IN CASE skill_data.requirement_type
        WHEN 'preferred' THEN [1] ELSE [] END |
        MERGE (job)-[preferred:PREFERS {edge_id: skill_data.edge_id}]->(skill)
        SET preferred.job_version_id = job_data.job_version_id,
            preferred.weight = skill_data.weight,
            preferred.confidence = skill_data.confidence,
            preferred.evidence_ids = skill_data.evidence_ids
    )
    RETURN count(*) AS projected_skill_count
}
CALL (job, job_data) {
    UNWIND job_data.skills AS skill_data
    UNWIND skill_data.evidences AS evidence_data
    MERGE (evidence:Evidence {
        workspace_id: job_data.workspace_id,
        evidence_id: evidence_data.evidence_id
    })
    SET evidence.segment_id = evidence_data.segment_id,
        evidence.text_span = evidence_data.text_span,
        evidence.source_text = evidence_data.source_text,
        evidence.source_order = evidence_data.source_order,
        evidence.confidence = evidence_data.confidence,
        evidence.extractor_version = evidence_data.extractor_version,
        evidence.projected_at = datetime()
    MERGE (source:Source {
        workspace_id: job_data.workspace_id,
        source_id: evidence_data.source.source_id
    })
    SET source.name = evidence_data.source.name,
        source.source_type = evidence_data.source.source_type,
        source.trust_level = evidence_data.source.trust_level,
        source.status = evidence_data.source.status,
        source.projected_at = datetime()
    MERGE (job)-[support:SUPPORTED_BY {
        edge_id: skill_data.edge_id + ':' + evidence_data.evidence_id
    }]->(evidence)
    SET support.job_version_id = job_data.job_version_id,
        support.job_version_skill_id = skill_data.edge_id,
        support.skill_id = skill_data.skill_id,
        support.confidence = evidence_data.confidence
    MERGE (evidence)-[origin:FROM_SOURCE {
        raw_posting_id: evidence_data.source.raw_posting_id
    }]->(source)
    SET origin.external_id = evidence_data.source.external_id,
        origin.source_url = evidence_data.source.source_url
    RETURN count(*) AS projected_evidence_count
}
CALL (old_evidence_ids, job_data) {
    UNWIND old_evidence_ids AS old_evidence_id
    MATCH (old_evidence:Evidence {
        workspace_id: job_data.workspace_id,
        evidence_id: old_evidence_id
    })
    WHERE NOT EXISTS {
        MATCH (:Job)-[:SUPPORTED_BY]->(old_evidence)
    }
    DETACH DELETE old_evidence
    RETURN count(*) AS removed_evidence_count
}
CALL (old_field_codes, job_data) {
    UNWIND old_field_codes AS old_field_code
    MATCH (old_field:Field {
        workspace_id: job_data.workspace_id,
        code: old_field_code
    })
    WHERE NOT (old_field)--()
    DELETE old_field
    RETURN count(*) AS removed_field_count
}
CALL (old_source_ids, job_data) {
    UNWIND old_source_ids AS old_source_id
    MATCH (old_source:Source {
        workspace_id: job_data.workspace_id,
        source_id: old_source_id
    })
    WHERE NOT (old_source)--()
    DELETE old_source
    RETURN count(*) AS removed_source_count
}
RETURN count(*) AS projected_job_count
