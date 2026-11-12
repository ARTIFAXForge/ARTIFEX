# E4 · 变量说明（data/analysis_dataset.jsonl）

> 每行一条招聘。不含 JD 原文和公司名。

| 变量 | 含义 |
|---|---|
| `record_id` | 语料记录编号，可对回 CS 论文的语料和标注 |
| `y` / `y_lo` / `y_hi` | log 月薪：区间中点（几何平均）/ 下限 / 上限；年薪按 12 个月折算 |
| `wage_lo` / `wage_hi` / `salary_format` | 月薪上下限（元）与原始格式（千/月、万/月、万/年） |
| `city` / `remote_hire` | 城市（原字段「-」前的部分）；是否为「异地招聘」 |
| `industry` | 原始数据的行业字段（15 类，也是均衡抽样和 T5 分层用的变量） |
| `field` / `level` | 大模型给的岗位领域（31 类）与等级（5 级） |
| `n_skills` / `n_required` / `n_preferred` | 技能总数、必需、加分 |
| `n_<类别>` | 10 个技能类别各自的个数（schema 1.2.0） |
| `has_ai` / `has_programming` | 是否含 AI 类（ai_foundation 或 ai_application）/ 编程语言类技能 |
| `skill_names` | 技能名（小写去重），留作后续重新分组 |
| `edu_req` | 原文的最低学历要求：0 不限，1 初中，2 高中/中专，3 大专，4 本科，5 硕士，6 博士；未写明为空 |
| `edu_pref` | 写了「优先」的学历（最高的那个） |
| `exp_years_min` | 原文要求的最少经验年限；写「应届/经验不限」为 0；未写明为空 |
| `age_max` | 原文的年龄上限（如「35 岁以下」）；未写明为空 |
| `gender_limit` / `appearance` / `hukou` | 是否有性别限定 / 外貌要求 / 户籍要求（0/1） |
| `human_level_ui` / `model_level_shown` | 界面提交的人工复核等级 / 复核时展示的模型等级（复核模式，有锚定） |
| `dataset_type` | 语料里的数据集类型 |
| `in_t5` / `pi_t5` / `in_t5_frame` | 是否在 T5 盲标集 / 按 T5 原设计算出的入样概率 / 是否在 T5 抽样框内 |
| `in_4b_train` | 是否在 4B 模型的训练集里 |
