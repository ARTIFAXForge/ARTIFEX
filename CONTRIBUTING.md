# ARTIFEX Git 规范

## 基本原则

1. 禁止直接向 `main` 分支提交代码。
2. 每个功能、问题或任务都应创建独立分支。
3. 提交前确保代码可以正常运行，并对自己的代码负责。
4. 所有新增 UI、交互、AI 编排对象和前后端接口设计，必须先对照 [`frontend/DESIGN_SYSTEM.md`](./frontend/DESIGN_SYSTEM.md) v2.0；正式接口仍以 `contracts/api/openapi.yaml` 为准。
5. ARTIFEX 主界面后续设计与实现必须先读取 [`docs/rag/UI_MIGRATION_TRACKER.md`](./docs/rag/UI_MIGRATION_TRACKER.md) 中的 `ARTIFEX-WORKBENCH-BASELINE-V2` 现行基线（V1 已被 V2 取代，仅存档）；除非用户明确要求解冻或更换基线，不得自行改变主界面结构、视觉样式、AI 第一入口或真实资源归属。

## 分支规范

团队主要使用以下分支：

### `main`

主分支用于保存稳定、可发布的代码。

- 除 README 外，不允许直接提交。
- 只能通过 Pull Request 合并。
- 合并前需要确保代码可以正常运行。

### 功能分支

用于开发新功能，命名格式：

```text
feature/功能名称
```

示例：

```text
feature/user-login
feature/job-search
feature/backend-scaffold
```

### 修复分支

用于修复 Bug，命名格式：

```text
fix/问题名称
```

示例：

```text
fix/login-error
fix/api-timeout
fix/page-layout
```

### 文档分支

用于修改文档，命名格式：

```text
docs/文档名称
```

示例：

```text
docs/api-document
```

分支名称统一使用小写英文，多个单词之间使用短横线连接。

## Git 提交规范

提交信息格式：

```text
类型: 简要说明
```

常用类型：

| 类型 | 说明 |
| --- | --- |
| `feat` | 新增功能 |
| `fix` | 修复问题 |
| `docs` | 修改文档 |
| `style` | 调整格式，不影响功能 |
| `refactor` | 重构代码 |
| `test` | 增加或修改测试 |
| `chore` | 工具、配置或依赖修改 |

推荐示例：

```text
feat: 添加用户登录功能
fix: 修复岗位搜索接口报错
docs: 更新项目启动说明
refactor: 重构用户信息查询逻辑
chore: 更新项目依赖
```

不推荐：

```text
修改代码
更新一下
fix bug
完成任务
```

## 开发流程

开始开发前，先更新本地 `main` 分支：

```bash
git switch main
git pull
```

创建新的开发分支：

```bash
git switch -c feature/user-login
```

完成部分开发后提交：

```bash
git add .
git commit -m "feat: 添加用户登录接口"
```

推送到远程仓库：

```bash
git push -u origin feature/user-login
```

开发完成后，在 GitHub 或 GitLab 中创建 Pull Request，请求合并到 `main` 分支。

## Pull Request 规范

Pull Request 标题应清楚说明修改内容，例如：

```text
feat: 添加用户登录功能
fix: 修复岗位搜索接口异常
```

Pull Request 描述至少包括：

```text
## 修改内容

- 添加用户登录接口
- 增加登录参数校验
- 完善错误提示

## 测试情况

- 已完成本地测试
- 登录成功和失败场景均正常
```

提交 Pull Request 前，应确认：

- 代码能够正常运行。
- 没有提交无关文件。
- 没有提交密码、密钥等敏感信息。
- 已解决明显的代码冲突。
- 提交记录清晰。

## 覆盖率门禁

所有非 Draft Pull Request 都必须通过正式覆盖率门禁：后端综合覆盖率最低 70%，前端 statements、lines、functions、branches 最低 60%。门禁属于合并前置条件，不能用局部测试或只统计已加载模块的覆盖率替代。

后端从 `backend/` 运行，对完整 `artifex` 包统计语句和分支覆盖率：

```bash
uv run coverage erase
uv run coverage run -m pytest
uv run coverage report --format=total
uv run coverage xml -o coverage.xml
```

前端从 `frontend/` 运行，覆盖全部生产 `.ts` 和 `.tsx` 文件；测试文件、类型声明文件和测试初始化目录不进入分母：

```bash
npm run test:coverage
```

前端门禁同时要求 statements、lines、functions、branches 四项均不低于 60%。日常开发可以先运行局部测试，但提交前必须运行对应的完整覆盖率命令。

## 合并规范

检查内容包括：

- 功能是否正常。
- 是否影响原有功能。
- 是否包含敏感信息。

确认无误后再合并到 `main` 分支。分支合并完成后，应删除已经不再使用的功能分支。

## 冲突处理

出现代码冲突时，不要直接删除其他成员的代码。

先更新主分支：

```bash
git switch main
git pull
```

回到自己的分支：

```bash
git switch feature/user-login
git merge main
```

处理冲突后重新提交：

```bash
git add .
git commit -m "chore: 解决代码合并冲突"
git push
```

不确定如何处理冲突时，应先与相关成员沟通。

## 禁止提交的内容

以下内容通常不应提交到仓库：

```text
.env
*.log
node_modules/
dist/
build/
__pycache__/
.idea/
.vscode/
.DS_Store
```

具体项目应配置 `.gitignore` 文件。

## 简化工作流程

```text
更新 main
-> 创建分支
-> 编写代码
-> 提交代码
-> 推送分支
-> 创建 Pull Request
-> 代码检查
-> 合并 main
-> 删除分支
```

本规范适用于团队所有代码仓库。若具体项目有额外要求，以项目仓库中的 `CONTRIBUTING.md` 或相关说明为准。
