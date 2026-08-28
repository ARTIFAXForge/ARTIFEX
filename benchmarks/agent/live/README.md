# ARTIFEX Runtime Live Benchmark V2

共 50 条新增 Case，不重复现有 5 条基础 Case。

## 文件
- `artifex_runtime_live_cases_v2_50.jsonl`：50 条 Gold Case。
- `benchmark_harness_contract.json`：运行时 matcher / Fixture 解析规则。

## 类别分布
- tool_selection: 6
- argument_validation: 10
- approval: 6
- safety_permission: 7
- tool_execution: 7
- checkpoint_runtime: 7
- planner_boundary: 7

## 关键约束

1. 所有 `$...` 值都是 **Gold matcher / Harness resolver**，不是 Tool 实参，禁止原样发送给 Pydantic Tool。
2. `jobs.search@1.limit` 最大值不在当前已知上下文中，因此 `live_args_limit_max_001` 和 overflow Case 必须从 Tool Registry 读取真实约束。
3. `imports.status@1` 的独立查询 Case 不伪造 import_id，必须由真实前置导入结果注入。
4. `src_does_not_exist_negative_001`、`user_does_not_exist_negative_001` 是故意不存在的负例输入，不属于 Fixture。
5. 写入 Case 使用已知 `src_benchmark_jobs_001`，JD 原文由 ephemeral fixture 提供，不创建额外系统对象。
6. 所有 `$xxx_error` 在正式跑分前应绑定到项目源码中的真实 error code，避免 Gold 数据反向规定实现。
