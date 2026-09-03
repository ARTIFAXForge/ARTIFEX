"""Generate the deterministic, privacy-safe XH-202621 acceptance fixture set.

The generated records are synthetic and CC0.  They are intended to verify the
evaluation and pipeline mechanics without committing scraped recruiting text or
personal resume data.  Official performance claims still require a frozen,
human-reviewed real-world holdout described in the accompanying test plan.
"""

from __future__ import annotations

import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


DATASET_ID = "xh-202621-acceptance-v1"
DATASET_VERSION = "1.0.2"
AS_OF_DATE = "2026-08-01"
DEFAULT_OUTPUT = (
    Path(__file__).resolve().parents[2] / "data" / "gold" / "competition_acceptance_v1"
)


def _concept(
    concept_id: str,
    label: str,
    *aliases: str,
    category: str | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": concept_id,
        "label": label,
        "aliases": list(aliases),
    }
    if category is not None:
        result["category"] = category
    return result


ROLES = [
    _concept(
        "role_java_backend",
        "Java后端开发工程师",
        "Java后端工程师",
        "Java Backend Engineer",
    ),
    _concept(
        "role_python_backend",
        "Python后端开发工程师",
        "Python后端工程师",
        "Python Backend Engineer",
    ),
    _concept("role_data_engineer", "数据工程师", "大数据开发工程师", "Data Engineer"),
    _concept(
        "role_ml_engineer", "机器学习工程师", "ML工程师", "Machine Learning Engineer"
    ),
    _concept(
        "role_llm_app_engineer",
        "大模型应用工程师",
        "LLM应用工程师",
        "Generative AI Engineer",
    ),
    _concept(
        "role_frontend_engineer", "前端开发工程师", "Web前端工程师", "Frontend Engineer"
    ),
    _concept(
        "role_cloud_native_engineer",
        "云原生工程师",
        "Kubernetes平台工程师",
        "Cloud Native Engineer",
    ),
    _concept("role_sre", "站点可靠性工程师", "SRE工程师", "Site Reliability Engineer"),
    _concept(
        "role_security_engineer",
        "网络安全工程师",
        "信息安全工程师",
        "Cybersecurity Engineer",
    ),
    _concept(
        "role_iot_embedded_engineer",
        "物联网嵌入式工程师",
        "嵌入式IoT工程师",
        "IoT Embedded Engineer",
    ),
    _concept(
        "role_data_product_manager",
        "数据产品经理",
        "数据平台产品经理",
        "Data Product Manager",
    ),
    _concept(
        "role_cv_engineer",
        "计算机视觉工程师",
        "CV算法工程师",
        "Computer Vision Engineer",
    ),
    _concept(
        "role_ai_agent_reliability",
        "AI智能体可靠性工程师",
        "Agent可靠性工程师",
        "AI Agent Reliability Engineer",
    ),
]

FIELDS = [
    _concept("software_development", "软件开发", "软件工程", "software development"),
    _concept("data_analytics", "数据与分析", "数据工程", "data analytics"),
    _concept("artificial_intelligence", "人工智能", "AI", "artificial intelligence"),
    _concept(
        "it_operations_support", "IT运维与技术支持", "云平台运维", "IT operations"
    ),
    _concept(
        "hardware_electronics", "硬件与电子", "嵌入式硬件", "hardware electronics"
    ),
    _concept("product_management", "产品管理", "产品", "product management"),
]

LEVELS = [
    _concept("intern", "实习", "实习生", "internship"),
    _concept("junior", "初级", "助理", "junior"),
    # 「工程师」是职位名后缀不是级别：登记为别名会把「高级/初级工程师」一律判成中级
    _concept("intermediate", "中级", "intermediate"),
    _concept("senior", "高级", "资深", "senior"),
    _concept("expert", "专家", "主任", "expert"),
]

EDUCATION = [
    _concept("degree_associate", "大专", "专科", "associate degree"),
    _concept("degree_bachelor", "本科", "学士", "bachelor degree"),
    _concept("degree_master", "硕士", "研究生", "master degree"),
    _concept("degree_doctor", "博士", "博士研究生", "doctoral degree"),
]

MATCH_LEVELS = [
    _concept("excellent", "高度匹配", "优秀匹配", "excellent"),
    _concept("good", "较好匹配", "良好匹配", "good"),
    _concept("fair", "一般匹配", "部分匹配", "fair"),
    _concept("poor", "低匹配", "不匹配", "poor"),
]

