# ARTIFEX Frontend

ARTIFEX 前端是岗位能力图谱工作台的 Web 界面。当前版本仅完成数据源管理纵向切片，为后续 JD 导入、岗位发现、能力演化、图谱展示和人岗匹配建立统一的 API 与页面基础。

## 技术栈

- React 19
- TypeScript 6
- Vite 8
- ESLint 10

## 环境要求

本地开发需要安装以下工具：

- Node.js `^20.19.0` 或 `>=22.12.0`
- Node.js 随附的 npm

Windows PowerShell 中统一使用 `npm.cmd` 和 `npx.cmd`。除非命令块中包含 `cd frontend`，本文命令均假定当前目录已经是仓库的 `frontend` 目录；如果终端提示符已经以 `ARTIFEX\frontend>` 结尾，不要再次执行 `cd frontend`。

首次安装依赖：

```powershell
cd frontend
npm.cmd ci
```

## 连接真实后端

Vite 默认把 `/api` 请求代理到：

```text
http://127.0.0.1:8000
```

先按后端说明启动 ARTIFEX API，再在 `frontend` 目录运行：

```powershell
npm.cmd run dev
```

浏览器地址以 Vite 终端输出的 `Local` 地址为准。

如需代理到其他后端地址，在启动 Vite 的同一个 PowerShell 终端中设置：

```powershell
$env:ARTIFEX_API_PROXY_TARGET = "http://127.0.0.1:8000"
npm.cmd run dev
```

修改 `ARTIFEX_API_PROXY_TARGET` 后需要重启 Vite。

## 使用 Mock Backend

真实后端未启动时，可以使用仓库内的 Mock Backend 验证数据源页面。

第一个 PowerShell 终端：

```powershell
cd frontend
node .\mocks\server.mjs
```

正常启动后会显示：

```text
ARTIFEX Mock API running at http://127.0.0.1:4010
```

第二个 PowerShell 终端：

```powershell
cd frontend
$env:ARTIFEX_API_PROXY_TARGET = "http://127.0.0.1:4010"
npm.cmd run dev
```

`http://127.0.0.1:4010/` 不是前端页面，直接访问根路径返回 `MOCK_ROUTE_NOT_FOUND` 属于正常行为。前端页面应使用 Vite 输出的 `Local` 地址。

Mock 数据保存在内存中，停止或重启 Mock 进程后，通过表单创建的数据会被清除。

Mock Backend 和 Vite 开发服务器必须在两个终端中同时保持运行。需要停止服务时，在对应终端按 `Ctrl+C`。

## 环境变量

| 变量 | 用途 | 默认值 |
| --- | --- | --- |
| `ARTIFEX_API_PROXY_TARGET` | Vite 开发代理目标 | `http://127.0.0.1:8000` |
| `VITE_API_BASE_URL` | 覆盖浏览器端 API 基础地址 | `/api/v1` |

本地开发通常保留 `VITE_API_BASE_URL` 默认值，通过 `ARTIFEX_API_PROXY_TARGET` 在真实后端与 Mock Backend 之间切换。

## 常用命令与提交前检查

启动开发服务器：

```powershell
npm.cmd run dev
```

运行 ESLint：

```powershell
npm.cmd run lint
```

运行 TypeScript 类型检查：

```powershell
npx.cmd tsc --noEmit
```

生成生产构建：

```powershell
npm.cmd run build
```

提交前至少运行 ESLint 和 TypeScript 类型检查。当前仓库还没有前端测试脚本，因此暂时无法执行前端单元测试或生成覆盖率报告；在自动化前端 CI 建立前，这两项检查需要由开发者在本地完成。

## 目录结构

```text
frontend/
├── mocks/                         # 本地 Mock Backend
├── public/                        # 公共静态资源
├── src/
│   ├── api/                       # 统一 API Client
│   ├── features/
│   │   ├── data-sources/          # 数据源 API、页面和创建表单
│   │   └── health/                # 健康检查 API
│   ├── App.tsx                    # 当前应用入口
│   ├── App.css                    # 业务页面样式
│   ├── index.css                  # 全局样式和主题变量
│   └── main.tsx                   # React 挂载入口
├── package.json
└── vite.config.ts
```

## 当前实现状态

| 模块 | 前端状态 | 后端与契约状态 |
| --- | --- | --- |
| 数据源 | 已实现列表、筛选、创建、分页和错误重试 | 已有真实 GET/POST API |
| 健康检查 | 已有 API 封装，尚无独立页面 | 已有服务及依赖健康检查 API |
| JD 导入任务 | 尚未实现 | 已有任务列表、JD 导入和任务详情 API |
| 数据清洗与抽取 | 尚未实现交互界面 | 确定性清洗组件已存在，端到端接入仍在推进；抽取目前以数据契约为主 |
| 岗位发现、演化与图谱 | 尚未实现 | 当前主要是 OpenAPI、JSON Schema 和 Mock 示例 |
| 简历、匹配与推荐 | 尚未实现 | 当前主要是 OpenAPI、JSON Schema 和 Mock 示例 |
| 评测 | 尚未实现 | 当前主要是 OpenAPI 和 Mock 示例 |

上表描述的是当前代码实现状态，不代表比赛完整功能已经交付。OpenAPI 中出现的接口也可能仍处于契约设计阶段。

## 当前前端功能

- 统一 API 响应处理和错误类型
- 数据源列表及类型筛选
- 数据源创建表单
- 数据源分页与分页 Mock
- 加载、空数据、错误和重新加载状态
- 桌面端与移动端响应式布局

## 当前限制

- 数据源页面只负责登记和管理来源元数据，尚未执行爬取、清洗、交叉验证或数据质量评估
- 尚未建立前端自动化测试框架和覆盖率统计
- 尚未实现应用路由与导航
- 尚未实现 JD 导入、岗位、图谱、简历和匹配页面
- Mock Backend 仅用于本地开发，不提供持久化

## 比赛验收目标

以下指标来自比赛要求，是项目最终验收目标，不是当前版本已经达到的结果：

- 形成“多源数据采集 → 新岗位发现与既有岗位更新 → 能力图谱 → 简历解析 → 人岗匹配与差距分析”的完整闭环
- 支持技能点级岗位全景图谱、岗位人工优化和动态更新
- 处理多源数据的时滞、噪声、重复或抄袭，并提供交叉验证和幻觉防控机制
- 提供至少 100 条岗位 JD 及测试用例
- JD 解析准确率、简历提取准确率和人岗匹配准确率均不低于 90%
- 软件模块单元测试覆盖率不低于 60%

## 后续开发顺序

1. 接入真实 imports API，实现 JD 导入、任务列表和任务详情纵向切片。
2. 建立前端测试框架，为数据源和导入流程补充回归测试与覆盖率统计。
3. 实现岗位列表、新岗位发现、既有岗位演化和人工审核流程。
4. 实现技能点级岗位图谱与领域全景图谱。
5. 实现简历解析、人岗匹配、改进建议和学习路径。
6. 实现评测数据集、指标结果和失败样本页面。

## API 契约

前端类型和请求字段应以 [`contracts/api/openapi.yaml`](../contracts/api/openapi.yaml) 为准。后端功能尚未完成时，优先使用 [`contracts/api/examples`](../contracts/api/examples) 中的响应示例构建 Mock。真实后端的安装、迁移和启动方式参见 [`backend/README.md`](../backend/README.md)。

不要在前端代码、环境文件或提交记录中保存 API Key、数据库密码或其他敏感信息。
