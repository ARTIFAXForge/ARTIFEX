# ARTIFEX 前端—远端后端只读核对报告

> 历史审计边界：本文只保留 2026-08-17 的分支、远端服务与 OpenAPI 快照。
> 其中 62/71 paths、75/83 operations、P1/P2 清单和“最新远端”都不是
> 2026-08-28 现状，不得用于当前完成度评分。现行业务口径见
> `docs/evaluation/current-implementation-status.md`，静态 OpenAPI 现为 133 paths / 152 operations；
> 当前 checkout 实例化的 FastAPI 运行时也是 133/152，目标部署仍需重新验证。

审计日期：2026-08-17
审计范围：当前本地工作区前端 + 刚刷新得到的 origin/main 后端源码与运行时 OpenAPI
机器版报告当时记为 `FRONTEND_BACKEND_AUDIT_2026-08-17.json`，但该 JSON 未随当前仓库保留，
不得将本 Markdown 冒充为可机器复算的完整产物。

## 结论

没有发现 P0。当前最应该先处理的是两个 P1：

1. 本地 Vite WebSocket 代理没有保留原始 Host，远端 Agent 事件流的 Origin/Host 校验会让开发联调连接失败。
2. 前端只按角色判断 agent.run，忽略后端已经支持的 reviewer_can_run_agent=true 工作区开关，合法审核员会看不到 Agent。

另外有 7 项 P2：Agent 推理档位未接入主工作台、工作流名称没有发现/确认机制、证据质量接口缺失、OpenAPI 与运行时双向漂移、协调文档过期、Node 26 测试环境兼容性缺口、Mock 不回传最新 reasoning 字段。还有 1 项 P3 构建性能告警。

本次前端测试和构建均通过，说明当前代码不是“整体不可运行”；问题集中在开发代理、条件权限和最新后端能力尚未完整传到主前端工作流。

## 基线与范围

| 项目 | 本地 | 最新远端基线 |
|---|---|---|
| Git 分支/引用 | feature/workspace-architecture-refactor | origin/main |
| Commit | ec97636 | edc36e1 |
| Commit 分叉 | 本地独有 22 个 | 远端独有 9 个 |
| 运行时 OpenAPI | 62 paths / 75 operations | 62 paths / 75 operations |
| 静态 OpenAPI | 71 paths / 83 operations | 71 paths / 83 operations |
| 本地工作树 | 17 个已跟踪前端文件修改，10 个物理未跟踪文件 | 不适用 |

这里的“远端”是刚执行 git fetch --prune origin 后的 origin/main 源码基线，不是已连接并验证过的云端部署实例。当前没有可用的线上 URL、凭据或部署版本接口，因此不能据此证明云端部署已经同步 edc36e1。