SKILLS = [
    _concept("skill_java", "Java", "Java语言", "JDK", category="software_development"),
    _concept(
        "skill_spring_boot",
        "Spring Boot",
        "SpringBoot",
        "Spring Boot框架",
        category="software_development",
    ),
    _concept("skill_mysql", "MySQL", "MySQL数据库", category="digital_tools"),
    _concept(
        "skill_rest_api",
        "REST API",
        "RESTful API",
        "REST接口",
        category="software_development",
    ),
    _concept("skill_redis", "Redis", "Redis缓存", category="digital_tools"),
    _concept("skill_kafka", "Kafka", "Apache Kafka", category="infrastructure_network"),
    _concept(
        "skill_kubernetes",
        "Kubernetes",
        "K8s",
        "容器编排",
        category="infrastructure_network",
    ),
    _concept("skill_python", "Python", "Python语言", category="software_development"),
    _concept("skill_fastapi", "FastAPI", "Fast API", category="software_development"),
    _concept(
        "skill_postgresql",
        "PostgreSQL",
        "Postgres",
        "PostgreSQL数据库",
        category="digital_tools",
    ),
    _concept("skill_docker", "Docker", "Docker容器", category="infrastructure_network"),
    _concept("skill_sql", "SQL", "结构化查询语言", category="data_ai"),
    _concept("skill_etl", "ETL", "数据抽取转换加载", category="data_ai"),
    _concept("skill_airflow", "Airflow", "Apache Airflow", category="data_ai"),
    _concept("skill_spark", "Spark", "Apache Spark", category="data_ai"),
    _concept("skill_dbt", "dbt", "data build tool", category="data_ai"),
    _concept(
        "skill_data_warehouse", "数据仓库", "数仓", "Data Warehouse", category="data_ai"
    ),
    _concept("skill_pytorch", "PyTorch", "Torch框架", category="data_ai"),
    _concept(
        "skill_machine_learning",
        "机器学习",
        "ML",
        "Machine Learning",
        category="data_ai",
    ),
    _concept(
        "skill_model_deployment",
        "模型部署",
        "模型服务化",
        "Model Serving",
        category="data_ai",
    ),
    _concept("skill_mlflow", "MLflow", "ML Flow", category="data_ai"),
    _concept(
        "skill_llm", "大语言模型", "LLM", "Large Language Model", category="data_ai"
    ),
    _concept(
        "skill_rag",
        "检索增强生成",
        "RAG",
        "Retrieval Augmented Generation",
        category="data_ai",
    ),
    _concept(
        "skill_vector_database",
        "向量数据库",
        "Vector Database",
        "向量检索库",
        category="data_ai",
    ),
    _concept(
        "skill_prompt_engineering",
        "提示词工程",
        "Prompt Engineering",
        "提示工程",
        category="data_ai",
    ),
    _concept(
        "skill_langgraph", "LangGraph", "Lang Graph", category="software_development"
    ),
    _concept(
        "skill_typescript",
        "TypeScript",
        "TS",
        "Type Script",
        category="software_development",
    ),
    _concept(
        "skill_react", "React", "React.js", "ReactJS", category="software_development"
    ),
    _concept(
        "skill_html_css",
        "HTML与CSS",
        "HTML/CSS",
        "HTML5 CSS3",
        category="software_development",
    ),
    _concept("skill_vite", "Vite", "Vite构建工具", category="digital_tools"),
    _concept(
        "skill_frontend_testing", "前端测试", "Web自动化测试", category="quality_safety"
    ),
    _concept("skill_cypress", "Cypress", "Cypress测试", category="digital_tools"),
    _concept("skill_linux", "Linux", "Linux系统", category="infrastructure_network"),
    _concept(
        "skill_terraform",
        "Terraform",
        "基础设施即代码",
        "IaC",
        category="infrastructure_network",
    ),
    _concept(
        "skill_prometheus",
        "Prometheus",
        "Prometheus监控",
        category="infrastructure_network",
    ),
    _concept("skill_grafana", "Grafana", "Grafana看板", category="digital_tools"),
    _concept("skill_go", "Go", "Golang", category="software_development"),
    _concept(
        "skill_incident_response",
        "故障应急",
        "Incident Response",
        "事故响应",
        category="infrastructure_network",
    ),
    _concept("skill_slo", "SLO", "服务等级目标", category="infrastructure_network"),
    _concept(
        "skill_chaos_engineering",
        "混沌工程",
        "Chaos Engineering",
        category="infrastructure_network",
    ),
    _concept(
        "skill_network_security",
        "网络安全",
        "Network Security",
        category="cybersecurity_privacy",
    ),
    _concept("skill_owasp", "OWASP", "OWASP Top 10", category="cybersecurity_privacy"),
    _concept(
        "skill_vulnerability_testing",
        "漏洞测试",
        "渗透测试",
        "Vulnerability Assessment",
        category="cybersecurity_privacy",
    ),
    _concept(
        "skill_cloud_security",
        "云安全",
        "Cloud Security",
        category="cybersecurity_privacy",
    ),
    _concept(
        "skill_siem", "SIEM", "安全信息与事件管理", category="cybersecurity_privacy"
    ),
    _concept("skill_c", "C语言", "C", category="software_development"),
    _concept("skill_cpp", "C++", "CPP", category="software_development"),
    _concept("skill_mcu", "微控制器", "MCU", "单片机", category="hardware_automation"),
    _concept("skill_rtos", "实时操作系统", "RTOS", category="hardware_automation"),
    _concept(
        "skill_embedded_protocols",
        "嵌入式通信协议",
        "SPI/I2C/UART",
        "SPI I2C UART",
        category="hardware_automation",
    ),
    _concept("skill_mqtt", "MQTT", "MQTT协议", category="infrastructure_network"),
    _concept(
        "skill_embedded_linux",
        "嵌入式Linux",
        "Embedded Linux",
        category="hardware_automation",
    ),
    _concept(
        "skill_product_requirements",
        "需求分析",
        "产品需求分析",
        "Requirements Analysis",
        category="business_finance",
    ),
    _concept(
        "skill_product_roadmap",
        "产品路线图",
        "Product Roadmap",
        category="management_leadership",
    ),
    _concept("skill_data_analysis", "数据分析", "Data Analysis", category="data_ai"),
    _concept("skill_bi", "商业智能", "BI", "Business Intelligence", category="data_ai"),
    _concept("skill_opencv", "OpenCV", "Open CV", category="data_ai"),
    _concept(
        "skill_computer_vision",
        "计算机视觉",
        "CV",
        "Computer Vision",
        category="data_ai",
    ),
    _concept("skill_cuda", "CUDA", "英伟达CUDA", category="hardware_automation"),
    _concept("skill_tensorrt", "TensorRT", "Tensor RT", category="data_ai"),
    _concept("skill_onnx", "ONNX", "开放神经网络交换", category="data_ai"),
    _concept("skill_git", "Git", "版本控制Git", category="digital_tools"),
    _concept(
        "skill_unit_testing", "单元测试", "Unit Testing", category="quality_safety"
    ),
    _concept(
        "skill_opentelemetry",
        "OpenTelemetry",
        "OTel",
        "Open Telemetry",
        category="infrastructure_network",
    ),
    _concept("skill_soap", "SOAP", "SOAP Web Service", category="software_development"),
    _concept(
        "skill_struts", "Struts", "Apache Struts", category="software_development"
    ),
    _concept("skill_xml", "XML", "可扩展标记语言", category="software_development"),
    _concept(
        "skill_agent_evaluation",
        "智能体评测",
        "Agent Evaluation",
        "AI Agent评估",
        category="data_ai",
    ),
    _concept(
        "skill_fault_injection",
        "故障注入",
        "Fault Injection",
        category="quality_safety",
    ),
    _concept(
        "skill_ai_guardrails",
        "AI安全护栏",
        "AI Guardrails",
        "模型护栏",
        category="cybersecurity_privacy",
    ),
    _concept("skill_php", "PHP", "PHP语言", category="software_development"),
]

RESPONSIBILITIES = [
    _concept(
        "resp_backend_api",
        "设计并实现后端接口",
        "开发后端API",
        "Backend API Development",
    ),
    _concept(
        "resp_system_design", "参与服务架构与系统设计", "服务架构设计", "System Design"
    ),
    _concept(
        "resp_code_quality",
        "保障代码质量与可维护性",
        "代码评审和质量保障",
        "Code Quality",
    ),
    _concept(
        "resp_data_pipeline",
        "建设批流数据管道",
        "开发数据流水线",
        "Data Pipeline Engineering",
    ),
    _concept(
        "resp_data_quality",
        "治理并监控数据质量",
        "数据质量治理",
        "Data Quality Management",
    ),
    _concept(
        "resp_data_modeling", "设计数据模型与数仓分层", "数据建模", "Data Modeling"
    ),
    _concept(
        "resp_model_training",
        "训练并评估机器学习模型",
        "模型训练评估",
        "Model Training",
    ),
    _concept(
        "resp_model_deployment",
        "完成模型部署与服务化",
        "模型工程化部署",
        "Model Deployment",
    ),
    _concept(
        "resp_model_monitoring", "监控模型效果与漂移", "模型监控", "Model Monitoring"
    ),
    _concept(
        "resp_rag_system",
        "建设可追溯的RAG系统",
        "检索增强应用开发",
        "RAG System Development",
    ),
    _concept(
        "resp_agent_workflow",
        "编排大模型智能体工作流",
        "Agent工作流编排",
        "Agent Workflow Orchestration",
    ),
    _concept(
        "resp_llm_evaluation", "评测大模型输出质量", "LLM效果评估", "LLM Evaluation"
    ),
    _concept(
        "resp_frontend_ui",
        "实现可访问的前端交互界面",
        "开发Web交互界面",
        "Frontend UI Development",
    ),
    _concept(
        "resp_frontend_architecture",
        "维护前端工程架构与状态流",
        "前端架构建设",
        "Frontend Architecture",
    ),
    _concept(
        "resp_web_quality", "保障Web性能与测试质量", "前端性能和质量保障", "Web Quality"
    ),
    _concept(
        "resp_cluster_operations",
        "维护容器集群与发布平台",
        "Kubernetes集群运维",
        "Cluster Operations",
    ),
    _concept(
        "resp_infrastructure_as_code",
        "以代码管理基础设施",
        "基础设施即代码建设",
        "Infrastructure as Code",
    ),
    _concept(
        "resp_observability",
        "建设指标日志链路观测体系",
        "可观测性平台建设",
        "Observability Engineering",
    ),
    _concept(
        "resp_reliability", "提升线上服务可靠性", "可靠性工程", "Service Reliability"
    ),
    _concept(
        "resp_incident_response",
        "组织故障响应与复盘",
        "事故应急处置",
        "Incident Management",
    ),
    _concept("resp_slo", "制定并跟踪服务等级目标", "SLO治理", "SLO Management"),
    _concept(
        "resp_security_assessment",
        "执行安全评估与风险分析",
        "网络安全评估",
        "Security Assessment",
    ),
    _concept(
        "resp_vulnerability_remediation",
        "推动漏洞修复与验证",
        "漏洞治理",
        "Vulnerability Remediation",
    ),
    _concept(
        "resp_security_monitoring",
        "监测并响应安全事件",
        "安全运营监控",
        "Security Monitoring",
    ),
    _concept(
        "resp_firmware", "开发并维护嵌入式固件", "固件开发", "Firmware Development"
    ),
    _concept(
        "resp_hardware_integration",
        "完成软硬件联调与协议集成",
        "软硬件集成",
        "Hardware Software Integration",
    ),
    _concept(
        "resp_embedded_debugging",
        "定位嵌入式系统故障",
        "嵌入式调试",
        "Embedded Debugging",
    ),
    _concept(
        "resp_product_requirements",
        "调研并定义数据产品需求",
        "数据产品需求管理",
        "Product Requirements",
    ),
    _concept(
        "resp_product_roadmap",
        "规划并推进产品路线图",
        "产品路线规划",
        "Product Roadmap Planning",
    ),
    _concept(
        "resp_metric_analysis",
        "设计指标并验证产品效果",
        "指标体系与效果分析",
        "Metric Analysis",
    ),
    _concept(
        "resp_cv_model",
        "开发计算机视觉模型",
        "视觉算法研发",
        "Computer Vision Modeling",
    ),
    _concept(
        "resp_inference_optimization",
        "优化视觉模型推理性能",
        "推理加速优化",
        "Inference Optimization",
    ),
    _concept(
        "resp_dataset",
        "建设并治理视觉训练数据集",
        "视觉数据集治理",
        "Dataset Engineering",
    ),
    _concept(
        "resp_agent_reliability",
        "验证智能体在长链路任务中的可靠性",
        "Agent可靠性验证",
        "Agent Reliability Validation",
    ),
    _concept(
        "resp_guardrail",
        "设计智能体安全护栏与失败降级",
        "Agent护栏和降级设计",
        "Agent Guardrails",
    ),
    _concept(
        "resp_eval_platform",
        "建设可复现的智能体评测平台",
        "Agent评测平台建设",
        "Agent Evaluation Platform",
    ),
]

