# Real WebSearch -> Dynamic Knowledge E2E

> 历史未完成尝试 3：下列状态只用于还原当次运行，不表示当前服务状态。

任务：查最近90天 AI Agent Engineer 新增了哪些技术技能，优先企业招聘官网和招聘平台，只保留多个独立来源支持的结果。

## 阶段结果

- TASK_UNDERSTANDING: **PASS** (490393 ms)
- SEARCH_PLANNING: **PASS** (490393 ms)
- IQS_SEARCH: **PASS** (490394 ms)
- FETCH: **PASS** (490394 ms)
- EVIDENCE: **PASS** (490394 ms)
- LLM_EXTRACTION: **PASS** (490394 ms)
- VALIDATION: **PASS** (490394 ms)
- KNOWLEDGE_GATE: **PASS** (490394 ms)
- POSTGRES_PERSISTENCE: **NOT_REACHED** (490394 ms)
- KNOWLEDGE_VERSION: **NOT_REACHED** (490394 ms)
- OUTBOX: **NOT_REACHED** (490394 ms)

## 真实 Search URLs

- https://m.ncss.cn/student/jobs/2Y75wRPQgGPqvhXMvLbCKw/detail.html
- https://maimai.cn/article/detail?efid=vc9OaHnuG6j4Yh1kmaTPnQ&fid=1910663726
- https://jobs.bytedance.com/campus/position/7668701836570806581/detail?recomId=688c7dbb-9779-11f1-8ee9-a2af09437dae&sourceJobId=7595096815294695685&spread=QKGYTVA
- https://zhipu-ai.jobs.feishu.cn/index/m/position/detail/7604778071057697074
- https://jobs.bytedance.com/experienced/position/7599598898747656453/detail
- https://m.ncss.cn/student/jobs/2Y75wRPQgGPqvhXMvLbCKw/detail.html
- https://maimai.cn/article/detail?efid=vc9OaHnuG6j4Yh1kmaTPnQ&fid=1910663726
- https://jobs.bytedance.com/campus/position/7668701836570806581/detail?recomId=688c7dbb-9779-11f1-8ee9-a2af09437dae&sourceJobId=7595096815294695685&spread=QKGYTVA
- https://zhipu-ai.jobs.feishu.cn/index/m/position/detail/7604778071057697074
- https://job.toutiao.com/campus/position/7600284929716865333/detail?recomId=e35ecf7f-168c-11f1-b6e5-00163e075c0f&referral_code=WX8RFGE&sourceJobId=7593208551822690565
- https://m.ncss.cn/student/jobs/2Y75wRPQgGPqvhXMvLbCKw/detail.html
- https://blog.csdn.net/2301_76168381/article/details/163888530
- https://maimai.cn/article/detail?efid=vc9OaHnuG6j4Yh1kmaTPnQ&fid=1910663726
- https://zhipu-ai.jobs.feishu.cn/index/m/position/detail/7604778071057697074
- https://m.ncss.cn/student/jobs/QechnHfyB7M1kY16saUWzc/detail.html

## Fetched Documents

- AI Agent开发工程师招聘: https://maimai.cn/article/detail?efid=vc9OaHnuG6j4Yh1kmaTPnQ&fid=1910663726
- 2026年AI Agent工程师成企业新宠，掌握这些技能就能月入30万+？速收藏！: https://blog.csdn.net/2301_76168381/article/details/163888530
- AI Agent开发工程师 - Commercial AI: https://jobs.bytedance.com/campus/position/7668701836570806581/detail?recomId=688c7dbb-9779-11f1-8ee9-a2af09437dae&sourceJobId=7595096815294695685&spread=QKGYTVA
- AI Agent算法实习生-国际电商: https://job.toutiao.com/campus/position/7600284929716865333/detail?recomId=e35ecf7f-168c-11f1-b6e5-00163e075c0f&referral_code=WX8RFGE&sourceJobId=7593208551822690565
- Agent算法工程师-AI Platform: https://jobs.bytedance.com/experienced/position/7599598898747656453/detail
- AI院-Agent开发工程师: https://zhipu-ai.jobs.feishu.cn/index/m/position/detail/7604778071057697074
- agent工程师（校招）: https://m.ncss.cn/student/jobs/2Y75wRPQgGPqvhXMvLbCKw/detail.html
- agent工程师（校招）: https://m.ncss.cn/student/jobs/QechnHfyB7M1kY16saUWzc/detail.html

