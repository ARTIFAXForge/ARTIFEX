# Live Benchmark Fixture 说明

`fixture-manifest.json` 与 `backend/tools/seed_agent_benchmark_fixtures.py` 描述同一套 V2.1 基础现场。Manifest 只声明对象，不会自动连接数据库。

## 必须准备的对象

1. 独立的 PostgreSQL 测试数据库和当前 ARTIFEX Schema。
2. `workspace_jobs_v1` 及 `org_agent_benchmark_v1`。
3. Owner、Reviewer、Analyst 三个固定测试用户及对应 Workspace Membership。
4. `src_benchmark_jobs_001`、两条已发布岗位、两个已发布技能和两个职业领域。
5. 无 PII 的 `resume_benchmark_ready_001`、成功解析版本
   `parse_benchmark_ready_001`，以及指向 `skill_benchmark_python` 的确定性技能记录。

静态简历只用于让 `matching.create_match@1` 在正式 Action 提议前完成真实的
资源绑定；它不需要外部模型调用，也不代表真实候选人。Agent Session、Run、Action、
Decision、Receipt 与 Checkpoint 不属于静态 Fixture；只能由真实 Control Plane、
Runtime 和专用 Driver 在具体 batch 中创建，禁止手工伪造。

## 准备命令

只允许在确认过的隔离测试数据库执行：

```bash
cd backend
python tools/seed_agent_benchmark_fixtures.py --env-file .env
```

正式 Runner 会在创建 manifest 和 Durable Run 前执行只读基础 Fixture 校验；缺失或角色不一致时直接停止，不把环境缺陷计为 Agent 失败。

## 安全边界

- Fixture 地址使用 `.local`/`.invalid`，不发送邮件，也不包含密码、API Key、Cookie 或连接串。
- 不要对共享、远程或生产数据库执行 seed。
- 批准写入的 Case 还要求 `database.isolated` 和明确 cleanup capability；普通 runner 会把它们标记为 `not_covered`。