SCENARIOS = [
    _concept(
        "scenario_high_concurrency_service",
        "高并发互联网服务",
        "高并发后端",
        "High Concurrency Service",
    ),
    _concept(
        "scenario_fintech_transaction",
        "金融交易系统",
        "支付交易平台",
        "Fintech Transaction",
    ),
    _concept(
        "scenario_enterprise_service",
        "企业级业务系统",
        "企业SaaS",
        "Enterprise Application",
    ),
    _concept(
        "scenario_data_warehouse",
        "企业数据仓库",
        "离线数仓",
        "Enterprise Data Warehouse",
    ),
    _concept(
        "scenario_realtime_analytics",
        "实时数据分析平台",
        "实时分析",
        "Real-time Analytics",
    ),
    _concept(
        "scenario_recommendation", "智能推荐系统", "推荐平台", "Recommendation System"
    ),
    _concept("scenario_industrial_ai", "工业智能质检", "工业AI", "Industrial AI"),
    _concept(
        "scenario_enterprise_knowledge",
        "企业知识问答",
        "企业知识助手",
        "Enterprise Knowledge Assistant",
    ),
    _concept(
        "scenario_customer_agent",
        "智能客服智能体",
        "客服Agent",
        "Customer Service Agent",
    ),
    _concept("scenario_saas_console", "企业SaaS管理台", "SaaS控制台", "SaaS Console"),
    _concept(
        "scenario_data_dashboard", "数据分析看板", "BI看板", "Analytics Dashboard"
    ),
    _concept(
        "scenario_multicloud", "多云基础设施平台", "混合云平台", "Multi-cloud Platform"
    ),
    _concept(
        "scenario_large_cluster",
        "大规模容器集群",
        "生产Kubernetes集群",
        "Large Kubernetes Cluster",
    ),
    _concept(
        "scenario_online_service",
        "核心在线服务",
        "生产在线系统",
        "Production Online Service",
    ),
    _concept(
        "scenario_disaster_recovery", "容灾与故障演练", "灾备演练", "Disaster Recovery"
    ),
    _concept(
        "scenario_finance_security",
        "互联网金融安全",
        "金融网络安全",
        "Finance Cybersecurity",
    ),
    _concept(
        "scenario_cloud_security", "云原生安全", "容器云安全", "Cloud-native Security"
    ),
    _concept("scenario_smart_device", "智能终端设备", "智能硬件", "Smart Device"),
    _concept("scenario_industrial_iot", "工业物联网", "工业IoT", "Industrial IoT"),
    _concept(
        "scenario_data_product",
        "企业数据产品",
        "数据中台产品",
        "Enterprise Data Product",
    ),
    _concept(
        "scenario_business_intelligence",
        "商业智能决策",
        "BI决策",
        "Business Intelligence",
    ),
    _concept(
        "scenario_autonomous_driving",
        "自动驾驶感知",
        "自动驾驶视觉",
        "Autonomous Driving Perception",
    ),
    _concept(
        "scenario_visual_inspection", "机器视觉检测", "视觉质检", "Visual Inspection"
    ),
    _concept(
        "scenario_agent_production",
        "生产级AI智能体",
        "企业Agent生产系统",
        "Production AI Agent",
    ),
]

PROJECTS = [
    _concept(
        "project_order_platform", "高并发订单平台", "订单服务改造", "Order Platform"
    ),
    _concept(
        "project_python_service", "企业知识服务后端", "Python API服务", "Python Service"
    ),
    _concept("project_data_lake", "实时湖仓平台", "数据湖项目", "Lakehouse Platform"),
    _concept("project_model_platform", "模型训练部署平台", "MLOps平台", "ML Platform"),
    _concept("project_rag_assistant", "可追溯RAG助手", "企业知识助手", "RAG Assistant"),
    _concept(
        "project_saas_console", "SaaS运营控制台", "Web管理台", "SaaS Console Project"
    ),
    _concept("project_cloud_platform", "多云交付平台", "容器平台", "Cloud Platform"),
    _concept(
        "project_reliability",
        "核心服务可靠性治理",
        "SRE治理项目",
        "Reliability Program",
    ),
    _concept(
        "project_security_center",
        "安全运营中心",
        "SOC平台",
        "Security Operations Center",
    ),
    _concept("project_edge_gateway", "工业物联网边缘网关", "IoT网关", "Edge Gateway"),
    _concept(
        "project_data_product", "经营分析数据产品", "数据中台产品", "Data Product"
    ),
    _concept(
        "project_vision_inspection", "视觉质检系统", "工业CV项目", "Vision Inspection"
    ),
]


