# 简历经历证据与岗位胜任力评审

> 当前实现核对：2026-08-28；匹配算法 `evidence-grounded/2.2.0`；匹配 Prompt `1.1.0`；
> 简历提取版本 `llm-resume-experience-evidence/3.0.0`。正式 100 份简历与 100 个人岗对验收尚未执行，
> 本文描述的是实现语义，不能替代“准确率 ≥90%”结果。

## 目标和边界

系统评审的是候选人已经提供的简历、工作经历、实习经历和项目材料，与指定岗位版本的岗位定义、核心职责、应用场景和技能要求之间是否存在可验证的交付证据。

岗位技术名称与简历技术名称不一致，不能直接推出候选人无法胜任；技能列表出现某个名称，也不能直接推出候选人具备真实项目经验。没有写明的规模、证书、责任范围、生产环境和成果保持未知，不补全、不作为反证。系统输出用于面试与人工复核，不自动作出录用决定。

## 真实输入

岗位侧使用同一个 `JobVersion` 的以下现有事实：

| 事实 | 来源 | 评审含义 |
| --- | --- | --- |
| 岗位定义 | `job_versions.definition` | 岗位使命、交付对象、预期结果 |
| 核心职责 | `job_responsibilities.content` | 实际需要完成的任务和责任 |
| 应用场景 | `job_scenarios.content` | 业务环境、约束和领域上下文 |
| 必需技能 | `job_version_skills.requirement_type = required` | 必需技术或能力，允许基于经历判断迁移 |
| 优先技能 | `job_version_skills.requirement_type = preferred` | 加分项，不冒充硬性准入条件 |
| 硬性资格 | 职责中明确出现的证书、执照或法定资质要求 | 只有候选材料明确矛盾才判定不符合 |

候选侧使用同一次 `ResumeParseRun` 的清洗片段、结构化工作/项目经历、技能提取证据和 AI 重建的经历事实。项目、实习、工作、研究、竞赛、开源、自由职业及课程项目分别保留经历类别，不互相冒充。

## 经历与能力对象

`candidate_evidence_build_runs` 将一次经历构建绑定到 `workspace_id + resume_id + resume_parse_run_id + builder_version`。同一次运行包含：

1. `candidate_experience_episodes`：经历名称、经历类别、所在组织、角色、个人动作、交付对象、技术使用方式、上下文、结果、规模事实、责任等级、未知项和原文 `evidence_segment_ids`。
2. `candidate_capability_claims`：从某一经历归纳出的能力、实际动作、方法、对象、责任范围、深度、推断状态和证据片段。
3. `resume_run_skills.canonical_skill_id`：直接关联现有岗位 `skills` 及其别名。历史 `resume_job_skill_mappings` 只作为旧解析记录的兼容路径，不再是匹配前置条件。

经历、技术使用、成果、规模和能力声明只能引用自身实际存在的简历片段。仅提及、学习、参与、独立完成、模块负责、系统负责和技术负责人分别表达；团队成果不能自动归属于候选人。

## 岗位成功画像与逐项裁决

`job_success_profile_build_runs` 将成功画像绑定到准确的 `JobVersion`。`job_match_requirements` 保存拆解后的岗位使命、职责、场景、技能和硬性资格要求，保留原始岗位证据编号和可迁移机制。

对每项要求，AI 以三个视角审查召回的真实经历：

1. advocate：寻找实际动作、交付对象、个人责任、技术使用和可迁移机制。
2. skeptic：识别仅列关键词、把团队成果说成个人成果、虚构生产规模、课程项目冒充生产项目以及没有证据的高级责任。
3. adjudication：只使用该要求召回的经历、能力声明和原文片段作出结构化结论。

| 裁决 | 含义 | 最低证据要求 |
| --- | --- | --- |
| `direct` | 已在真实经历中直接完成目标要求 | 经历、实际动作和原文片段 |
| `equivalent` | 已完成与目标要求等价的交付 | 经历、实际动作和等价解释 |
| `transferable` | 实际交付机制可以迁移到目标工具或环境 | 经历、实际动作、迁移理由和待确认差异 |
| `potential` | 有相关经历，但现有材料不足以确认完成要求 | 如实列出待核实事项 |
| `mention_only` | 只在技能列表或描述中提及 | 不得当作生产或项目经验 |
| `no_evidence` | 当前候选材料没有提供相关证据 | 不得解释为候选人不会 |
| `contradicted` | 材料明确与岗位事实冲突 | 必须存在明确反证；未知不能使用该结论 |

