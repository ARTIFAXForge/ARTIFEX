/**
 * 兼容层：节点详情已迁至 `src/components/graph/model/details.ts`。
 * 详见 graphModel.ts 顶部说明。
 */

export {
  buildGraphNodeDetail,
  getGraphNodeDetail,
  graphDetailMissingValue,
  graphProjectionMissingValue,
} from '../../components/graph/model/index.ts'

export type {
  EvidenceGraphNodeDetail,
  FieldGraphNodeDetail,
  GraphNodeDetail,
  GraphNodeDetailEntry,
  JobGraphNodeDetail,
  OtherGraphNodeDetail,
  SkillGraphNodeDetail,
} from '../../components/graph/model/index.ts'