ARCHETYPES = [
    {
        "role": "role_java_backend",
        "field": "software_development",
        "responsibilities": [
            "resp_backend_api",
            "resp_system_design",
            "resp_code_quality",
        ],
        "required": [
            "skill_java",
            "skill_spring_boot",
            "skill_mysql",
            "skill_rest_api",
        ],
        "preferred": ["skill_redis", "skill_kafka", "skill_kubernetes"],
        "scenarios": [
            "scenario_high_concurrency_service",
            "scenario_fintech_transaction",
        ],
        "project": "project_order_platform",
    },
    {
        "role": "role_python_backend",
        "field": "software_development",
        "responsibilities": [
            "resp_backend_api",
            "resp_system_design",
            "resp_code_quality",
        ],
        "required": [
            "skill_python",
            "skill_fastapi",
            "skill_postgresql",
            "skill_rest_api",
        ],
        "preferred": ["skill_redis", "skill_docker", "skill_kubernetes"],
        "scenarios": [
            "scenario_enterprise_service",
            "scenario_high_concurrency_service",
        ],
        "project": "project_python_service",
    },
    {
        "role": "role_data_engineer",
        "field": "data_analytics",
        "responsibilities": [
            "resp_data_pipeline",
            "resp_data_quality",
            "resp_data_modeling",
        ],
        "required": ["skill_sql", "skill_python", "skill_etl", "skill_airflow"],
        "preferred": ["skill_spark", "skill_kafka", "skill_dbt"],
        "scenarios": ["scenario_data_warehouse", "scenario_realtime_analytics"],
        "project": "project_data_lake",
    },
    {
        "role": "role_ml_engineer",
        "field": "artificial_intelligence",
        "responsibilities": [
            "resp_model_training",
            "resp_model_deployment",
            "resp_model_monitoring",
        ],
        "required": [
            "skill_python",
            "skill_pytorch",
            "skill_machine_learning",
            "skill_model_deployment",
        ],
        "preferred": ["skill_mlflow", "skill_docker", "skill_kubernetes"],
        "scenarios": ["scenario_recommendation", "scenario_industrial_ai"],
        "project": "project_model_platform",
    },
    {
        "role": "role_llm_app_engineer",
        "field": "artificial_intelligence",
        "responsibilities": [
            "resp_rag_system",
            "resp_agent_workflow",
            "resp_llm_evaluation",
        ],
        "required": ["skill_python", "skill_llm", "skill_rag", "skill_vector_database"],
        "preferred": [
            "skill_prompt_engineering",
            "skill_langgraph",
            "skill_kubernetes",
        ],
        "scenarios": ["scenario_enterprise_knowledge", "scenario_customer_agent"],
        "project": "project_rag_assistant",
    },
    {
        "role": "role_frontend_engineer",
        "field": "software_development",
        "responsibilities": [
            "resp_frontend_ui",
            "resp_frontend_architecture",
            "resp_web_quality",
        ],
        "required": ["skill_typescript", "skill_react", "skill_html_css", "skill_git"],
        "preferred": ["skill_vite", "skill_frontend_testing", "skill_cypress"],
        "scenarios": ["scenario_saas_console", "scenario_data_dashboard"],
        "project": "project_saas_console",
    },
    {
        "role": "role_cloud_native_engineer",
        "field": "it_operations_support",
        "responsibilities": [
            "resp_cluster_operations",
            "resp_infrastructure_as_code",
            "resp_observability",
        ],
        "required": [
            "skill_linux",
            "skill_kubernetes",
            "skill_docker",
            "skill_terraform",
        ],
        "preferred": ["skill_prometheus", "skill_grafana", "skill_go"],
        "scenarios": ["scenario_multicloud", "scenario_large_cluster"],
        "project": "project_cloud_platform",
    },
    {
        "role": "role_sre",
        "field": "it_operations_support",
        "responsibilities": ["resp_reliability", "resp_incident_response", "resp_slo"],
        "required": [
            "skill_linux",
            "skill_prometheus",
            "skill_slo",
            "skill_incident_response",
        ],
        "preferred": ["skill_kubernetes", "skill_python", "skill_chaos_engineering"],
        "scenarios": ["scenario_online_service", "scenario_disaster_recovery"],
        "project": "project_reliability",
    },
    {
        "role": "role_security_engineer",
        "field": "it_operations_support",
        "responsibilities": [
            "resp_security_assessment",
            "resp_vulnerability_remediation",
            "resp_security_monitoring",
        ],
        "required": [
            "skill_network_security",
            "skill_owasp",
            "skill_vulnerability_testing",
            "skill_python",
        ],
        "preferred": ["skill_cloud_security", "skill_siem", "skill_kubernetes"],
        "scenarios": ["scenario_finance_security", "scenario_cloud_security"],
        "project": "project_security_center",
    },
    {
        "role": "role_iot_embedded_engineer",
        "field": "hardware_electronics",
        "responsibilities": [
            "resp_firmware",
            "resp_hardware_integration",
            "resp_embedded_debugging",
        ],
        "required": ["skill_c", "skill_cpp", "skill_mcu", "skill_rtos"],
        "preferred": ["skill_embedded_protocols", "skill_mqtt", "skill_embedded_linux"],
        "scenarios": ["scenario_smart_device", "scenario_industrial_iot"],
        "project": "project_edge_gateway",
    },
    {
        "role": "role_data_product_manager",
        "field": "product_management",
        "responsibilities": [
            "resp_product_requirements",
            "resp_product_roadmap",
            "resp_metric_analysis",
        ],
        "required": [
            "skill_product_requirements",
            "skill_product_roadmap",
            "skill_sql",
            "skill_data_analysis",
        ],
        "preferred": ["skill_bi", "skill_python", "skill_data_warehouse"],
        "scenarios": ["scenario_data_product", "scenario_business_intelligence"],
        "project": "project_data_product",
    },
    {
        "role": "role_cv_engineer",
        "field": "artificial_intelligence",
        "responsibilities": [
            "resp_cv_model",
            "resp_inference_optimization",
            "resp_dataset",
        ],
        "required": [
            "skill_python",
            "skill_pytorch",
            "skill_opencv",
            "skill_computer_vision",
        ],
        "preferred": ["skill_cuda", "skill_tensorrt", "skill_onnx"],
        "scenarios": ["scenario_autonomous_driving", "scenario_visual_inspection"],
        "project": "project_vision_inspection",
    },
]


CONCEPTS = {
    "role": ROLES,
    "field": FIELDS,
    "level": LEVELS,
    "education": EDUCATION,
    "match_level": MATCH_LEVELS,
    "skill": SKILLS,
    "responsibility": RESPONSIBILITIES,
    "scenario": SCENARIOS,
    "project": PROJECTS,
}
INDEX = {
    kind: {str(item["id"]): item for item in entries}
    for kind, entries in CONCEPTS.items()
}


def _label(kind: str, concept_id: str, variant: int = 0) -> str:
    entry = INDEX[kind][concept_id]
    options = [entry["label"], *entry.get("aliases", [])]
    return str(options[variant % len(options)])


def _segment_id(case_id: str, key: str) -> str:
    digest = sha256(f"{case_id}:{key}".encode()).hexdigest()[:16]
    return f"seg_{digest}"


def _jsonl(records: Iterable[Mapping[str, Any]]) -> str:
    return "".join(
        json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        for record in records
    )


def _format_jd(segments: list[dict[str, str]], variant: int) -> str:
    lines = [segment["text"] for segment in segments]
    mode = variant % 10
    if mode == 1:
        return "<section><p>" + "</p><p>".join(lines) + "</p></section>"
    if mode == 2:
        return "Job Description / 岗位说明\n" + "\n".join(lines)
    if mode == 3:
        return "加入我们，共建行业领先平台！\n" + "\n\n".join(lines + [lines[1]])
    if mode == 4:
        return " | ".join(lines)
    if mode == 5:
        return "【职责与要求】\n- " + "\n- ".join(lines)
    if mode == 6:
        return "\n".join(lines[:3] + [lines[-1]] + lines[3:-1])
    if mode == 7:
        return "\n• ".join(["岗位信息", *lines])
    if mode == 8:
        return "\n".join([lines[5], lines[0], *lines[1:5], lines[6]])
    if mode == 9:
        return "；".join(lines)
    return "\n".join(lines)


