// Scenario C (Concurrency & Idempotency): 50 concurrent evaluation submissions
// Run:
//   k6 run -e BASE_URL=http://127.0.0.1:8081 benchmarks/java-migration/scenario_c_concurrency_rate_limit.js

import http from 'k6/http';
import { check } from 'k6';

export const options = {
  scenarios: {
    burst_eval_submissions: {
      executor: 'per-vu-iterations',
      vus: 50,
      iterations: 1,
      maxDuration: '30s',
    },
  },
};

const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:8081';
const WORKSPACE_ID = __ENV.WORKSPACE_ID || 'ws_bench';

export default function () {
  const payload = JSON.stringify({
    dataset_id: 'ds_bench_001',
    evaluation_type: 'jd_parsing',
    model_version: 'bench-model-v1',
    notes: `k6-vu-${__VU}`,
  });

  const res = http.post(`${BASE_URL}/api/v1/evaluation/runs`, payload, {
    headers: {
      'Content-Type': 'application/json',
      'X-Workspace-ID': WORKSPACE_ID,
      'Idempotency-Key': `k6-burst-${__VU}`,
    },
  });

  check(res, {
    'accepted or rate-limited': (r) => r.status === 202 || r.status === 429,
  });
}
