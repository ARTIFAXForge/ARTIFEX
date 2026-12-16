// Scenario A (Hot Read): Job Detail + Capability Graph under 200 VUs for 2m
// Run:
//   k6 run -e BASE_URL=http://127.0.0.1:8000 benchmarks/java-migration/scenario_a_hot_read.js
//   k6 run -e BASE_URL=http://127.0.0.1:8081 benchmarks/java-migration/scenario_a_hot_read.js

import http from 'k6/http';
import { check } from 'k6';

export const options = {
  vus: Number(__ENV.VUS || 200),
  duration: __ENV.DURATION || '2m',
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<200', 'p(99)<500'],
  },
};

const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:8081';
const WORKSPACE_ID = __ENV.WORKSPACE_ID || 'ws_bench';

const HOT_JOB_IDS = Array.from({ length: 20 }, (_, i) =>
  `job_bench_${String(i + 1).padStart(4, '0')}`
);

export default function () {
  const jobId = HOT_JOB_IDS[Math.floor(Math.random() * HOT_JOB_IDS.length)];
  const headers = { 'X-Workspace-ID': WORKSPACE_ID };

  const detailRes = http.get(`${BASE_URL}/api/v1/jobs/${jobId}`, { headers });
  check(detailRes, {
    'job detail 200': (r) => r.status === 200,
    'job detail success': (r) => r.json('success') === true,
  });

  const graphRes = http.get(`${BASE_URL}/api/v1/graphs/jobs/${jobId}`, { headers });
  check(graphRes, {
    'job graph 200': (r) => r.status === 200,
    'job graph success': (r) => r.json('success') === true,
  });
}