def _jd_cases() -> tuple[
    list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]
]:
    inputs: list[dict[str, Any]] = []
    expected_records: list[dict[str, Any]] = []
    predictions: list[dict[str, Any]] = []
    case_number = 0
    level_ids = [str(item["id"]) for item in LEVELS]
    for role_index, archetype in enumerate(ARCHETYPES):
        for variant in range(10):
            case_number += 1
            case_id = f"jd_{case_number:03d}"
            level_id = level_ids[(role_index + variant) % len(level_ids)]
            scenario_id = archetype["scenarios"][variant % 2]
            preferred_ids = list(archetype["preferred"])
            title_segment = {
                "segment_id": _segment_id(case_id, "title"),
                "segment_type": "title",
                "text": (
                    f"岗位：{_label('role', archetype['role'], variant)}；"
                    f"职级：{_label('level', level_id, variant)}；"
                    f"方向：{_label('field', archetype['field'], variant)}。"
                ),
            }
            responsibility_segments = [
                {
                    "segment_id": _segment_id(case_id, f"responsibility_{index}"),
                    "segment_type": "responsibility",
                    "text": f"职责{index + 1}：{_label('responsibility', concept_id, variant)}。",
                }
                for index, concept_id in enumerate(archetype["responsibilities"])
            ]
            required_segment = {
                "segment_id": _segment_id(case_id, "required"),
                "segment_type": "requirement",
                "text": "必备技能："
                + "、".join(
                    _label("skill", concept_id, variant)
                    for concept_id in archetype["required"]
                )
                + "。",
            }
            preferred_segment = {
                "segment_id": _segment_id(case_id, "preferred"),
                "segment_type": "preferred",
                "text": "加分技能："
                + "、".join(
                    _label("skill", concept_id, variant + 1)
                    for concept_id in preferred_ids
                )
                + "。",
            }
            scenario_segment = {
                "segment_id": _segment_id(case_id, "scenario"),
                "segment_type": "scenario",
                "text": f"典型应用场景：{_label('scenario', scenario_id, variant)}。",
            }
            noise_segment = {
                "segment_id": _segment_id(case_id, "noise"),
                "segment_type": "body",
                "text": "说明：本岗位不要求PHP，候选人无需逐字复述岗位说明。",
            }
            segments = [
                title_segment,
                *responsibility_segments,
                required_segment,
                preferred_segment,
                scenario_segment,
                noise_segment,
            ]
            challenge_tags = [
                ["clean", "structured"],
                ["html", "markup_noise"],
                ["bilingual", "title_alias"],
                ["duplicate_text", "marketing_noise"],
                ["single_line", "abbreviation"],
                ["bullet_list", "required_preferred"],
                ["negation", "reordered_sections"],
                ["unicode_bullets", "punctuation"],
                ["context_first", "reordered_sections"],
                ["compact", "semicolon_dense"],
            ][variant]
            inputs.append(
                {
                    "case_id": case_id,
                    "title": _label("role", archetype["role"], variant),
                    "dataset_split": "acceptance",
                    "source": {
                        "source_id": f"synthetic_board_{(case_number - 1) % 4 + 1}",
                        "source_type": "synthetic_job_board",
                        "license": "CC0-1.0",
                        "collected_at": f"2026-0{(case_number - 1) % 8 + 1}-15T08:00:00Z",
                        "uri": f"urn:artifex:synthetic:jd:{case_id}",
                    },
                    "raw_text": _format_jd(segments, variant),
                    "segments": segments,
                    "challenge_tags": challenge_tags,
                }
            )
            evidence = {
                "normalized_title": [title_segment["segment_id"]],
                "field": [title_segment["segment_id"]],
                "level": [title_segment["segment_id"]],
                scenario_id: [scenario_segment["segment_id"]],
            }
            evidence.update(
                {
                    concept_id: [segment["segment_id"]]
                    for concept_id, segment in zip(
                        archetype["responsibilities"],
                        responsibility_segments,
                        strict=True,
                    )
                }
            )
            evidence.update(
                {
                    concept_id: [required_segment["segment_id"]]
                    for concept_id in archetype["required"]
                }
            )
            evidence.update(
                {
                    concept_id: [preferred_segment["segment_id"]]
                    for concept_id in preferred_ids
                }
            )
            expected_records.append(
                {
                    "case_id": case_id,
                    "expected": {
                        "normalized_title_id": archetype["role"],
                        "field": archetype["field"],
                        "level": level_id,
                        "responsibility_ids": list(archetype["responsibilities"]),
                        "required_skill_ids": list(archetype["required"]),
                        "preferred_skill_ids": preferred_ids,
                        "application_scenario_ids": [scenario_id],
                        "evidence": evidence,
                    },
                    "annotation": {
                        "status": "synthetic_gold",
                        "review_required_for_official_claim": True,
                    },
                }
            )
            prediction_skills: list[dict[str, Any]] = []
            for requirement_type, segment, concept_ids in (
                ("required", required_segment, archetype["required"]),
                ("preferred", preferred_segment, preferred_ids),
            ):
                for concept_index, concept_id in enumerate(reversed(concept_ids)):
                    entry = INDEX["skill"][concept_id]
                    prediction_skills.append(
                        {
                            "name": _label(
                                "skill", concept_id, variant + concept_index + 1
                            ),
                            "category": entry["category"],
                            "requirement_type": requirement_type,
                            "weight": 0.8 if requirement_type == "required" else 0.5,
                            "confidence": 0.95,
                            "evidence_segment_ids": [segment["segment_id"]],
                        }
                    )
            predictions.append(
                {
                    "case_id": case_id,
                    "prediction": {
                        "schema_version": "1.3.0",
                        "normalized_title": _label(
                            "role", archetype["role"], variant + 1
                        ),
                        "normalized_title_confidence": 0.96,
                        "normalized_title_evidence_segment_ids": [
                            title_segment["segment_id"]
                        ],
                        "field": archetype["field"],
                        "field_confidence": 0.95,
                        "field_evidence_segment_ids": [title_segment["segment_id"]],
                        "level": level_id,
                        "level_confidence": 0.95,
                        "level_evidence_segment_ids": [title_segment["segment_id"]],
                        "definition": {
                            "text": (
                                f"负责{_label('scenario', scenario_id, variant + 1)}中的"
                                f"{_label('role', archetype['role'], variant + 2)}工作。"
                            ),
                            "confidence": 0.9,
                            "evidence_segment_ids": [
                                title_segment["segment_id"],
                                scenario_segment["segment_id"],
                            ],
                        },
                        "responsibilities": [
                            {
                                "text": _label(
                                    "responsibility", concept_id, variant + index + 1
                                ),
                                "confidence": 0.94,
                                "evidence_segment_ids": [segment["segment_id"]],
                            }
                            for index, (concept_id, segment) in enumerate(
                                reversed(
                                    list(
                                        zip(
                                            archetype["responsibilities"],
                                            responsibility_segments,
                                            strict=True,
                                        )
                                    )
                                )
                            )
                        ],
                        "skills": prediction_skills,
                        "application_scenarios": [
                            {
                                "text": _label("scenario", scenario_id, variant + 1),
                                "confidence": 0.93,
                                "evidence_segment_ids": [
                                    scenario_segment["segment_id"]
                                ],
                            }
                        ],
                        "overall_confidence": 0.94,
                        "warnings": [],
                    },
                }
            )
    return inputs, expected_records, predictions


