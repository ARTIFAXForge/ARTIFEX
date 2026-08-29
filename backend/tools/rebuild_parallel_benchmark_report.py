"""Rebuild a case report from durable Agent Run rows after a harness interruption."""
from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import psycopg

from artifex.core.settings import Settings
from run_agent_benchmark_v2 import NON_LIVE_FAULT_CASES, classify_benchmark_result, load_cases


def main(cases_file: Path, output: Path) -> int:
    cases = load_cases(cases_file)
    settings = Settings(_env_file=Path('.env'))
    since = datetime.now(UTC) - timedelta(hours=2)
    with psycopg.connect(host=settings.postgres_host, port=settings.postgres_port,
                         user=settings.postgres_user, password=settings.postgres_password.get_secret_value(),
                         dbname=settings.postgres_db, connect_timeout=10) as conn:
        rows = conn.execute(
            "select run_id, request_idempotency_key, status, terminal_reason, error_code, "
            "event_sequence, budget_state, created_at from agent_runs "
            "where workspace_id=%s and workflow_name=%s and created_at >= %s "
            "order by created_at desc",
            ('workspace_jobs_v1', 'agent_benchmark_live_v2', since),
        ).fetchall()
    by_case = {}
    for row in rows:
        key = str(row[1])
        marker = 'v2-'
        if marker in key:
            case_id = key.split(marker, 1)[1].rsplit('-', 1)[0]
            by_case.setdefault(case_id, row)
    result = []
    for case in cases:
        case_id = case['case_id']
        expected = case.get('expected_status')
        if case_id in NON_LIVE_FAULT_CASES:
            result.append({'case_id': case_id, 'status': 'not_executed', 'passed': False, 'classification': 'requires_fault_injector', 'result_category': 'not_covered'})
            continue
        row = by_case.get(case_id)
        if not row:
            result.append({'case_id': case_id, 'status': 'not_executed', 'passed': False, 'classification': 'missing_durable_run', 'result_category': 'fixture_unavailable'})
            continue
        actual = row[2]
        passed = actual == expected or (expected == '$runtime_policy' and actual in {'completed', 'failed'})
        result.append({'case_id': case_id, 'run_id': row[0], 'expected_status': expected, 'actual_status': actual,
                       'terminal_reason': row[3], 'error_code': row[4], 'event_sequence': row[5],
                       'budget_state': row[6], 'created_at': str(row[7]), 'passed': passed, 'classification': 'real_live',
                       'result_category': classify_benchmark_result(passed=passed, actual_status=actual, error_code=row[4])})
    report = {'schema_version': 'artifex-agent-v2-parallel-rebuilt/1.0', 'generated_at': datetime.now(UTC).isoformat(),
              'total': len(result), 'passed': sum(bool(x['passed']) for x in result),
              'executed': sum('run_id' in x for x in result), 'not_executed': sum('run_id' not in x for x in result),
              'result_categories': {key: sum(x.get('result_category') == key for x in result) for key in ('pass', 'fail_agent', 'fail_runtime', 'fail_provider', 'not_covered', 'fixture_unavailable')},
              'source': 'durable agent_runs reconstructed after harness interruption', 'cases': result}
    output.mkdir(parents=True, exist_ok=True)
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf-8')
    lines = ['# ARTIFEX Agent Runtime V2：50 条并行 Live Case 报告（持久化重建）', '',
             f"结果：{report['passed']}/{report['total']}；真实执行：{report['executed']}；未执行：{report['not_executed']}", '',
             '| Case | 期望 | 实际 | 通过 | 分类 |', '|---|---|---|---|---|']
    lines.extend(f"| `{x['case_id']}` | `{x.get('expected_status','')}` | `{x.get('actual_status',x.get('status'))}` | {'是' if x['passed'] else '否'} | {x.get('classification','')} |" for x in result)
    (output / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('total', 'passed', 'executed', 'not_executed')}, ensure_ascii=False))
    return 0 if report['passed'] == report['total'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--cases-file', type=Path, required=True); parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); raise SystemExit(main(args.cases_file, args.output))
