package com.artifex.common.cache;

public final class CacheKeys {

    private CacheKeys() {}

    public static String jobDetail(String workspaceId, String jobId, int version) {
        return "artifex:" + workspaceId + ":job:" + jobId + ":v" + version;
    }

    public static String jobLatest(String workspaceId, String jobId) {
        return "artifex:" + workspaceId + ":job:" + jobId + ":latest";
    }

    public static String jobVersions(String workspaceId, String jobId) {
        return "artifex:" + workspaceId + ":job:" + jobId + ":versions";
    }

    public static String jobGraph(String workspaceId, String jobId) {
        return "artifex:" + workspaceId + ":graph:job:" + jobId;
    }

    public static String fieldGraph(String workspaceId, String fieldCode) {
        return "artifex:" + workspaceId + ":graph:field:" + fieldCode;
    }

    public static String dashboardGraph(String workspaceId, String queryHash) {
        return "artifex:" + workspaceId + ":graph:dashboard:" + queryHash;
    }

    public static String dashboardSummary(String workspaceId) {
        return "artifex:" + workspaceId + ":dashboard:summary";
    }

    public static String dashboardQuality(String workspaceId, String queryHash) {
        return "artifex:" + workspaceId + ":dashboard:quality:" + queryHash;
    }

    public static String panoramaOverview(String workspaceId, String queryHash) {
        return "artifex:" + workspaceId + ":panorama:overview:" + queryHash;
    }

    public static String session(String tokenHash) {
        return "artifex:auth:session:" + tokenHash;
    }

    public static String matchResult(String workspaceId, String resumeHash, String jobVersionId) {
        return "artifex:" + workspaceId + ":match:" + resumeHash + ":" + jobVersionId;
    }

    public static String jobBloomFilter(String workspaceId) {
        return "artifex:" + workspaceId + ":bloom:jobs";
    }

    public static String skillBloomFilter(String workspaceId) {
        return "artifex:" + workspaceId + ":bloom:skills";
    }

    public static String evalIdempotency(String workspaceId, String key) {
        return "artifex:" + workspaceId + ":eval:idem:" + key;
    }

    public static String evalGlobalSemaphore() {
        return "artifex:eval:semaphore:global";
    }

    public static String evalWorkspaceSemaphore(String workspaceId) {
        return "artifex:" + workspaceId + ":eval:semaphore";
    }

    public static String importCancelChannel() {
        return "artifex:imports:cancel";
    }
}