## Evidence

- ev_ce442598671b4eb6a008a8f5a20ba06e: 2026年AI Agent工程师成企业新宠，掌握这些技能就能月入30万+？速收藏！-CSDN博客 2026年AI Agent工程师成企业新宠，掌握这些技能就能月入30万+？速收藏！ 最新推荐文章于 2026-08-20 14:13:04 发布 原创 最新推荐文章于 2026-08-20 14:13:04 发布 · 357 阅读 · 4 · 3 · 本内容遵循CC 4.0 BY-SA版权协议 版权声明：本文为博主原创文章，遵循 CC 4.0 BY-SA 版权协议，转载请附上原文出处链接和本声明。 GEO检测 · 收录于 当前文章被以下社区和专栏收录： 本文基于2026年全球及中国数十家企业真实招聘信息，揭示AI Agent工程师岗位的爆发式增长趋势。文章指出，企业对AI的需求已从单纯的大模型应用转向能自主完成工作的智能系统，Agent岗位年增长率约280%，全球招聘岗位近9万个。高薪背后，企业更看重候选人的系统设计、工程实践能力，而非简单的Prompt Engineering。掌握Agent工作流设计、任务规划、长期记忆管理、工具调用及生产环境异常处理等技能，是成为抢手AI Agent工程师的关键。 💡导读 如果你最近打开招聘网站，会发现一个有趣的现象： 去年还在招聘「LLM 工程师」「AIGC 工程师」的企业，今年纷纷换成了另一个岗位名称——AI Agent 工程师。 从互联网大厂到金融、医疗、汽车、咨询等传统行业，越来越多企业开始组建自己的 Agent 团队。 那么，一个问题随之而来： 企业到底需要什么样的 AI Agent 工程师？ 很多人以为答案是： 会 Fine-tuning 会 Prompt Engineering 会调用 OpenAI API 但当我们整理分析全球数十家企业的真实招聘信息后，答案却完全不同。 AI Agent，已经从“热门概念”变成了“正式岗位” 过去几年，AI 行业几乎每隔几个月都会诞生一个新的热门词汇。 2023 年，人们讨论的是 ChatGPT。 2024 年，讨论的是 RAG、Fine-tuning 和 AI Copilot。 到了 2025 年，Agent 成为社区最热门的话题。 而进入 2026 年，一个更加明显的变化发生了——Agent 不再只是技术社区里的热门概念，而是真正成为企业招聘体系中的独立岗位。 根据我们统计的全球招聘数据，截至 2026 年中： AI Agent 相关岗位年增长率约 280% 全球公开招聘岗位接近 9 万个 招聘主体已经从 AI 创业公司扩展到银行、保险、医疗、制造、汽车、咨询等传统行业 这意味着，企业对 AI 的需求已经发生了根本性的变化。 过去，企业希望拥有一个“能回答问题的大模型”。 今天，企业希望拥有的是能够自主完成工作的 AI 员工。 而 Agent，正是连接大模型能力与企业业务流程的关键。 AI Agent 正在进入每一个行业 如果你认为 AI Agent 只是互联网公司的需求，那可能已经落后于市场。 从招聘信息来看，目前最积极招聘 Agent 工程师的，除了 OpenAI、Anthropic 等 AI 公司，还有： 字节跳动（Coze、火山方舟） 阿里云 美团 奔驰（Mercedes-Benz） Citi GlobalLogic Cognizant 凯捷咨询 云从科技 patsnap 鼎捷软件 更值得关注的是，银行、保险、医疗、制造业和咨询公司正在快速加入。 原因其实并不复杂。 过去，一个客服系统只能回答问题。 现在，一个 Agent 可以： 自动查询订单 调用 ERP 系统 调用 CRM 编写邮件 调用数据库 安排会议 分析报表 调用企业内部 API 完成审批流程 对于企业来说，它已经不只是一个聊天机器人，而是一位能够真正参与业务流程的数字员工。 这也是为什么越来越多企业开始组建专门的 Agent 团队，而不是把相关工作交给传统算法工程师。 高薪背后，企业到底愿意为 AI Agent 工程师付出多少？ 招聘需求快速增长，也直接推动了薪资水平的提升。 根据公开招聘数据整理，2026 年不同地区的薪资水平大致如下： 地区 岗位 年薪水平 🇺🇸 美国 初级 Agent Engineer 12–16 万美元 🇺🇸 美国 中级 Agent Engineer 16–22 万美元 🇺🇸 美国 Staff / Principal 22–30 万美元以上 🇨🇳 中国 Agent 开发工程师 30–90 万人民币/年 🇨🇳 中国 Agent 架构师 / 技术负责人 80–160 万人民币/年 对于一些头部 AI 创业公司，包含股票后的总包（Total Compensation）甚至能够达到 40–50 万美元。 当然，高薪意味着更高的要求。 企业已经不再满足于候选人“了解大模型”或“会写 Prompt”。 真正决定薪资水平的，是能否构建一个稳定、可靠、可上线运行的 Agent 系统。 在绝大多数招聘 JD 中，企业真正关心的并不是某个具体框架，而是你是否具备以下几类能力： 是否能够设计一个完整的 Agent 工作流？ 是否理解任务规划（Planning）和执行（Execution）的边界？ 是否知道如何管理长期记忆（Memory）？ 是否能够构建可靠的工具调用（Tool Use）？ 是否能够通过评测（Evaluation）持续优化 Agent 的质量？ 是否能够处理生产环境中的异常、重试、超时和成本控制？ 真正决定一个 AI Agent 工程师价值的，是背后的系统设计能力和工程实践能力。 这也是为什么很多招聘 JD 会特别强调： 深入理解框架原理，而不仅仅是会调用 API。 企业真正需要的，不是“会写 Prompt”的人 很多人进入 AI Agent 领域时，会把主要精力放在 Prompt Engineering 上。 这当然重要，但已经远远不够。 今天的企业更关心的是另一个问题： 如果一个 Agent 明天就要上线，面对真实用户和真实业务，它是否还能稳定运行？ 这意味着，你需要思考的问题包括： 如何减少幻觉？ 如何保证工具调用成功？ 如何设计重试机制？ 如何避免无限循环？ 如何控制 Token 成本？ 如何监控每一次调用？ 如何评估 Agent 是否真的完成了任务？ 这些问题，已经超出了 Prompt Engineering 的范畴。 它们属于软件工程、系统设计和 AI 工程化的能力。 而这，也正是 2026 年 AI Agent 工程师与传统 AI 开发者之间最大的区别。 小结 AI Agent 的爆发，并不是一次新的技术热点，而是企业软件开发模式的一次升级。 越来越多公司不再满足于“拥有一个模型”，而是希望拥有一个能够理解任务、调用工具、完成流程、持续优化的智能系统。 因此，企业招聘的重点，也从“会不会模型”转向了“能不能交付系统”。 下一部分，我们将进一步拆解：企业到底在招聘哪些 AI Agent 岗位？不同岗位之间的职责和能力要求有什么区别？ 如何学习大模型 AI ？ 由于新岗位的生产效率，要优于被取代岗位的生产效率，所以实际上整个社会的生产效率是提升的。 但是具体到个人，只能说是： “最先掌握AI的人，将会比较晚掌握AI的人有竞争优势”。 这句话，放在计算机、互联网、移动互联网的开局时期，都是一样的道理。 我在一线科技企业深耕十二载，见证过太多因技术卡位而跃迁的案例。那些率先拥抱 AI 的同事，早已在效率与薪资上形成代际优势，我意识到有很多经验和知识值得分享给大家，也可以通过我们的能力和经验解答大家在大模型的学习中的很多困惑。我们整理出这套 AI 大模型突围资料包 ： ✅ 从零到一的 AI 学习路径图 ✅ 大模型调优实战手册（附医疗/金融等大厂真实案例） ✅ 百度/阿里专家闭门录播课 ✅ 大模型当下最新行业报告 ✅ 真实大厂面试真题 ✅ 2026 最新岗位需求图谱 所有资料 ⚡️ ，朋友们如果有需要 《AI大模型入门+进阶学习资源包》 ， 下方扫码获取 ~ ① 全套AI大模型应用开发视频教程 （包含 提示工程、RAG、LangChain、Agent、模型微调与部署、DeepSeek 等技术点） ② 大模型系统化学习路线 作为学习AI大模型技术的新手，方向至关重要。 正确的学习路线可以为你节省时间，少走弯路；方向不对，努力白费。这里我给大家准备了一份 最科学最系统的学习成长路线图和学习规划 ，带你从零基础入门到精通！ ③ 大模型学习书籍&文档 学习AI大模型离不开书籍文档，我精选了一系列大模型技术的书籍和学习文档（电子版），它们由 领域内的顶尖专家撰写 ，内容全面、深入、详尽，为你学习大模型提供坚实的理论基础。 ④ AI大模型最新行业报告 2025最新行业报告，针对 不同行业的现状、趋势、问题、机会 等进行系统地调研和评估，以了解哪些行业更适合引入大模型的技术和应用，以及在哪些方面可以发挥大模型的优势。 ⑤ 大模型项目实战&配套源码 学以致用 ，在 项目实战中检验和巩固你所学到的知识 ，同时为你找工作就业和职业发展打下坚实的基础。 ⑥ 大模型大厂面试真题 面试不仅是技术的较量，更需要充分的准备。在你已经掌握了大模型技术之后，就需要开始准备面试，我精心整理了一份大模型面试题库， 涵盖当前面试中可能遇到的各种技术问题，让你在面试中游刃有余 。 以上资料如何领取？ 为什么大家都在学大模型？ 最近科技巨头英特尔宣布裁员2万人，传统岗位不断缩减，但 AI相关技术岗疯狂扩招 ，有3-5年经验，大厂薪资就能给到 50K*20薪！ 不出1年，“有AI项目经验”将成为投递简历的门槛。 风口之 (https://blog.csdn.net/2301_76168381/article/details/163888530)
- ev_b1bb6e73611b49019520eaa1c1f19804: {"tenant_info":{"application_success":"//lf3-cdn-tos.bytescm.com/obj/eden-cn/lprupeh7nupfuhsbd/school/success_with_logo.png","disabledFacebook":"false","mobile_background":"https://lf3-cdn-tos.bytescm.com/obj/ttfe/atsx/Lark20190806-145804-ch_1568786794466.png","mobile_complete_link":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/mobile_complete_link_1576466282101.png","mobile_logo":"https://lf3-cdn-tos.bytescm.com/obj/ttfe/atsx/Lark20190730-174850_1568786794036.png","mobile_no_application":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/mobile_no_application_1576466282199.png","mobile_no_position":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/mobile_no_position_1576466282201.png","mobile_position_banner":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/mobile_position_banner_1576466282329.jpg","mobile_slogan":"激发创造，丰富生活","mobile_submit_success":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/mobile_submit_success_1576466282283.png","my_application_background":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/my_application_banner_1577084307047.jpg","name":"字节跳动","network_error":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/page_not_found_img_1576838738168.png","no_application_img":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/no_application_img_1576838738128.png","no_position_img":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/no_position_img_1576838738143.png","page_not_found_img":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/page_not_found_img_1576838738168.png","pc_background":"https://lf3-static.bytednsdoc.com/obj/eden-cn/0eh7lpquhpanuhf/webbuilder3/20250606-161320.jpeg","pc_banner_image_list":"https://lf3-static.bytednsdoc.com/obj/eden-cn/0eh7lpquhpanuhf/20250514-145448.png, https://lf3-static.bytednsdoc.com/obj/eden-cn/0eh7lpquhpanuhf/webbuilder3/20250527-1731011.jpeg, https://lf3-static.bytednsdoc.com/obj/eden-cn/0eh7lpquhpanuhf/webbuilder3/20250527-173110.jpeg","pc_banner_link_list":"https://jobs.bytedance.com/experienced/position?keywords=%E7%94%9F%E6%B4%BB%E6%9C%8D%E5%8A%A1\u0026category=6704215882479962371%2C6704215882438019342%2C6704215908782442766%2C6704215955154667787%2C6704215961064442123%2C6704216001937934599%2C6704216057269192973%2C6704216853931100430%2C6704217437631416580%2C6704219199050352903%2C6709824273306880267%2C6850051246221429006%2C6863074795655792910%2C6704215864629004552%2C6704215864591255820%2C6704215924712409352%2C6704216224387041544%2C6709824272514156812%2C6704216194292910348%2C6704216380595505421%2C6704216925762750724%2C6709824272627403020%2C6709824272996501772%2C6709824273332046088%2C6709824273608870155%2C6850051246036879630%2C6704215901438216462%2C6704215901392079117%2C6704216021651163395%2C6704216386178124040%2C6704216430973290760%2C6704216870330829070%2C6704216950135851275%2C6704217388763580683\u0026location=\u0026project=\u0026type=\u0026job_hot_flag=\u0026current=1\u0026limit=10\u0026functionCategory=\u0026tag=\u0026spread=BBD2TC4, https://jobs.bytedance.com/experienced/position?keywords=%E7%AD%8B%E6%96%97%E4%BA%91\u0026spread=D7Z6UGA, https://jobs.bytedance.com/experienced/position?keywords=%E5%A4%9A%E6%A8%A1%E6%80%81%E5%A4%A7%E6%A8%A1%E5%9E%8B%E7%AE%97%E6%B3%95%E5%B7%A5%E7%A8%8B%E5%B8%88-BandAI\u0026category=\u0026location=\u0026project=\u0026type=\u0026job_hot_flag=\u0026current=1\u0026limit=10\u0026functionCategory=\u0026tag=\u0026spread=SB95MSA","pc_logo":"https://lf3-cdn-tos.bytescm.com/obj/ttfe/atsx/pc-logo-cn_1568786794220.png","pc_slogan":"激发创造，丰富生活","portal_domain":"job.toutiao.com","portal_resume_page_uri":"/mainland/resume/edit","resume_background":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/my_resume_banner_1577084307030.jpg","resume_view_background":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/my_resume_banner_1577084307030.jpg","shark_v2":"true","tenant_id_md5":"7cc252d49a28042313bc3b8f24d4d56a","tenant_name":"ByteDance","uploading_img":"//lf3-cdn-tos.bytescm.com/obj/ttfe/ATSX/uploading_img_1578456128893.png","use_v2_detail":"true","work_filter_name":"工作地点"},"website_info":{"id":"6792941915638843655","name":{"zh_cn":"中文招聘官网（原招聘首页）","en_us":"Rec (https://jobs.bytedance.com/experienced/position/7599598898747656453/detail)
- ev_aad573f7e9d94d58bce1653310d29acc: AI院-Agent开发工程师 - 加入北京智谱华章科技有限公司 --> --> --> (https://zhipu-ai.jobs.feishu.cn/index/m/position/detail/7604778071057697074)
- ev_dcfb9635f8ca46ff99ec169e6b82f3fa: agent工程师（校招）-国家大学生就业服务平台 | 全国 【切换】 求职者登录/注册 用人单位登录/注册 管理用户登录 首页 毕业生 职位信息 就业指导 专场招聘 重点领域 联合招聘 实习岗位 去向登记 应征入伍 风险提示 宏志助航 资讯动态 就业资讯 就业政策 就业杂志 青年驿站 提示：国家大学生就业服务平台提醒您注意甄别违法、虚假、高风险招聘信息，警惕索要隐私信息的行为。在投递简历前务必提前确认企业资质与职位真实性，若遇到诈骗、泄露个人隐私等情况，请向我们投诉举报。 agent工程师（校招） [ 全职 ] —— 神州数码系统集成服务有限公司招聘agent工程师（校招） 收藏 取消 举报 分享给朋友 分享 16k-20k | 本科及以上 | 招聘 10 人 08-22 15:02 更新 专业不限 来源： 国家大学生就业服务平台 全国 投递简历 职位详情 【工作职责】 1、负责AI Agent系统的需求分析、架构设计与核心模块开发，包括任务规划、工具调用、多轮对话管理、记忆机制及自主决策能力实现； 2、基于大语言模型（LLM）构建可扩展、高可用的Agent应用，完成Prompt工程优化、RAG增强、Function Calling集成及Agent编排框架开发； 3、与产品研发、项目交付团队协同推进Agent在业务场景（软件工艺开发如需求、设计、开发、测试等内部提效工具等）中的落地部署与迭代优化； 【任职资格】 1、计算机科学、人工智能、软件工程或相关专业，有AI应用或Agent系统开发经验者优先； 2、熟练掌握Python，熟悉主流AI开发框架（如LangChain、LlamaIndex、AutoGen、Semantic Kernel等）； 3、具备扎实的算法与数据结构基础，熟悉RESTful API设计、异步编程、分布式任务调度及常见中间件（Redis、MQ等）的应用； 4、具备优秀的逻辑思维、问题解决能力与跨团队协作意识，对AI技术发展保持持续关注与实践热情。 面试评价 查看该公司全部评价 扫码快速投递简历 神州数码系统集成服务有限公司 9e8b5890a65f4b4c9baf6916028ac5c0 系统标签 --> 所属行业 计算机软件 涉及领域 计算机软件 [计算机软件] 公司性质 外商独资/外企代表处 公司规模 5000以上 公司网址 http://www.dcits.com 所在地址 北京市海淀区西北旺东路10号院东区18号楼5层101-501 该公司其他职位 全部 看了该职位的人还会看 更多 投诉 举报 意见 反馈 × 简历投递确认 您正在投递 中国人民银行 的 职位 到岗时间： （求职期望） 您已上传附件简历，投递时会发给用人单位 国家大学生就业服务平台提醒您注意甄别违法、虚假、高风险招聘信息，警惕索要隐私信息的行为。在投递简历前务必提前确认企业资质与职位真实性，若遇到诈骗、泄露个人隐私等情况，请向我们投诉举报。 简历微调 直接投递 × 简历无法投递 您的简历完整度还不够，无法投递该职位，请先去完善简历。 完善简历 取消投递 false false × 提示 收藏失败。 确定 × 提示 举报失败。 确定 × 提示 投递成功。 确定 × 提示 投递成功。 确定 × 提示 您将要离开国家大学生就业服务平台，进入 投递个人简历，请保护好个人隐私安全。 您将要离开国家大学生就业服务平台，进入 就业网站投递，跳转网站可能存在投递限制，请注意。 确认 × 提示 您将要离开国家大学生就业服务平台，进入 投递个人简历，请保护好个人隐私安全。 您将要离开国家大学生就业服务平台，进入 就业网站投递，跳转网站可能存在投递限制，请注意。 确认 false false × 提示 确定 × 提示 反馈成功，工作人员会尽快给您回复。 确定 × 切换就业网站 亲爱的用户： 切换分站 并登录后，将为您提供更准确的个性化职位推荐 国家大学生就业服务平台： 就业资源的完全网罗，不放过一个好职位 国家大学生就业服务平台 省级就业网： 省内优质就业资源的集合 省份 北京市 天津市 河北省 山西省 内蒙古自治区 辽宁省 吉林省 黑龙江省 上海市 江苏省 浙江省 安徽省 福建省 江西省 山东省 河南省 湖北省 湖南省 广东省 广西壮族自治区 海南省 重庆市 四川省 贵州省 云南省 西藏自治区 陕西省 甘肃省 青海省 宁夏回族自治区 新疆维吾尔自治区 推荐： 校级就业网： 母校亲选，为你更精准、个性化地推荐职位 省份 北京市 天津市 河北省 山西省 内蒙古自治区 辽宁省 吉林省 黑龙江省 上海市 江苏省 浙江省 安徽省 福建省 江西省 山东省 河南省 湖北省 湖南省 广东省 广西壮族自治区 海南省 重庆市 四川省 贵州省 云南省 西藏自治区 陕西省 甘肃省 青海省 宁夏回族自治区 新疆维吾尔自治区 台湾省 香港特别行政区 澳门特别行政区 --> 推荐： (https://m.ncss.cn/student/jobs/2Y75wRPQgGPqvhXMvLbCKw/detail.html)
- ev_b0a7fb889c8d4f29852ae830a1ef4d62: 职位详情-国家大学生就业服务平台 | 全国 【切换】 求职者登录/注册 用人单位登录/注册 管理用户登录 首页 毕业生 职位信息 就业指导 专场招聘 重点领域 联合招聘 实习岗位 去向登记 应征入伍 风险提示 宏志助航 资讯动态 就业资讯 就业政策 就业杂志 青年驿站 agent工程师（校招） [ 全职 ] —— 神州数码融信软件有限公司太原分公司招聘agent工程师（校招） 15.0 - 20.0 K/月 | 本科及以上 | 招聘 10 人 专业不限 来源： 国家大学生就业服务平台 000000 职位已下线 职位详情 【工作职责】 1、负责AI Agent系统的需求分析、架构设计与核心模块开发，包括任务规划、工具调用、多轮对话管理、记忆机制及自主决策能力实现； 2、基于大语言模型（LLM）构建可扩展、高可用的Agent应用，完成Prompt工程优化、RAG增强、Function Calling集成及Agent编排框架开发； 3、与产品研发、项目交付团队协同推进Agent在业务场景（软件工艺开发如需求、设计、开发、测试等内部提效工具等）中的落地部署与迭代优化； 【任职资格】 1、计算机科学、人工智能、软件工程或相关专业，有AI应用或Agent系统开发经验者优先； 2、熟练掌握Python，熟悉主流AI开发框架（如LangChain、LlamaIndex、AutoGen、Semantic Kernel等）； 3、具备扎实的算法与数据结构基础，熟悉RESTful API设计、异步编程、分布式任务调度及常见中间件（Redis、MQ等）的应用； 4、具备优秀的逻辑思维、问题解决能力与跨团队协作意识，对AI技术发展保持持续关注与实践热情。 神州数码融信软件有限公司太原分公司 系统标签 --> 所属行业 计算机服务（系统/数据/维护/安全） 涉及领域 计算机服务（系统/数据/维护/安全） 公司性质 民营企业 公司规模 100-499人 公司网址 http://www.dcits.com/company/ 所在地址 山西省太原市山西转型综合改革示范区学府产业园南中环街461号中创国际四层聚文创意众创空间第83号工位62693001 投诉 举报 意见 反馈 × 提示 收藏失败。 确定 false false × 提示 确定 × 提示 反馈成功，工作人员会尽快给您回复。 确定 × 切换就业网站 亲爱的用户： 切换分站 并登录后，将为您提供更准确的个性化职位推荐 国家大学生就业服务平台： 就业资源的完全网罗，不放过一个好职位 国家大学生就业服务平台 省级就业网： 省内优质就业资源的集合 省份 北京市 天津市 河北省 山西省 内蒙古自治区 辽宁省 吉林省 黑龙江省 上海市 江苏省 浙江省 安徽省 福建省 江西省 山东省 河南省 湖北省 湖南省 广东省 广西壮族自治区 海南省 重庆市 四川省 贵州省 云南省 西藏自治区 陕西省 甘肃省 青海省 宁夏回族自治区 新疆维吾尔自治区 推荐： 校级就业网： 母校亲选，为你更精准、个性化地推荐职位 省份 北京市 天津市 河北省 山西省 内蒙古自治区 辽宁省 吉林省 黑龙江省 上海市 江苏省 浙江省 安徽省 福建省 江西省 山东省 河南省 湖北省 湖南省 广东省 广西壮族自治区 海南省 重庆市 四川省 贵州省 云南省 西藏自治区 陕西省 甘肃省 青海省 宁夏回族自治区 新疆维吾尔自治区 台湾省 香港特别行政区 澳门特别行政区 --> 推荐： (https://m.ncss.cn/student/jobs/QechnHfyB7M1kY16saUWzc/detail.html)

## Claims

- AI Agent Engineer --ADDED_SKILL--> Agent工作流设计; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 任务规划; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 长期记忆管理; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 工具调用; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 生产环境异常处理; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 评测（Evaluation）; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 重试机制设计; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 超时处理; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 成本控制; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 系统设计能力; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 工程实践能力; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 深入理解框架原理; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> 软件工程; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- AI Agent Engineer --ADDED_SKILL--> AI工程化; evidence=('ev_ce442598671b4eb6a008a8f5a20ba06e',)
- Agent工程师（校招） --REQUIRES--> Python; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> LangChain; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> LlamaIndex; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> AutoGen; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> Semantic Kernel; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> RESTful API设计; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> 异步编程; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> 分布式任务调度; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> Redis; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> MQ; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> Prompt工程优化; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> RAG增强; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> Function Calling集成; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- Agent工程师（校招） --REQUIRES--> Agent编排框架开发; evidence=('ev_dcfb9635f8ca46ff99ec169e6b82f3fa',)
- AI Agent Engineer --REQUIRES--> Task Planning; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Tool Calling; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Multi-turn Dialogue Management; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Memory Mechanism; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Autonomous Decision-Making; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Prompt Engineering; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> RAG; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Function Calling; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Agent Orchestration Framework Development; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Python; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> LangChain; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> LlamaIndex; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> AutoGen; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Semantic Kernel; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> RESTful API Design; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Asynchronous Programming; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Distributed Task Scheduling; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> Redis; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)
- AI Agent Engineer --REQUIRES--> MQ; evidence=('ev_b0a7fb889c8d4f29852ae830a1ef4d62',)

## Accepted / Review Required / Rejected

- Accepted: 0
- Review Required: 47
- Rejected: 0

## LLM Usage / Latency

- {"task_interpreter": {"requests": 1, "input_tokens": 1476, "output_tokens": 3315, "cache_read_tokens": 1408, "cache_write_tokens": 0, "details": {"reasoning_tokens": 2874, "prompt_tokens_details.cached_tokens": 1408, "prompt_cache_hit_tokens": 1408, "prompt_cache_miss_tokens": 68}}, "planner": {"requests": 2, "input_tokens": 1476, "output_tokens": 2664, "cache_read_tokens": 896, "cache_write_tokens": 0, "details": {}}, "extractor": {"requests": 5, "input_tokens": 11146, "output_tokens": 16599, "cache_read_tokens": 0, "cache_write_tokens": 0, "details": {}}}
- total_latency_ms: 490663

## Errors

- https://maimai.cn/article/detail?efid=vc9OaHnuG6j4Yh1kmaTPnQ&fid=1910663726: DynamicKnowledgeError
- https://jobs.bytedance.com/campus/position/7668701836570806581/detail?recomId=688c7dbb-9779-11f1-8ee9-a2af09437dae&sourceJobId=7595096815294695685&spread=QKGYTVA: DynamicKnowledgeError
- https://job.toutiao.com/campus/position/7600284929716865333/detail?recomId=e35ecf7f-168c-11f1-b6e5-00163e075c0f&referral_code=WX8RFGE&sourceJobId=7593208551822690565: DynamicKnowledgeError
