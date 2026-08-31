"""create occupation fields

Revision ID: 20260720_0008
Revises: 20260719_0007
Create Date: 2026-07-20
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260720_0008"
down_revision: str | None = "20260719_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_INITIAL_FIELDS = (
    (
        "software_development",
        "软件开发",
        (
            "软件、Web、移动端、后端、前端、客户端和嵌入式软件的设计与开发；"
            "不含专职测试、运维和纯硬件岗位。"
        ),
    ),
    (
        "software_testing",
        "软件测试",
        "软件测试、测试开发、质量保障和自动化测试；不含制造业产品质量与生产质检。",
    ),
    (
        "data_analytics",
        "数据与分析",
        (
            "数据分析、商业分析、数据工程、数据仓库、BI、统计和数据治理；"
            "不含以模型研发为核心的人工智能岗位。"
        ),
    ),
    (
        "artificial_intelligence",
        "人工智能",
        (
            "机器学习、深度学习、算法、计算机视觉、自然语言处理、推荐系统和"
            "生成式 AI 的研发与工程化。"
        ),
    ),
    (
        "it_operations_support",
        "IT 运维与技术支持",
        (
            "云平台、DevOps、SRE、系统与网络运维、数据库运维、信息安全、"
            "实施交付和技术支持。"
        ),
    ),
    (
        "hardware_electronics",
        "硬件与电子",
        (
            "芯片、集成电路、电子、电路、通信、物联网硬件、硬件测试和"
            "硬件产品研发。"
        ),
    ),
    (
        "product_management",
        "产品管理",
        (
            "产品经理、产品规划、需求分析和产品运营中以产品生命周期与"
            "需求决策为核心的岗位。"
        ),
    ),
    (
        "project_management",
        "项目管理",
        (
            "项目经理、项目协调、PMO、交付管理和以范围、进度、成本为核心的"
            "项目岗位。"
        ),
    ),
    (
        "ecommerce_operations",
        "电商运营",
        (
            "淘宝、天猫、京东、拼多多、亚马逊、独立站和跨境电商的平台、"
            "店铺、商品与流量运营。"
        ),
    ),
    (
        "content_operations",
        "内容与用户运营",
        (
            "新媒体、短视频、直播、社群、活动、用户、平台和内容运营；"
            "不含以广告投放和品牌传播为主的市场岗位。"
        ),
    ),
    (
        "marketing",
        "市场与品牌",
        "市场营销、品牌、公关、广告投放、SEO、SEM、媒介、策划、推广和市场研究。",
    ),
    (
        "sales_business_development",
        "销售与商务拓展",
        (
            "销售、客户经理、渠道、招商、商务拓展、外贸业务和以成交或"
            "客户开发为核心的岗位。"
        ),
    ),
    (
        "customer_service",
        "客户服务",
        (
            "客服、售后、呼叫中心、客户成功、投诉处理和以客户问题解决为核心的"
            "服务岗位。"
        ),
    ),
    (
        "finance_accounting",
        "财务与会计",
        (
            "会计、出纳、审计、税务、预算、成本、财务分析、资金和"
            "企业财务管理。"
        ),
    ),
    (
        "financial_services",
        "金融业务",
        (
            "银行、证券、基金、保险、信贷、风控、投资、融资和"
            "其他金融机构业务岗位。"
        ),
    ),
    (
        "human_resources",
        "人力资源",
        (
            "招聘、员工关系、薪酬绩效、培训发展、组织发展、HRBP 和"
            "人力资源管理。"
        ),
    ),
    (
        "administration",
        "行政与综合支持",
        (
            "行政、文秘、前台、总经理助理、档案、后勤和不以其他专业职能为"
            "核心的综合支持岗位。"
        ),
    ),
    (
        "procurement_supply_chain",
        "采购与供应链",
        "采购、寻源、供应商管理、计划、PMC、供应链规划和供应链运营。",
    ),
    (
        "logistics_warehousing",
        "物流与仓储",
        "物流、运输、配送、货运、仓库管理、库存执行和进出口单证。",
    ),
    (
        "manufacturing_production",
        "生产与制造",
        "生产管理、工艺、工业工程、设备、装配、操作、维修和制造现场岗位。",
    ),
    (
        "quality_management",
        "质量管理",
        (
            "制造或实体产品的质量工程、品质管理、质量体系、检验和可靠性；"
            "不含软件测试。"
        ),
    ),
    (
        "mechanical_electrical_engineering",
        "机械与电气工程",
        (
            "机械、电气、自动化、机电、仪器仪表、能源动力和工程技术研发；"
            "不含生产现场操作岗位。"
        ),
    ),
    (
        "healthcare_pharma",
        "医疗医药与生物",
        (
            "临床医疗、护理、医学事务、药学、医药研发、生物技术、"
            "医疗器械临床和健康服务。"
        ),
    ),
    (
        "education_training",
        "教育与培训",
        (
            "教师、教研、课程研发、培训讲师、教育运营和以教学交付为核心的岗位；"
            "不含课程销售。"
        ),
    ),
    (
        "design_creative",
        "设计与创意",
        (
            "视觉、UI/UX、交互、工业、服装、建筑方案、视频制作、编辑和"
            "创意内容生产。"
        ),
    ),
    (
        "construction_real_estate",
        "建筑与房地产",
        (
            "建筑、土木、工程造价、施工、监理、物业、地产开发和"
            "房地产专业岗位；地产销售归销售类。"
        ),
    ),
    (
        "retail_hospitality",
        "零售餐旅与生活服务",
        (
            "门店零售、餐饮、酒店、旅游、店务管理和面向消费者的"
            "线下生活服务岗位。"
        ),
    ),
    (
        "legal_compliance",
        "法务与合规",
        "法律、合同、知识产权、企业合规、监管事务和非金融专职风险控制。",
    ),
    (
        "research_consulting",
        "研究与咨询",
        (
            "行业研究、政策研究、管理咨询、专业顾问和以研究分析或"
            "咨询交付为核心的岗位。"
        ),
    ),
    (
        "general_management",
        "综合经营管理",
        "总经理、负责人、管培生和无法归入具体专业职能的综合经营管理岗位。",
    ),
    (
        "other_uncertain",
        "其他或无法判断",
        (
            "证据不足、多个岗位混杂，或确实不属于其他已发布类别；"
            "只有无法可靠分类时才使用。"
        ),
    ),
)


def upgrade() -> None:
    op.create_table(
        "occupation_fields",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default="draft",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "code ~ '^[a-z][a-z0-9_]*$'",
            name="ck_occupation_fields_code",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'needs_review', 'published', 'archived', "
            "'approved', 'rejected')",
            name="ck_occupation_fields_status",
        ),
        sa.PrimaryKeyConstraint("code"),
    )

    fields_table = sa.table(
        "occupation_fields",
        sa.column("code", sa.String()),
        sa.column("display_name", sa.String()),
        sa.column("description", sa.Text()),
        sa.column("status", sa.String()),
    )
    op.bulk_insert(
        fields_table,
        [
            {
                "code": code,
                "display_name": display_name,
                "description": description,
                "status": "published",
            }
            for code, display_name, description in _INITIAL_FIELDS
        ],
    )

    op.alter_column(
        "jobs",
        "field",
        existing_type=sa.String(length=50),
        type_=sa.String(length=64),
        existing_nullable=False,
    )
    op.drop_constraint("ck_jobs_field", "jobs", type_="check")
    op.create_foreign_key(
        "fk_jobs_field_occupation_fields",
        "jobs",
        "occupation_fields",
        ["field"],
        ["code"],
        onupdate="RESTRICT",
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    initial_values = ", ".join(
        f"'{code}'" for code, _, _ in _INITIAL_FIELDS
    )
    op.execute(
        sa.text(
            f"""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM occupation_fields
                    WHERE code NOT IN ({initial_values})
                ) THEN
                    RAISE EXCEPTION
                        'cannot downgrade while dynamic occupation fields exist';
                END IF;
            END
            $$
            """
        )
    )
    op.drop_constraint(
        "fk_jobs_field_occupation_fields",
        "jobs",
        type_="foreignkey",
    )
    op.create_check_constraint(
        "ck_jobs_field",
        "jobs",
        f"field IN ({initial_values})",
    )
    op.alter_column(
        "jobs",
        "field",
        existing_type=sa.String(length=64),
        type_=sa.String(length=50),
        existing_nullable=False,
    )
    op.drop_table("occupation_fields")
