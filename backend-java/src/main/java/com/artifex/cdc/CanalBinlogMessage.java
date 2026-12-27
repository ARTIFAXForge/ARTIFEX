package com.artifex.cdc;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;

/**
 * Alibaba Canal FlatMessage JSON payload emitted into Kafka from MySQL 8.4 ROW binlog.
 */
@JsonIgnoreProperties(ignoreUnknown = true)
public record CanalBinlogMessage(
        Long id,
        String database,
        String table,
        String type,
        Long es,
        Long ts,
        @JsonProperty("isDdl") Boolean isDdl,
        @JsonProperty("pkNames") List<String> pkNames,
        List<Map<String, Object>> data,
        List<Map<String, Object>> old,
        @JsonProperty("logfileName") String logfileName,
        @JsonProperty("logfileOffset") Long logfileOffset,
        String gtid
) {
    public boolean isDml() {
        if (Boolean.TRUE.equals(isDdl) || type == null) {
            return false;
        }
        return "INSERT".equalsIgnoreCase(type)
                || "UPDATE".equalsIgnoreCase(type)
                || "DELETE".equalsIgnoreCase(type);
    }

    public String normalizedType() {
        return type == null ? "UNKNOWN" : type.toUpperCase();
    }

    /**
     * Deterministic idempotency key derived from binlog coordinates (or Canal batch id + PK),
     * ensuring redeliveries across restarts or DLQ replays deduplicate strictly.
     */
    public String deriveEventId(int rowIndex, Map<String, Object> row) {
        String pk = extractPrimaryKey(row);
        String coord;
        if (logfileName != null && !logfileName.isBlank() && logfileOffset != null) {
            coord = logfileName + ":" + logfileOffset;
        } else if (gtid != null && !gtid.isBlank()) {
            coord = gtid;
        } else {
            coord = "id=" + (id == null ? 0L : id) + ":es=" + (es == null ? 0L : es);
        }
        String raw = String.join("|",
                database == null ? "artifex" : database,
                table == null ? "unknown" : table,
                normalizedType(),
                coord,
                pk,
                String.valueOf(rowIndex)
        );
        if (raw.length() <= 140) {
            return "cdc:" + raw;
        }
        return "cdc:" + table + ":" + sha256Short(raw);
    }

    public String extractPrimaryKey(Map<String, Object> row) {
        if (row == null || row.isEmpty()) {
            return "unknown";
        }
        if (pkNames != null && !pkNames.isEmpty()) {
            StringBuilder sb = new StringBuilder();
            for (String pkName : pkNames) {
                Object val = row.get(pkName);
                if (val != null) {
                    if (!sb.isEmpty()) sb.append(":");
                    sb.append(val);
                }
            }
            if (!sb.isEmpty()) {
                return sb.toString();
            }
        }
        for (String fallback : List.of("job_id", "job_version_skill_id", "job_version_id", "skill_id", "code", "task_id", "evidence_id")) {
            Object val = row.get(fallback);
            if (val != null && !val.toString().isBlank()) {
                return val.toString();
            }
        }
        return "row";
    }

    public String extractWorkspaceId(Map<String, Object> row) {
        if (row != null) {
            Object ws = row.get("workspace_id");
            if (ws != null && !ws.toString().isBlank()) {
                return ws.toString();
            }
        }
        return "ws_default";
    }

    private static String sha256Short(String input) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] hash = md.digest(input.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(hash).substring(0, 32);
        } catch (Exception ex) {
            return String.valueOf(input.hashCode());
        }
    }
}
