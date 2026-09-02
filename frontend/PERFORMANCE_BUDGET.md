# 图谱视图性能预算

图谱视图的开销随节点数**超线性**增长：力导向是每帧 O(n log n)、命中检测和标签排版是每帧
O(n)，而 Canvas 的绘制调用数直接跟着边数走。所以不存在一套适用于所有规模的渲染策略，
只有分档降级。下面这张表是**契约**，不是建议：渲染层按 `nodeCount` 选档，bench 脚本按
同一张表判定回归。

新增或改动图谱渲染路径时，先看这里；改预算值要连同 bench 基线一起改，不能单方面放宽。

## 一、规模分档

| 档位 | 节点数 | 力导向 | 标签 | 边 | 交互帧率（pan/zoom p95） |
| --- | --- | --- | --- | --- | --- |
| S | < 300 | 常驻运行 | ≤ 120 全部；其余 top-degree 32 个 | 全部显示 | ≥ 55 fps |
| M | 300 – 1500 | 预热后冻结 | 仅 top-degree 48 个 | 按权重 LOD 裁剪 | ≥ 55 fps |
| L | 1500 – 5000 | 预热后冻结 | 仅 top-degree 48 个 | 按权重 LOD 裁剪 | ≥ 30 fps |
| XL | > 5000 | 不启动 | —— | —— | —— |

分档边界取闭合区间的下界：`300` 属于 M，`1500` 属于 L，`5000` 属于 L，`5001` 属于 XL。

### 各档的额外行为要求

- **模拟调度**：布局模拟以 60Hz 为上限（约 16.7ms 一步），收敛或暂停后停止持续调度；拖拽、缩放重绘仍由 `requestAnimationFrame` 合并。此上限不代表所有规模都能实测稳定 60 fps，也不改变上表中的分档验收预算。
- **S**：120 个节点以内默认显示全部标签；121–299 个节点最多显示 32 个高关联标签，窄屏再按画布面积收紧；在“显示设置”中可查看全部标签。节点与关系仍保持全量。
- **M**：力导向预热到收敛即冻结，之后 pan/zoom 不再重算布局。
- **L**：默认进入渐进披露（progressive disclosure），顶部常驻提示条说明当前是降级视图，
  并给出切换到表格视图的入口。
- **XL**：默认 `view=table`。要看图形视图必须由用户显式确认，确认前给出耗时预警。
  不允许因为任何自动跳转、深链或刷新把用户直接扔进 XL 规模的图形视图。

## 二、硬性预算

| 指标 | 预算 | 备注 |
| --- | --- | --- |
| graphs 路由 chunk 体积 | ≤ 120 KB（gzip） | 单路由懒加载后的产物 |
| 首帧渲染（2k 节点 / 6k 边） | ≤ 400 ms | 从数据就绪到首帧上屏 |
| 命中检测（单次 hit-test） | ≤ 2 ms | 决定 hover/点击是否跟手 |
| 单个主线程任务 | ≤ 50 ms | 超过即为 long task，阻塞输入响应 |
| 堆内存（5k 节点） | ≤ 250 MB | 稳定态，非峰值 |
| 单帧 `getComputedStyle` 调用数 | **0** | 令牌必须在帧外解析并缓存 |

最后一条是零容忍：`getComputedStyle` 会强制样式重算，放在绘制循环里能把 60 fps 打到个位数。
主题令牌只在挂载时和主题切换时读一次，缓存成数值供每帧使用。

## 三、机器可读副本

这一段有两个执行者，改动时连同上文表格三处同步：

- `src/components/graph/renderer/perfBudget.test.ts`（进 `npm test`）比对分档边界、
  力导向策略、标签预算，并检查散文表格没有和这段 JSON 脱节；
- `scripts/check-perf-budget.mjs`（需要先 `vite build`）按 `routeChunkGzipBytes`
  校验图谱路由的懒加载产物体积。

帧率、首帧、命中检测耗时、主线程长任务和堆内存必须用真实浏览器记录，两个执行者都
不覆盖它们——没有浏览器证据时不得声称这些预算已达标。

```json
{
  "tiers": [
    { "id": "S",  "maxNodes": 299,   "simulation": "always-on", "labels": "adaptive-32", "edges": "all",       "minFpsP95": 55, "labelBudget": 32 },
    { "id": "M",  "maxNodes": 1499,  "simulation": "freeze",    "labels": "top-degree", "edges": "weight-lod", "minFpsP95": 55, "labelBudget": 48 },
    { "id": "L",  "maxNodes": 5000,  "simulation": "freeze",    "labels": "top-degree", "edges": "weight-lod", "minFpsP95": 30, "labelBudget": 48, "progressiveDisclosure": true, "requiresBanner": true, "requiresTableEntry": true },
    { "id": "XL", "maxNodes": null,  "simulation": "off",       "defaultView": "table", "requiresExplicitOptIn": true, "requiresSlowWarning": true }
  ],
  "budgets": {
    "routeChunkGzipBytes": 122880,
    "firstFrameMs": { "value": 400, "at": { "nodes": 2000, "edges": 6000 } },
    "hitTestMs": 2,
    "longestMainThreadTaskMs": 50,
    "heapBytes": { "value": 262144000, "at": { "nodes": 5000 } },
    "getComputedStyleCallsPerFrame": 0
  }
}
```