def _resume_cases() -> tuple[
    list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]
]:
    inputs: list[dict[str, Any]] = []
    expected_records: list[dict[str, Any]] = []
    predictions: list[dict[str, Any]] = []
    years_by_variant = [0.5, 1.5, 2.5, 3.5, 5.0, 6.0, 8.0, 1.0, 4.0, 7.5]
    degrees = [
        "degree_bachelor",
        "degree_bachelor",
        "degree_master",
        "degree_bachelor",
        "degree_master",
        "degree_bachelor",
        "degree_master",
        "degree_associate",
        "degree_bachelor",
        "degree_doctor",
    ]
    for index in range(100):
        case_id = f"resume_{index + 1:03d}"
        archetype = ARCHETYPES[index % len(ARCHETYPES)]
        variant = index % 10
        years = years_by_variant[variant]
        degree_id = degrees[variant]
        skill_ids = [*archetype["required"], archetype["preferred"][0], "skill_git"]
        skill_ids = list(dict.fromkeys(skill_ids))
        education_segment = {
            "segment_id": _segment_id(case_id, "education"),
            "text": f"教育经历：示例大学，{_label('education', degree_id, variant)}，计算机相关专业。",
        }
        work_segment = {
            "segment_id": _segment_id(case_id, "work"),
            "text": (
                f"工作经历：累计{years:g}年，担任"
                f"{_label('role', archetype['role'], variant)}，"
                f"负责{_label('responsibility', archetype['responsibilities'][0], variant)}。"
            ),
        }
        project_segment = {
            "segment_id": _segment_id(case_id, "project"),
            "text": (
                f"项目经历：{_label('project', archetype['project'], variant)}；"
                f"本人负责{_label('responsibility', archetype['responsibilities'][1], variant + 1)}。"
            ),
        }
        skills_segment = {
            "segment_id": _segment_id(case_id, "skills"),
            "text": "技能："
            + "、".join(_label("skill", skill_id, variant) for skill_id in skill_ids)
            + "。",
        }
        noise_segment = {
            "segment_id": _segment_id(case_id, "noise"),
            "text": "补充：仅旁听过PHP课程，没有项目或工作证据。",
        }
        segments = [
            education_segment,
            work_segment,
            project_segment,
            skills_segment,
            noise_segment,
        ]
        inputs.append(
            {
                "case_id": case_id,
                "dataset_split": "acceptance",
                "as_of_date": AS_OF_DATE,
                "file_name": f"synthetic_resume_{index + 1:03d}.txt",
                "mime_type": "text/plain",
                "privacy": "synthetic_no_pii",
                "raw_text": "\n".join(segment["text"] for segment in segments),
                "segments": segments,
                "challenge_tags": [
                    "skill_alias",
                    "experience_number",
                    "negated_mention",
                ],
            }
        )
        evidence = {skill_id: [skills_segment["segment_id"]] for skill_id in skill_ids}
        expected_records.append(
            {
                "case_id": case_id,
                "expected": {
                    "highest_education_id": degree_id,
                    "work_experience_years_range": [
                        round(max(0.0, years - 0.1), 2),
                        round(years + 0.1, 2),
                    ],
                    "work_role_ids": [archetype["role"]],
                    "project_ids": [archetype["project"]],
                    "skill_ids": skill_ids,
                    "evidence": evidence,
                },
                "annotation": {
                    "status": "synthetic_gold",
                    "review_required_for_official_claim": True,
                },
            }
        )
        predictions.append(
            {
                "case_id": case_id,
                "prediction": {
                    "schema_version": "1.0.0",
                    "education": [
                        {
                            "degree": _label("education", degree_id, variant + 1),
                            "school": "示例大学",
                            "evidence_segment_ids": [education_segment["segment_id"]],
                        }
                    ],
                    "work_experience_years": years,
                    "work_experiences": [
                        {
                            "role": _label("role", archetype["role"], variant + 1),
                            "duration_years": years,
                            "evidence_segment_ids": [work_segment["segment_id"]],
                        }
                    ],
                    "project_experiences": [
                        {
                            "project_name": _label(
                                "project", archetype["project"], variant + 1
                            ),
                            "evidence_segment_ids": [project_segment["segment_id"]],
                        }
                    ],
                    "skills": [
                        {
                            "name": _label(
                                "skill", skill_id, variant + skill_index + 1
                            ),
                            "confidence": 0.95,
                            "evidence_segment_ids": [skills_segment["segment_id"]],
                            "resolution_status": "resolved",
                        }
                        for skill_index, skill_id in enumerate(reversed(skill_ids))
                    ],
                    "overall_confidence": 0.94,
                    "warnings": [],
                },
            }
        )
    return inputs, expected_records, predictions


