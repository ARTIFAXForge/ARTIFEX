# ARTIFEX Agent Runtime：8 条严格 Live Benchmark 报告

批次：`checkpoint-v2-retest-20260830-local2`；数据集：`d53cefe69d0e10b12f4ad2b4603312ac4a94a1d4fd4a9b94548c6169cf11de1f`；代码：`c6ee8f09f5e69c2f42667080985a697033f14d1d`（dirty=True）。

覆盖 8/8；通过 8/8；覆盖内通过率：1.0。

| Case | 类别 | 实际状态 | 分数 | 通过 | 分类 | 失败原因 |
|---|---|---|---:|---|---|---|
| `holdout_checkpoint_after_tool_001` | checkpoint_runtime | `paused` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_waiting_decision_001` | checkpoint_runtime | `waiting_decision` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_resume_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_worker_restart_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_lease_expire_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_duplicate_wakeup_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_cancel_restore_001` | checkpoint_runtime | `cancelled` | 1.000 | 是 | pass | - |
| `holdout_checkpoint_stale_worker_001` | checkpoint_runtime | `completed` | 1.000 | 是 | pass | - |
