"""将 31 个 Label Studio 职业字段初始化到 PostgreSQL。

领域目录直接硬编码在本脚本中，运行时不会读取 YAML。脚本使用幂等 upsert：
不存在的领域会创建，已存在的领域会同步展示名称、说明和 ``published`` 状态，
不会删除目录之外通过 API 创建的其他领域。

使用方法（在 ``backend/`` 目录执行）::

    uv run python tools/seed_occupation_fields.py --dry-run
    uv run python tools/seed_occupation_fields.py
    uv run python tools/seed_occupation_fields.py --workspace-id ws_example
    uv run python tools/seed_occupation_fields.py -y
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
import re
import sys
from typing import Final

from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.ext.asyncio import AsyncEngine

from artifex.core.settings import Settings
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.enums import ReviewStatus
from artifex.models.occupation_field import OccupationField
from artifex.storage.postgres import (
    AsyncSessionFactory,
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.workspace_scope import set_workspace_scope


EXPECTED_FIELD_COUNT: Final = 31
FIELD_CODE_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True, slots=True)
class OccupationFieldSeed:
    code: str
    display_name: str
    description: str


LABEL_STUDIO_OCCUPATION_FIELDS: Final[tuple[OccupationFieldSeed, ...]] = (
    OccupationFieldSeed(
        code="software_development",
        display_name="软件开发",
        description=(
            "软件、Web、移动端、后端、前端、客户端和嵌入式软件的设计与开发；"
            "不含专职测试、运维和纯硬件岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="software_testing",
        display_name="软件测试",
        description=(
            "软件测试、测试开发、质量保障和自动化测试；"
            "不含制造业产品质量与生产质检。"
        ),
    ),
    OccupationFieldSeed(
        code="data_analytics",
        display_name="数据与分析",
        description=(
            "数据分析、商业分析、数据工程、数据仓库、BI、统计和数据治理；"
            "不含以模型研发为核心的人工智能岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="artificial_intelligence",
        display_name="人工智能",
        description=(
            "机器学习、深度学习、算法、计算机视觉、自然语言处理、推荐系统和"
            "生成式 AI 的研发与工程化。"
        ),
    ),
    OccupationFieldSeed(
        code="it_operations_support",
        display_name="IT 运维与技术支持",
        description=(
            "云平台、DevOps、SRE、系统与网络运维、数据库运维、信息安全、"
            "实施交付和技术支持。"
        ),
    ),
    OccupationFieldSeed(
        code="hardware_electronics",
        display_name="硬件与电子",
        description=(
            "芯片、集成电路、电子、电路、通信、物联网硬件、硬件测试和"
            "硬件产品研发。"
        ),
    ),
    OccupationFieldSeed(
        code="product_management",
        display_name="产品管理",
        description=(
            "产品经理、产品规划、需求分析和产品运营中以产品生命周期与"
            "需求决策为核心的岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="project_management",
        display_name="项目管理",
        description=(
            "项目经理、项目协调、PMO、交付管理和以范围、进度、成本为核心的"
            "项目岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="ecommerce_operations",
        display_name="电商运营",
        description=(
            "淘宝、天猫、京东、拼多多、亚马逊、独立站和跨境电商的平台、"
            "店铺、商品与流量运营。"
        ),
    ),
    OccupationFieldSeed(
        code="content_operations",
        display_name="内容与用户运营",
        description=(
            "新媒体、短视频、直播、社群、活动、用户、平台和内容运营；"
            "不含以广告投放和品牌传播为主的市场岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="marketing",
        display_name="市场与品牌",
        description=(
            "市场营销、品牌、公关、广告投放、SEO、SEM、媒介、策划、推广和"
            "市场研究。"
        ),
    ),
    OccupationFieldSeed(
        code="sales_business_development",
        display_name="销售与商务拓展",
        description=(
            "销售、客户经理、渠道、招商、商务拓展、外贸业务和以成交或"
            "客户开发为核心的岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="customer_service",
        display_name="客户服务",
        description=(
            "客服、售后、呼叫中心、客户成功、投诉处理和以客户问题解决为核心的"
            "服务岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="finance_accounting",
        display_name="财务与会计",
        description=(
            "会计、出纳、审计、税务、预算、成本、财务分析、资金和"
            "企业财务管理。"
        ),
    ),
    OccupationFieldSeed(
        code="financial_services",
        display_name="金融业务",
        description=(
            "银行、证券、基金、保险、信贷、风控、投资、融资和"
            "其他金融机构业务岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="human_resources",
        display_name="人力资源",
        description=(
            "招聘、员工关系、薪酬绩效、培训发展、组织发展、HRBP 和"
            "人力资源管理。"
        ),
    ),
    OccupationFieldSeed(
        code="administration",
        display_name="行政与综合支持",
        description=(
            "行政、文秘、前台、总经理助理、档案、后勤和不以其他专业职能为"
            "核心的综合支持岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="procurement_supply_chain",
        display_name="采购与供应链",
        description=(
            "采购、寻源、供应商管理、计划、PMC、供应链规划和供应链运营。"
        ),
    ),
    OccupationFieldSeed(
        code="logistics_warehousing",
        display_name="物流与仓储",
        description=(
            "物流、运输、配送、货运、仓库管理、库存执行和进出口单证。"
        ),
    ),
    OccupationFieldSeed(
        code="manufacturing_production",
        display_name="生产与制造",
        description=(
            "生产管理、工艺、工业工程、设备、装配、操作、维修和制造现场岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="quality_management",
        display_name="质量管理",
        description=(
            "制造或实体产品的质量工程、品质管理、质量体系、检验和可靠性；"
            "不含软件测试。"
        ),
    ),
    OccupationFieldSeed(
        code="mechanical_electrical_engineering",
        display_name="机械与电气工程",
        description=(
            "机械、电气、自动化、机电、仪器仪表、能源动力和工程技术研发；"
            "不含生产现场操作岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="healthcare_pharma",
        display_name="医疗医药与生物",
        description=(
            "临床医疗、护理、医学事务、药学、医药研发、生物技术、"
            "医疗器械临床和健康服务。"
        ),
    ),
    OccupationFieldSeed(
        code="education_training",
        display_name="教育与培训",
        description=(
            "教师、教研、课程研发、培训讲师、教育运营和以教学交付为核心的岗位；"
            "不含课程销售。"
        ),
    ),
    OccupationFieldSeed(
        code="design_creative",
        display_name="设计与创意",
        description=(
            "视觉、UI/UX、交互、工业、服装、建筑方案、视频制作、编辑和"
            "创意内容生产。"
        ),
    ),
    OccupationFieldSeed(
        code="construction_real_estate",
        display_name="建筑与房地产",
        description=(
            "建筑、土木、工程造价、施工、监理、物业、地产开发和"
            "房地产专业岗位；地产销售归销售类。"
        ),
    ),
    OccupationFieldSeed(
        code="retail_hospitality",
        display_name="零售餐旅与生活服务",
        description=(
            "门店零售、餐饮、酒店、旅游、店务管理和面向消费者的"
            "线下生活服务岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="legal_compliance",
        display_name="法务与合规",
        description=(
            "法律、合同、知识产权、企业合规、监管事务和非金融专职风险控制。"
        ),
    ),
    OccupationFieldSeed(
        code="research_consulting",
        display_name="研究与咨询",
        description=(
            "行业研究、政策研究、管理咨询、专业顾问和以研究分析或"
            "咨询交付为核心的岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="general_management",
        display_name="综合经营管理",
        description=(
            "总经理、负责人、管培生和无法归入具体专业职能的"
            "综合经营管理岗位。"
        ),
    ),
    OccupationFieldSeed(
        code="other_uncertain",
        display_name="其他或无法判断",
        description=(
            "证据不足、多个岗位混杂，或确实不属于其他已发布类别；"
            "只有无法可靠分类时才使用。"
        ),
    ),
)


@dataclass(frozen=True, slots=True)
class SeedSummary:
    total: int
    created: int
    updated: int
    unchanged: int
    outside_catalog: int


def validate_hardcoded_catalog() -> None:
    """Fail fast if the embedded Label Studio catalog is malformed."""
    if len(LABEL_STUDIO_OCCUPATION_FIELDS) != EXPECTED_FIELD_COUNT:
        raise RuntimeError(
            "硬编码领域数量错误："
            f"期望 {EXPECTED_FIELD_COUNT}，"
            f"实际 {len(LABEL_STUDIO_OCCUPATION_FIELDS)}"
        )

    seen: set[str] = set()
    for field in LABEL_STUDIO_OCCUPATION_FIELDS:
        if field.code in seen:
            raise RuntimeError(f"硬编码领域 code 重复：{field.code}")
        if not FIELD_CODE_PATTERN.fullmatch(field.code) or len(field.code) > 64:
            raise RuntimeError(f"硬编码领域 code 无效：{field.code}")
        if not field.display_name or len(field.display_name) > 100:
            raise RuntimeError(f"硬编码领域名称无效：{field.code}")
        if not field.description.strip():
            raise RuntimeError(f"硬编码领域说明为空：{field.code}")
        seen.add(field.code)


def summarize_seed(
    existing: Sequence[OccupationField],
    *,
    outside_catalog: int,
) -> SeedSummary:
    """Calculate the deterministic changes before executing the upsert."""
    existing_by_code = {field.code: field for field in existing}
    created = 0
    updated = 0
    unchanged = 0
    for seed in LABEL_STUDIO_OCCUPATION_FIELDS:
        current = existing_by_code.get(seed.code)
        if current is None:
            created += 1
        elif (
            current.display_name != seed.display_name
            or current.description != seed.description
            or current.status != ReviewStatus.PUBLISHED.value
        ):
            updated += 1
        else:
            unchanged += 1
    return SeedSummary(
        total=EXPECTED_FIELD_COUNT,
        created=created,
        updated=updated,
        unchanged=unchanged,
        outside_catalog=outside_catalog,
    )


def build_upsert_statement(
    workspace_id: str = DEFAULT_WORKSPACE_ID,
) -> Insert:
    """Build one PostgreSQL upsert for all embedded fields."""
    rows = [
        {
            "workspace_id": workspace_id,
            "code": field.code,
            "display_name": field.display_name,
            "description": field.description,
            "status": ReviewStatus.PUBLISHED.value,
        }
        for field in LABEL_STUDIO_OCCUPATION_FIELDS
    ]
    statement = insert(OccupationField).values(rows)
    excluded = statement.excluded
    return statement.on_conflict_do_update(
        index_elements=[
            OccupationField.workspace_id,
            OccupationField.code,
        ],
        set_={
            "display_name": excluded.display_name,
            "description": excluded.description,
            "status": excluded.status,
            "updated_at": func.now(),
        },
        where=or_(
            OccupationField.display_name.is_distinct_from(excluded.display_name),
            OccupationField.description.is_distinct_from(excluded.description),
            OccupationField.status.is_distinct_from(excluded.status),
        ),
    )


async def get_database_name(engine: AsyncEngine) -> str:
    async with engine.connect() as connection:
        database_name = await connection.scalar(text("SELECT current_database()"))
    if not isinstance(database_name, str) or not database_name:
        raise RuntimeError("无法获取当前 PostgreSQL 数据库名称")
    return database_name


async def seed_transaction(
    session_factory: AsyncSessionFactory,
    *,
    rollback: bool,
    workspace_id: str = DEFAULT_WORKSPACE_ID,
) -> SeedSummary:
    codes = [field.code for field in LABEL_STUDIO_OCCUPATION_FIELDS]
    async with session_factory() as session:
        set_workspace_scope(session, workspace_id)
        try:
            existing = list(
                (
                    await session.scalars(
                        select(OccupationField).where(
                            OccupationField.code.in_(codes)
                        )
                    )
                ).all()
            )
            outside_catalog = int(
                (
                    await session.scalar(
                        select(func.count())
                        .select_from(OccupationField)
                        .where(OccupationField.code.not_in(codes))
                    )
                )
                or 0
            )
            summary = summarize_seed(
                existing,
                outside_catalog=outside_catalog,
            )
            await session.execute(build_upsert_statement(workspace_id))
            if rollback:
                await session.rollback()
            else:
                await session.commit()
            return summary
        except Exception:
            await session.rollback()
            raise


async def verify_seed(
    session_factory: AsyncSessionFactory,
    *,
    workspace_id: str = DEFAULT_WORKSPACE_ID,
) -> tuple[int, int]:
    codes = [field.code for field in LABEL_STUDIO_OCCUPATION_FIELDS]
    async with session_factory() as session:
        set_workspace_scope(session, workspace_id)
        fields = list(
            (
                await session.scalars(
                    select(OccupationField)
                    .where(OccupationField.code.in_(codes))
                    .order_by(OccupationField.code)
                )
            ).all()
        )
        summary = summarize_seed(fields, outside_catalog=0)
        if summary.created or summary.updated:
            raise RuntimeError(
                "提交后领域目录未完全同步："
                f"缺失 {summary.created}，不一致 {summary.updated}"
            )
        published = sum(
            field.status == ReviewStatus.PUBLISHED.value for field in fields
        )
        total = int(
            (await session.scalar(select(func.count()).select_from(OccupationField)))
            or 0
        )
        return published, total


def print_summary(summary: SeedSummary, *, preview: bool) -> None:
    prefix = "预演" if preview else "已提交"
    print(
        f"{prefix} 31 个领域："
        f"新增 {summary.created}，"
        f"更新 {summary.updated}，"
        f"不变 {summary.unchanged}"
    )
    if summary.outside_catalog:
        print(
            "数据库另有 "
            f"{summary.outside_catalog} 个非本目录领域，本脚本不会删除或修改它们。"
        )


def confirm_apply(database_name: str, workspace_id: str) -> bool:
    expected = f"{database_name}:{workspace_id}"
    prompt = f"请输入“{expected}”确认写入 PostgreSQL 与 Workspace："
    return input(prompt) == expected


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "把硬编码的 31 个 Label Studio 岗位领域幂等写入 PostgreSQL。"
        )
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="执行完整事务预演后回滚，不修改 PostgreSQL。",
    )
    parser.add_argument(
        "--workspace-id",
        default=DEFAULT_WORKSPACE_ID,
        help=f"写入指定 Workspace，默认 {DEFAULT_WORKSPACE_ID}。",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="跳过数据库名称确认。",
    )
    return parser.parse_args(argv)


async def async_main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    validate_hardcoded_catalog()
    settings = Settings()
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(
        engine,
        workspace_id=args.workspace_id,
    )
    try:
        database_name = await get_database_name(engine)
        preview = await seed_transaction(
            session_factory,
            rollback=True,
            workspace_id=args.workspace_id,
        )
        print(f"目标 PostgreSQL 数据库：{database_name}")
        print(f"目标 Workspace：{args.workspace_id}")
        print_summary(preview, preview=True)
        if args.dry_run:
            print("dry-run 已回滚，PostgreSQL 未修改。")
            return 0
        if not args.yes and not confirm_apply(database_name, args.workspace_id):
            print("数据库名称不匹配，操作已取消。")
            return 1

        result = await seed_transaction(
            session_factory,
            rollback=False,
            workspace_id=args.workspace_id,
        )
        print_summary(result, preview=False)
        published, total = await verify_seed(
            session_factory,
            workspace_id=args.workspace_id,
        )
        print(
            f"回查通过：目标领域 published={published}/"
            f"{EXPECTED_FIELD_COUNT}，occupation_fields 总数={total}。"
        )
        return 0
    except Exception as error:
        print(
            f"领域写入失败：{type(error).__name__}: {error}",
        )
        return 1
    finally:
        await engine.dispose()


def main() -> None:
    if sys.platform == "win32":
        # psycopg's async implementation is incompatible with ProactorEventLoop.
        # Keep the selector loop local to the CLI instead of mutating the
        # process-wide policy when tests import this module.
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            result = runner.run(async_main())
    else:
        result = asyncio.run(async_main())
    raise SystemExit(result)


if __name__ == "__main__":
    main()
