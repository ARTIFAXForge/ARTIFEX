# Live Benchmark Fixture 说明

`fixture-manifest.json` 是安全的声明式测试现场，不会自动连接或写入数据库。

## 必须准备的对象

1. 独立的 PostgreSQL 测试数据库和 ARTIFEX Schema。
2. `workspace_jobs_v1` 工作区及对应组织。
3. 三类测试用户：管理员、可运行 Agent 的分析员、只读用户。
4. `src_benchmark_jobs_001` 数据源和两条已发布岗位数据。
5. `run_checkpoint_pending_import_001` 待审批 Run。
6. 通过真实 `DurableAgentGraphRunner` 创建的 Checkpoint，禁止手工伪造二进制 Checkpoint 或哈希链。

## 权限用途

- `user_agent_benchmark_owner`：Approval 通过分支。
- `user_agent_benchmark_runner`：真实只读 Tool 和普通 Agent Run。
- `user_agent_benchmark_readonly`：Safety Deny 分支。

## 安全边界

- 所有邮箱使用 `.invalid` 域名，不会发送邮件。
- 文件不包含密码、API Key、Cookie、连接串或真实个人信息。
- 不要对当前 `.env` 指向的远程库直接执行 Fixture 写入，除非已确认该库是隔离测试库并获得明确授权。
- Fixture 写入应使用项目现有 Service/Repository 或专用一次性 seed 命令，并在写入前检查 Workspace、用户和 Data Source 是否已存在。