def _matching_cases(
    resume_expected: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    inputs: list[dict[str, Any]] = []
    expected_records: list[dict[str, Any]] = []
    predictions: list[dict[str, Any]] = []
    level_specs = {
        # 与方案 §5.4 / 真实工作台生成器一致：四个锚点命中 3–4 个为 excellent、2 个 good、
        # 1 个 fair、0 个 poor；此前整整错开一档（4/3/2/1），两套数据的匹配准确率不可比
        "excellent": {"matched": 3, "range": [0.80, 1.00], "score": 0.88},
        "good": {"matched": 2, "range": [0.60, 0.79], "score": 0.69},
        "fair": {"matched": 1, "range": [0.40, 0.59], "score": 0.49},
        "poor": {"matched": 0, "range": [0.00, 0.39], "score": 0.22},
    }
    ordered_levels = ["excellent", "good", "fair", "poor"]
    all_skill_ids = [str(item["id"]) for item in SKILLS if item["id"] != "skill_php"]
    for index, resume_record in enumerate(resume_expected):
        case_id = f"match_{index + 1:03d}"
        expected_resume = resume_record["expected"]
        candidate_skills = list(expected_resume["skill_ids"])
        level = ordered_levels[index % 4]
        spec = level_specs[level]
        matched = candidate_skills[: int(spec["matched"])]
        foreign = [skill for skill in all_skill_ids if skill not in candidate_skills]
        missing = foreign[: 4 - len(matched)]
        target_required = [*matched, *missing]
        target_preferred = foreign[6:8]
        archetype = ARCHETYPES[index % len(ARCHETYPES)]
        inputs.append(
            {
                "case_id": case_id,
                "resume_case_id": resume_record["case_id"],
                "target_job": {
                    "job_version_id": f"jobver_acceptance_{index + 1:03d}",
                    "role_id": archetype["role"],
                    "required_skill_ids": target_required,
                    "preferred_skill_ids": target_preferred,
                    "scenario_ids": [archetype["scenarios"][0]],
                },
                "candidate": {
                    "skill_ids": candidate_skills,
                    "project_ids": expected_resume["project_ids"],
                    "evidence_policy": "only_explicit_resume_evidence",
                },
                "rubric_version": "matching-human-rubric/1.0.0",
            }
        )
        expected_records.append(
            {
                "case_id": case_id,
                "expected": {
                    "match_level": level,
                    "overall_score_range": spec["range"],
                    "matched_skill_ids": matched,
                    "missing_skill_ids": missing,
                },
                "annotation": {
                    "status": "synthetic_gold",
                    "class_basis": (
                        "required skill evidence coverage plus project/scenario evidence; "
                        "unknown information is not treated as contradiction"
                    ),
                    "review_required_for_official_claim": True,
                },
            }
        )
        predictions.append(
            {
                "case_id": case_id,
                "prediction": {
                    "overall_score": spec["score"],
                    "match_level": level,
                    "matched_skills": [
                        {
                            "skill_name": _label(
                                "skill", skill_id, index + item_index + 1
                            ),
                            "match_type": "equivalent" if item_index % 2 else "exact",
                        }
                        for item_index, skill_id in enumerate(reversed(matched))
                    ],
                    "missing_skills": [
                        {
                            "skill_name": _label(
                                "skill", skill_id, index + item_index + 1
                            )
                        }
                        for item_index, skill_id in enumerate(reversed(missing))
                    ],
                    "explanation": "表述可变化；最终判分使用等级、规范技能概念和分数区间。",
                },
            }
        )
    return inputs, expected_records, predictions


def _graph_node(
    node_id: str, node_type: str, label: str, **properties: Any
) -> dict[str, Any]:
    return {
        "node_id": node_id,
        "node_type": node_type,
        "label": label,
        "properties": properties,
    }


def _graph_edge(
    edge_id: str,
    source: str,
    target: str,
    edge_type: str,
    **properties: Any,
) -> dict[str, Any]:
    return {
        "edge_id": edge_id,
        "source": source,
        "target": target,
        "edge_type": edge_type,
        "properties": properties,
    }


def _role_graph_cases() -> dict[str, Any]:
    new_role_skills = [
        "skill_agent_evaluation",
        "skill_fault_injection",
        "skill_ai_guardrails",
        "skill_llm",
        "skill_langgraph",
        "skill_opentelemetry",
    ]
    new_role_responsibilities = [
        "resp_agent_reliability",
        "resp_guardrail",
        "resp_eval_platform",
    ]
    new_skill_sources = {
        "skill_agent_evaluation": ["src_new_1", "src_new_2", "src_new_3"],
        "skill_fault_injection": ["src_new_1", "src_new_2"],
        "skill_ai_guardrails": ["src_new_1", "src_new_3"],
        "skill_llm": ["src_new_1", "src_new_3"],
        "skill_langgraph": ["src_new_1"],
        "skill_opentelemetry": ["src_new_2", "src_new_3"],
    }
    new_responsibility_sources = {
        "resp_agent_reliability": ["src_new_1", "src_new_3"],
        "resp_guardrail": ["src_new_1", "src_new_3"],
        "resp_eval_platform": ["src_new_2", "src_new_3"],
    }
    new_nodes = [
        _graph_node(
            "job_role_ai_agent_reliability",
            "job",
            _label("role", "role_ai_agent_reliability"),
            role_status="new",
            field="artificial_intelligence",
            level="intermediate",
        ),
        *[
            _graph_node(
                f"node_{skill_id}",
                "skill",
                _label("skill", skill_id),
                canonical_skill_id=skill_id,
            )
            for skill_id in new_role_skills
        ],
        *[
            _graph_node(
                f"node_{responsibility_id}",
                "responsibility",
                _label("responsibility", responsibility_id),
                canonical_responsibility_id=responsibility_id,
            )
            for responsibility_id in new_role_responsibilities
        ],
        _graph_node(
            "node_scenario_agent_production",
            "application_scenario",
            _label("scenario", "scenario_agent_production"),
            canonical_scenario_id="scenario_agent_production",
        ),
    ]
    new_edges = [
        *[
            _graph_edge(
                f"edge_new_skill_{index}",
                "job_role_ai_agent_reliability",
                f"node_{skill_id}",
                "requires_skill" if index < 4 else "prefers_skill",
                evidence_source_ids=new_skill_sources[skill_id],
            )
            for index, skill_id in enumerate(new_role_skills)
        ],
        *[
            _graph_edge(
                f"edge_new_resp_{index}",
                "job_role_ai_agent_reliability",
                f"node_{responsibility_id}",
                "has_responsibility",
                evidence_source_ids=new_responsibility_sources[responsibility_id],
            )
            for index, responsibility_id in enumerate(new_role_responsibilities)
        ],
        _graph_edge(
            "edge_new_scenario",
            "job_role_ai_agent_reliability",
            "node_scenario_agent_production",
            "used_in_scenario",
            evidence_source_ids=["src_new_1", "src_new_2"],
        ),
    ]
    new_sources = [
        {
            "source_id": f"src_new_{index}",
            "source_type": source_type,
            "source_name": source_name,
            "uri": f"urn:artifex:synthetic:new-role-source:{index}",
            "collected_at": f"2026-0{index + 1}-10T08:00:00Z",
            "license": "CC0-1.0",
            "trust_level": trust,
            "raw_text": text,
        }
        for index, (source_type, source_name, trust, text) in enumerate(
            [
                (
                    "synthetic_employer_career_page",
                    "企业招聘页A",
                    "high",
                    "招聘Agent可靠性工程师，负责长链路智能体评测、故障注入和安全护栏；要求LLM与LangGraph经验。",
                ),
                (
                    "synthetic_employer_career_page",
                    "企业招聘页B",
                    "high",
                    "AI智能体可靠性岗位：建设可复现评测平台，监控生产Agent，要求智能体评测、OpenTelemetry和故障注入。",
                ),
                (
                    "synthetic_industry_report",
                    "行业需求观察",
                    "medium",
                    "多家企业开始设置AI Agent Reliability Engineer，职责集中在LLM评测、护栏、OpenTelemetry可观测性与失败降级。",
                ),
            ],
            1,
        )
    ]

    java_skills = [
        "skill_java",
        "skill_spring_boot",
        "skill_mysql",
        "skill_kafka",
        "skill_kubernetes",
        "skill_opentelemetry",
    ]
    java_nodes = [
        _graph_node(
            "job_role_java_backend",
            "job",
            _label("role", "role_java_backend"),
            role_status="existing",
            field="software_development",
            level="senior",
            snapshot="2026H1",
        ),
        *[
            _graph_node(
                f"node_{skill_id}",
                "skill",
                _label("skill", skill_id),
                canonical_skill_id=skill_id,
            )
            for skill_id in java_skills
        ],
        _graph_node(
            "node_resp_system_design",
            "responsibility",
            _label("responsibility", "resp_system_design"),
            canonical_responsibility_id="resp_system_design",
        ),
        _graph_node(
            "node_scenario_high_concurrency",
            "application_scenario",
            _label("scenario", "scenario_high_concurrency_service"),
            canonical_scenario_id="scenario_high_concurrency_service",
        ),
    ]
    java_edges = [
        *[
            _graph_edge(
                f"edge_java_skill_{index}",
                "job_role_java_backend",
                f"node_{skill_id}",
                "requires_skill" if index < 4 else "prefers_skill",
                change=(
                    "added"
                    if skill_id in {"skill_kubernetes", "skill_opentelemetry"}
                    else "stable"
                ),
            )
            for index, skill_id in enumerate(java_skills)
        ],
        _graph_edge(
            "edge_java_resp",
            "job_role_java_backend",
            "node_resp_system_design",
            "has_responsibility",
            change="strengthened",
        ),
        _graph_edge(
            "edge_java_scenario",
            "job_role_java_backend",
            "node_scenario_high_concurrency",
            "used_in_scenario",
            change="stable",
        ),
    ]
    baseline_sources = [
        {
            "source_id": "src_java_base_1",
            "window": "2025H1",
            "source_type": "synthetic_employer_career_page",
            "uri": "urn:artifex:synthetic:java:baseline:1",
            "collected_at": "2025-03-15T08:00:00Z",
            "license": "CC0-1.0",
            "raw_text": "Java后端岗位，要求Spring Boot、MySQL、SOAP、XML，熟悉Struts者优先。",
        },
        {
            "source_id": "src_java_base_2",
            "window": "2025H1",
            "source_type": "synthetic_job_board",
            "uri": "urn:artifex:synthetic:java:baseline:2",
            "collected_at": "2025-05-20T08:00:00Z",
            "license": "CC0-1.0",
            "raw_text": "高级Java工程师，负责服务架构；要求Java、Spring Boot、MySQL与XML接口。",
        },
    ]
    current_sources = [
        {
            "source_id": "src_java_current_1",
            "window": "2026H1",
            "source_type": "synthetic_employer_career_page",
            "uri": "urn:artifex:synthetic:java:current:1",
            "collected_at": "2026-03-15T08:00:00Z",
            "license": "CC0-1.0",
            "raw_text": "高级Java后端工程师，要求Spring Boot、MySQL、Kafka与Kubernetes，建设OpenTelemetry可观测链路。",
        },
        {
            "source_id": "src_java_current_2",
            "window": "2026H1",
            "source_type": "synthetic_job_board",
            "uri": "urn:artifex:synthetic:java:current:2",
            "collected_at": "2026-05-20T08:00:00Z",
            "license": "CC0-1.0",
            "raw_text": "Java Backend Engineer：负责高并发微服务架构，必备Kafka，优先K8s和OTel；不再要求Struts。",
        },
        {
            "source_id": "src_java_current_3",
            "window": "2026H1",
            "source_type": "synthetic_industry_report",
            "uri": "urn:artifex:synthetic:java:current:3",
            "collected_at": "2026-06-30T08:00:00Z",
            "license": "CC0-1.0",
            "raw_text": "Java后端需求从传统SOAP/XML栈转向云原生交付，可观测性、Kafka和Kubernetes出现频率上升。",
        },
    ]
    return {
        "schema_version": "role-graph-acceptance/1.0.0",
        "cases": [
            {
                "case_id": "role_graph_new_001",
                "case_type": "new_role_discovery",
                "input": {
                    "known_role_ids": [
                        "role_ml_engineer",
                        "role_sre",
                        "role_llm_app_engineer",
                    ],
                    "sources": new_sources,
                    "cross_source_rule": "至少两个独立来源支持核心职责与技能，未知项不得补全",
                },
                "expected_output": {
                    "classification": "new_role",
                    "role_definition": {
                        "role_id": "role_ai_agent_reliability",
                        "name": _label("role", "role_ai_agent_reliability"),
                        "core_responsibility_ids": new_role_responsibilities,
                        "required_skill_ids": new_role_skills[:4],
                        "preferred_skill_ids": new_role_skills[4:],
                        "application_scenario_ids": ["scenario_agent_production"],
                        "source_ids": [source["source_id"] for source in new_sources],
                        "automatic_gate_status": "accepted",
                    },
                    "graph": {
                        "graph_id": "graph_role_ai_agent_reliability",
                        "snapshot_id": "snapshot_2026H1",
                        "graph_version": "1.0.0",
                        "schema_version": "1.0.0",
                        "job_id": "job_role_ai_agent_reliability",
                        "field": "artificial_intelligence",
                        "view": "skill",
                        "level": "intermediate",
                        "nodes": new_nodes,
                        "edges": new_edges,
                        "legend": {
                            "job": "岗位",
                            "skill": "技能",
                            "responsibility": "职责",
                        },
                    },
                },
            },
            {
                "case_id": "role_graph_existing_001",
                "case_type": "existing_role_update",
                "input": {
                    "role_id": "role_java_backend",
                    "baseline_window": "2025H1",
                    "current_window": "2026H1",
                    "baseline_sources": baseline_sources,
                    "current_sources": current_sources,
                    "cross_source_rule": "变化项至少由两个独立来源支持，否则自动拒绝发布",
                },
                "expected_output": {
                    "classification": "existing_role_update",
                    "role_id": "role_java_backend",
                    "changes": {
                        "added_skill_ids": ["skill_kubernetes", "skill_opentelemetry"],
                        "removed_skill_ids": ["skill_struts"],
                        "strengthened_skill_ids": ["skill_kafka"],
                        "weakened_skill_ids": ["skill_soap", "skill_xml"],
                        "modified_responsibility_ids": ["resp_system_design"],
                        "source_ids": [
                            source["source_id"] for source in current_sources
                        ],
                        "automatic_gate_status": "accepted",
                    },
                    "graph": {
                        "graph_id": "graph_role_java_backend",
                        "snapshot_id": "snapshot_2026H1",
                        "graph_version": "2.0.0",
                        "schema_version": "1.0.0",
                        "job_id": "job_role_java_backend",
                        "field": "software_development",
                        "view": "skill",
                        "level": "senior",
                        "nodes": java_nodes,
                        "edges": java_edges,
                        "legend": {
                            "added": "新增",
                            "strengthened": "增强",
                            "stable": "稳定",
                        },
                    },
                },
            },
        ],
    }


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # 固定 LF：Windows 上按平台换行写出会让清单哈希与仓库文件不一致
    path.write_text(content, encoding="utf-8", newline="\n")


def _sha256(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def generate(output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    jd_inputs, jd_expected, jd_predictions = _jd_cases()
    resume_inputs, resume_expected, resume_predictions = _resume_cases()
    matching_inputs, matching_expected, matching_predictions = _matching_cases(
        resume_expected
    )
    role_graph_cases = _role_graph_cases()
    taxonomy = {
        "schema_version": "frozen-taxonomy/1.0.0",
        "dataset_id": DATASET_ID,
        "normalization": "Unicode NFKC + casefold + punctuation/space removal + exact frozen alias",
        "concepts": CONCEPTS,
    }

    files: list[tuple[str, str, int | None]] = [
        (
            "taxonomy.json",
            json.dumps(taxonomy, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            None,
        ),
        ("inputs/jd_cases.jsonl", _jsonl(jd_inputs), len(jd_inputs)),
        ("expected/jd_expected.jsonl", _jsonl(jd_expected), len(jd_expected)),
        ("inputs/resume_cases.jsonl", _jsonl(resume_inputs), len(resume_inputs)),
        (
            "expected/resume_expected.jsonl",
            _jsonl(resume_expected),
            len(resume_expected),
        ),
        ("inputs/matching_cases.jsonl", _jsonl(matching_inputs), len(matching_inputs)),
        (
            "expected/matching_expected.jsonl",
            _jsonl(matching_expected),
            len(matching_expected),
        ),
        (
            "role_graph_cases.json",
            json.dumps(role_graph_cases, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            len(role_graph_cases["cases"]),
        ),
        (
            "examples/semantic_equivalent_predictions/jd_predictions.jsonl",
            _jsonl(jd_predictions),
            len(jd_predictions),
        ),
        (
            "examples/semantic_equivalent_predictions/resume_predictions.jsonl",
            _jsonl(resume_predictions),
            len(resume_predictions),
        ),
        (
            "examples/semantic_equivalent_predictions/matching_predictions.jsonl",
            _jsonl(matching_predictions),
            len(matching_predictions),
        ),
    ]
    for relative_path, content, _ in files:
        _write(output_dir / relative_path, content)

    manifest_files = [
        {
            "path": relative_path,
            "sha256": _sha256(output_dir / relative_path),
            **({"records": records} if records is not None else {}),
        }
        for relative_path, _, records in files
    ]
    manifest = {
        "schema_version": "competition-acceptance-manifest/1.0.0",
        "dataset_id": DATASET_ID,
        "dataset_version": DATASET_VERSION,
        "generated_on": str(date.fromisoformat("2026-08-27")),
        "as_of_date": AS_OF_DATE,
        "data_nature": "deterministic_synthetic_anonymized",
        "license": "CC0-1.0",
        "purpose": "XH-202621 reproducible acceptance mechanics and public regression",
        "limitations": [
            "合成数据不能单独证明真实市场业务准确率达到90%",
            "正式自动成绩必须在预测锁定后使用冻结机器oracle复算并声明其代理边界",
            "semantic_equivalent_predictions 仅验证评分器容忍同义表述，不是模型成绩",
            "role_graph_existing_001 的图边尚无 evidence_source_ids，图谱门禁在本包只报告不阻断（待重标注）",
        ],
        "metric_readiness": {
            "jd_semantic_accuracy": {
                "ready": True,
                "reference": "expected/jd_expected.jsonl",
                "oracle": "deterministic-synthetic/1.0.0",
                "scope": "合成回归包，只验证评分机制",
            },
            "resume_semantic_accuracy": {
                "ready": True,
                "reference": "expected/resume_expected.jsonl",
                "oracle": "deterministic-synthetic/1.0.0",
                "scope": "合成回归包，只验证评分机制",
            },
            "matching_accuracy": {
                "ready": True,
                "reference": "expected/matching_expected.jsonl",
                "oracle": "explicit-skill-coverage/1.0.0",
                "scope": "四个显式技能锚点，3–4/2/1/0 命中分档",
            },
        },
        "role_graph_gate": "report_only",
        "counts": {
            "jd_cases": len(jd_inputs),
            "unique_jd_raw_texts": len({record["raw_text"] for record in jd_inputs}),
            "resume_cases": len(resume_inputs),
            "matching_cases": len(matching_inputs),
            "role_graph_cases": len(role_graph_cases["cases"]),
        },
        "thresholds": {
            "jd_semantic_accuracy": 0.90,
            "resume_semantic_accuracy": 0.90,
            "matching_accuracy": 0.90,
        },
        "files": manifest_files,
    }
    _write(
        output_dir / "manifest.json",
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )
    return manifest


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    manifest = generate(args.output.resolve())
    print(json.dumps(manifest["counts"], ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