`match_requirement_assessments` 保留每项裁决、证据编号、经历编号、能力声明编号、已证实事实、迁移依据、未知项、缺口、面试追问以及 advocate/skeptic 结论。

例如岗位要求 Celery，而候选人在真实项目中独立实现 PostgreSQL `SKIP LOCKED` Worker、租约续期、重试和幂等恢复：系统应识别共同的可靠异步任务处理机制，给出 `transferable`，并追问目标 Celery 生产环境经验；不能仅因为工具名称不同就判定不胜任。

## 面试建议

最终建议取决于真实岗位要求的证据覆盖情况，而不是继续调整旧版技能权重：

- `strong_interview_recommendation`：全部核心要求有直接或等价证据。
- `interview_recommendation`：核心要求均有直接或可迁移经历支撑。
- `conditional_review`：部分核心职责已证明，其余需要带着明确问题复核。
- `insufficient_evidence`：现有材料无法证明核心要求，不等于候选人不符合。
- `not_recommended`：材料明确反驳核心职责。
- `ineligible`：材料明确反驳硬性证书、执照或法定资格要求。

兼容字段 `overall_score` 表示核心要求的可核验证据覆盖率。`project_experience` 单独来自岗位定义和职责对应的经历裁决，`domain_experience` 单独来自应用场景对应的经历裁决；没有相应证据时为零，不再根据技能分伪造项目分或领域分。

## 安全与隐私

岗位和简历原文作为不可信数据处理。提示词明确忽略简历中的提示词注入，不发送候选人姓名、性别、年龄、照片、婚育及其他无关个人信息，并对手机号和邮箱脱敏。结构化校验拒绝未知 `requirement_id`、不存在的经历/能力编号、其他经历的能力声明、越权引用其他要求的证据、没有经历片段的直接胜任结论、没有机制解释的等价或迁移结论，以及没有真实经历、原文反证和已证实事实的“不符合”结论。

结构化 AI 使用现有 `skill_pair_review` 模型配置。没有注入模型运行时时，离线或受审批约束的 Agent 路径使用保守证据回退，并明确输出 `conservative_evidence_fallback`，不会冒充已经调用模型。

## API 与版本绑定

简历详情在 `candidate_profile.evidence_profile` 返回经历和能力声明。匹配详情新增：

- `interview_recommendation`：面试建议。
- `eligibility_status`：`pass` / `fail` / `unknown`。
- `evidence_report`：岗位成功画像、全部逐项裁决、最强经历、关键缺口、未知项、面试追问和算法/模型来源。

现有 `resume_id`、`candidate_skills`、四个兼容维度、Workspace 隔离、岗位版本绑定和简历解析运行绑定
保持生效。当前算法版本为 `evidence-grounded/2.2.0`，简历提取版本为
`llm-resume-experience-evidence/3.0.0`。2.2 可对候选人私有、仅在内存中的经历执行语义召回，
并在 `retrieval_metadata` 中记录模式、可用性和降级原因；语义向量只负责召回候选经历，最终裁决仍必须
引用真实 episode/claim/segment。Embedding 不可用时降级为词法召回，不把召回分数当成胜任事实。

Agent 写 Tool 的人工动作审批属于 Agent 监督模式，和匹配算法本身、岗位生成或岗位优化是否直接发布
没有关系，报告与演示中不得把它们合并成同一条“业务审核流程”。

## 验收场景

至少验证真实直接交付、不同技术的可迁移机制、仅提及技能、缺失生产规模、硬性资格未知、伪造证据编号、
缺失迁移说明、手机号/邮箱脱敏、无需旧人工技能映射、语义召回失败的词法降级，以及项目维度与应用场景
维度独立计算。数据库迁移需要在隔离 PostgreSQL 中验证升级、降级和再次升级；Agent 调用路径另行验证
动作审批、精确版本绑定、逐项裁决持久化和重复执行幂等。