本地 backend/**、database/**、contracts/** 在本次审计开始前后均保持工作树零差异；本地 HEAD 与 origin/main 的历史比较虽然有 46 个后端/数据库/正式契约路径差异，但那是既有分支分叉，不是本次审计写入的改动。

## 分级问题清单

| ID | 级别 | 状态 | 影响 | 归属 |
|---|---|---|---|---|
| FE-BE-001 | P1 | 已确认 | 本地 Agent WebSocket 实时流可能被远端拒绝 | 前端 |
| FE-BE-002 | P1 | 已确认 | reviewer 条件 Agent 权限被前端隐藏 | 前端 + 契约确认 |
| FE-BE-003 | P2 | 已确认能力缺口 | 主 Agent 工作台不能设置/展示 reasoning effort | 前端 |
| FE-BE-004 | P2 | 待协作确认 | 固定 job_research/1 是否可执行无法由契约证明 | 后端/契约 + 前端 |
| FE-BE-005 | P2 | 已确认边界 | 证据质量页只能使用岗位详情降级视图 | 后端/契约 + 前端 |
| FE-BE-006 | P2 | 已确认漂移 | 静态 OpenAPI 与运行时路由不一致 | 后端/契约 |
| FE-BE-007 | P2 | 文档过期 | 协调清单的路由计数会误导排期 | 前端协作文档 |
| FE-BE-008 | P2 | 条件性 | Node 26 下测试 setup 可能缺少 Storage 兜底 | 前端测试环境 |
| FE-BE-009 | P2 | Mock 漂移 | 本地 Mock 无法验证 reasoning effort 的真实响应 | 前端 Mock |
| FE-BE-010 | P3 | 已确认告警 | 主 JS chunk 约 738 kB，首屏性能有压力 | 前端 |

### FE-BE-001：Vite WebSocket 代理丢失原始 Host

本地 [frontend/vite.config.ts](../../frontend/vite.config.ts) 的 /api 代理启用了 changeOrigin: true 和 ws: true，但没有最新 origin/main 中的 proxyReqWs Host 转发。远端 [access.py](../../backend/src/artifex/identity/access.py) 会校验 Origin 和 Host 的主机、端口必须一致；因此从本地 Vite 地址连接 /agent/events 时，开发代理可能把 Host 改成后端目标地址，连接以 4403/403 失败。

下一步：恢复远端配置中的 Host 转发，并补一条“通过 Vite 代理建立 Agent WebSocket”的集成测试。无需改后端。

### FE-BE-002：忽略 reviewer 的工作区 Agent 开关

本地 [permissions.ts](../../frontend/src/features/auth/permissions.ts) 的 agent.run 只列出 owner、admin、data_manager、analyst；[App.tsx](../../frontend/src/App.tsx) 和 [WorkspaceRail.tsx](../../frontend/src/components/navigation/WorkspaceRail.tsx) 也只把角色传入权限判断。

远端 [permissions.py](../../backend/src/artifex/identity/permissions.py) 已支持 reviewer_can_run_agent=true。这个值在 WorkspaceData 中返回，但不在 /auth/me 的 WorkspaceAccessItem 中返回，所以当前前端的工作区上下文没有可靠的开关来源。

下一步：先确认前端使用 GET /workspaces/{workspace_id} 读取，还是扩展 /auth/me 返回；随后让导航、概览、工作台共用同一个条件权限判断。后端仍会做最终授权，这不是越权问题，而是能力被错误隐藏。

### FE-BE-003：主 Agent 工作台没有 reasoning effort

远端 [agent.py](../../backend/src/artifex/api/schemas/agent.py) 已将 reasoning_effort 加入创建请求，并要求 Run 返回 requested_reasoning_effort、effective_reasoning_effort。本地 [agent/types.ts](../../frontend/src/features/agent/types.ts)、[agent/api.ts](../../frontend/src/features/agent/api.ts) 和 [useAgentRun.ts](../../frontend/src/features/agent/useAgentRun.ts) 都没有接入这些字段。

仓库中的一次性 Agent API 测试页已经有 reasoning 控件，但它不是主工作台。下一步应把枚举、请求字段、响应字段和展示状态并入共享 Agent 工作流；如果产品暂时不开放选择，至少要展示 effective 值并明确使用 provider default。

### FE-BE-004：固定工作流没有可发现契约

本地 [TaskWorkbenchPage.tsx](../../frontend/src/features/task-workbench/TaskWorkbenchPage.tsx) 固定发送 job_research/1。远端请求模型只校验标识格式，没有工作流清单接口；最新远端测试样本使用的是 person_job_matching/1。这不能直接证明 job_research 无效，但足以说明当前按钮没有端到端可执行保证。

下一步：请后端确认 job_research/1 是否已部署可执行，或提供工作流清单/稳定约定。在确认前不要把它宣传成可任意选择的工作流。

### FE-BE-005：证据质量接口不存在，当前是诚实降级

本地 [evidence-quality/api.ts](../../frontend/src/features/evidence-quality/api.ts) 先请求 GET /jobs/{job_id}/evidence-quality，404 后回退 GET /jobs/{job_id}。远端运行时和静态 OpenAPI 都没有前一个接口；页面已经明确显示“岗位详情降级视图”，不会把客户端推导冒充服务端审计。

这项不是当前前端的隐瞒性错误，而是后端能力边界：多源、清洗、时效、近重复和事实正确性审计尚未真实接通。若页面要成为正式能力，需要后端和正式契约同时补齐。

### FE-BE-006：静态 OpenAPI 与运行时双向漂移

最新远端静态契约是 71 paths / 83 operations，运行时是 62 paths / 75 operations。

- 静态声明但运行时不存在的 11 个操作：emerging-jobs/*、evaluation/*、jobs/*/evolution/*。
- 运行时存在但静态契约没有声明的 3 个 GET：/matches、/recommendations/{recommendation_id}、/learning-paths/{learning_path_id}。

前端 matching 正在使用后面 3 个 runtime-only GET；这会影响契约校验、生成式 SDK 和后续联调工具。当前前端没有调用前面 11 个未实现操作。

下一步：后端/契约维护方先统一路由和 OpenAPI，前端暂不为 static-only 操作新增入口。

### FE-BE-007：协调文档过期

在 2026-08-17 审计当时，[BACKEND_COORDINATION.md](../../frontend/BACKEND_COORDINATION.md)
仍停留在 2026-08-14 的“80 个操作、72 条路由”，而当时远端静态契约为
83 operations / 71 paths、运行时为 75 operations / 62 paths。该问题已经在
2026-08-28 的协调文档中修正；上述数字只保留为本次历史审计证据。

下一步：更新协调清单的路由计数、双向差集、Agent reasoning、reviewer 条件权限和证据质量边界。

### FE-BE-008：Node 26 测试环境 Storage 兜底缺失

当前环境为 Node v24.18.0，测试通过。本地 [src/test/setup.ts](../../frontend/src/test/setup.ts) 只有 matchMedia 兜底；最新 origin/main 已加入针对 Node 26 opaque-origin jsdom 的 localStorage/sessionStorage memory fallback。

这不是本次环境中已经复现的产品故障，而是升级 Node 或改变 jsdom 启动方式后的测试稳定性风险。下一步恢复等价的 Storage 初始化，并加入 Node 26 CI 矩阵。

### FE-BE-009：共享 Mock 忽略 reasoning effort

一次性 Agent 测试页的 [agentTestUtils.ts](../../frontend/src/features/agent-test/agentTestUtils.ts) 可以发送 reasoning_effort，但 [mocks/server.mjs](../../frontend/mocks/server.mjs) 创建 Run 时只返回 mode 和普通运行字段，不保存/返回 requested_reasoning_effort、effective_reasoning_effort。

因此本地 Mock 上的 provider default 不能证明真实远端结果。下一步同步 Mock 的请求和响应字段，并补一条显式档位测试。

### FE-BE-010：构建性能告警

TypeScript、ESLint 和 Vite 构建均通过，但 Vite 报告主 JS chunk 约 738.33 kB，超过 500 kB 建议阈值。可按路由拆分 Agent、图谱、管理和简历等低频页面；不影响当前接口正确性。

## 已匹配部分

- API client 已使用 credentials、workspace header 和 CSRF；相关测试通过。
- Agent 创建、回答、暂停、恢复、取消请求均带 Idempotency-Key；事件流已处理 4401、4403、4400、1008 和游标恢复。
- health dependency 的 503 success envelope 已做兼容。
- 简历 multipart、204 删除、导入轮询、review allowed_actions、技能分类等关键契约已有测试覆盖。
- 前端没有调用远端当前未实现的 11 个 emerging-jobs、evaluation、evolution 操作。

## 建议执行顺序

1. 先修 Vite WebSocket Host 转发并补真实代理测试。
2. 确认 reviewer 条件权限的数据来源，统一导航、概览和工作台。
3. 把 reasoning effort 接入主 Agent 工作台，并同步 Mock。
4. 向后端确认 job_research/1，同时要求工作流清单或稳定约定。
5. 统一静态 OpenAPI、运行时路由和协调文档。
6. 恢复 Node 26 Storage 测试兜底，再安排代码分割优化。

## 验证结果与只读保证

- npm test：346 个 unit tests、107 个 component tests 全部通过。
- npm run lint：通过。
- npx tsc -b --pretty false：通过。
- Vite 生产构建：通过；输出目录放在工作区外的临时目录。
- 新增工作区概览 E2E：2 个测试全部通过。
- 远端基线 backend/tests/unit/test_main.py：通过。
- backend/**、database/**、contracts/** 工作树差异：零。

本次没有修改业务代码、后端、数据库、正式 API 契约，没有提交、推送、创建 PR、切换分支或清理已有工作树改动；只新增了本报告和机器版 JSON。
