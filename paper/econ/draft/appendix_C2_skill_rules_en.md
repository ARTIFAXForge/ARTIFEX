# Appendix C2. Rules for grouping skills into categories

> Translated snapshot (2026-11-13) of `draft/appendix_C2_skill_rules.md`, which `scripts/e32_skill_rules_table.py` generates directly from the rules in the companion CS paper's `scripts/t40_skill_categories.py`. The rules were fixed before the second ruler read the validation pool, look only at skill names, and treat every ruler the same way. The categories follow the ten of Deming and Kahn (2018), plus language. Keywords are kept in Chinese because they are matched against the (Chinese) skill names; the English glosses in parentheses are ours.

## 1. Keyword rules (matched in order; the first match wins; skill names normalised and lower-cased)

| Order | Category | A skill name containing any of these keywords is assigned to the category |
|---:|---|---|
| 1 | Software (programming and specialised software) | python, java, c++, sql, linux, sap, erp, cad, photoshop, spss, 机器学习 (machine learning), 数据挖掘 (data mining), seo, 关键词优化 (keyword optimisation), 直通车 (Taobao paid search), 钻展 (Taobao display ads), 淘宝客 (Taobao affiliate marketing), 财务软件 (accounting software) |
| 2 | Computer (general office software) | excel, word, ppt, powerpoint, office, 办公软件 (office software), 电脑操作 (computer operation) |
| 3 | Language | 英语 (English), 日语 (Japanese), 普通话 (Mandarin) |
| 4 | Writing | 文案 (copywriting), 文字 (writing), 书面表达 (written expression), 报告撰写 (report writing) |
| 5 | Project management | 项目管理 (project management) |
| 6 | People management | 团队管理 (team management), 团队建设 (team building), 管理能力 (management ability), 领导 (leadership), 员工关系 (employee relations), 培训 (training), 绩效 (performance management), 招聘 (recruiting), 人力资源 (human resources), 薪酬 (compensation), 组织管理 (organisational management) |
| 7 | Financial | 成本 (cost), 预算 (budget), 财务 (finance) |
| 8 | Customer service | 客户 (customer), 服务意识 (service orientation), 销售 (sales) |
| 9 | Social | 沟通 (communication), 表达 (expression), 团队合作 (teamwork), 团队协作 (team collaboration), 团队精神 (team spirit), 团队意识 (team awareness), 合作精神 (cooperativeness), 协调 (coordination), 人际 (interpersonal), 亲和力 (approachability), 谈判 (negotiation) |
| 10 | Cognitive | 数据分析 (data analysis), 逻辑 (logic), 分析 (analysis), 解决问题 / 问题解决 (problem solving), 思考 (thinking), 理解能力 (comprehension), 创新 (innovation), 创意 (creativity), 学习 (learning), 思维 (way of thinking), 洞察 (insight), 敏感度 (sensitivity, e.g. to data or markets) |
| 11 | Character | 抗压 / 承压 (stress tolerance), 责任 (responsibility), 执行 (execution), 主动 (initiative), 吃苦 (willingness to work hard), 上进 / 进取 (drive), 事业心 (career commitment), 敬业 (dedication), 耐心 (patience), 细心 (carefulness), 诚实 (honesty), 职业 (professionalism), 应变 / 适应能力 (adaptability), 独立工作 (working independently), 自驱 / 驱动 (self-motivation), 导向 (orientation, e.g. results-oriented), 计划 (planning), 保密 (confidentiality), 情绪 (emotional control), 乐观 (optimism) |

Skill names that match none of the keywords are assigned to "occupational functions" (not one of the ten categories).

## 2. Individual overrides

| Skill name | Assigned to |
|---|---|
| 资源整合 (resource integration) | Occupational functions (not one of the ten) |
| 资源整合能力 (ability to integrate resources) | Occupational functions (not one of the ten) |
| 审美能力 (aesthetic sense) | Not a skill |
| 适应出差 (willing to travel) | Not a skill |
| 销售数据分析 (sales data analysis) | Cognitive |
| 市场数据分析 (market data analysis) | Cognitive |
| powerpoint | Computer (general office software) |
| ps (Photoshop) | Software |
| 组织能力 (organisational ability) | Character |

## 3. The 200 most frequent skills in the validation pool (selected using the baseline ruler's readings only, before the second ruler read the data)

| Category | Number | Examples |
|---|---:|---|
| Character | 34 | 抗压能力 (stress tolerance), 责任心 (sense of responsibility), 执行力 (execution), 应变能力 (adaptability), 执行能力 (ability to execute), 积极主动 (proactiveness) |
| Occupational functions (not one of the ten) | 30 | 活动策划 (event planning), 市场调研 (market research), 新媒体运营 (new-media operations), 电商平台运营 (e-commerce platform operations), 市场营销 (marketing), 营销策划 (marketing planning) |
| Cognitive | 29 | 数据分析 (data analysis), 学习能力 (learning ability), 数据分析能力 (data analysis ability), 逻辑思维 (logical thinking), 逻辑思维能力 (logical thinking ability), 市场分析 (market analysis) |
| Social | 27 | 沟通能力 (communication), 团队合作 (teamwork), 沟通协调能力 (communication and coordination), 团队协作 (team collaboration), 协调能力 (coordination), 亲和力 (approachability) |
| Software | 21 | photoshop, python, java, erp系统 (ERP systems), seo, cad |
| People management | 16 | 团队管理 (team management), 管理能力 (management ability), 团队管理能力 (team management ability), 人力资源管理 (human resource management), 领导能力 (leadership), 员工关系管理 (employee relations management) |
| Computer (general office software) | 12 | excel, 办公软件 (office software), word, office办公软件 (Office software), ppt, office |
| Customer service | 9 | 服务意识 (service orientation), 客户服务意识 (customer-service orientation), 销售管理 (sales management), 客户关系管理 (customer relationship management), 销售 (sales), 客户服务 (customer service) |
| Writing | 7 | 文案撰写 (copywriting), 文字功底 (writing skills), 文字表达能力 (written expression), 文案写作 (copy writing), 书面表达能力 (written communication), 报告撰写 (report writing) |
| Financial | 7 | 成本控制 (cost control), 预算管理 (budget management), 成本核算 (cost accounting), 财务管理 (financial management), 财务分析 (financial analysis), 成本意识 (cost awareness) |
| Language | 5 | 英语 (English), 普通话 (Mandarin), 英语读写能力 (reading and writing English), 英语能力 (English ability), 日语 (Japanese) |
| Not a skill | 2 | 审美能力 (aesthetic sense), 适应出差 (willing to travel) |
| Project management | 1 | 项目管理 (project management) |

Notes: In the regressions, the same rules are applied to every skill name each ruler reads, not only to these 200; the 200 serve only to show the coverage of the rules.
