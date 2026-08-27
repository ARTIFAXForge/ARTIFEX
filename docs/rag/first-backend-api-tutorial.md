# ARTIFEX 后端开发教程：从业务需求到第一个可运行 API

本文面向刚加入 ARTIFEX、尚不熟悉后端目录和调用链的开发者。我们将实现一个小而完整的“行为记录”功能：记录谁在什么时间、什么地点做了什么，并提供新增和分页查询接口。

完成后，请求会沿着项目规定的调用关系执行：

```text
API Router
    ↓
Service
    ↓
Repository
    ↓
SQLAlchemy AsyncSession
    ↓
PostgreSQL
```

最终接口为：

- `POST /api/v1/activity-records`：新增行为记录，成功返回 `201 Created`。
- `GET /api/v1/activity-records`：按人物、行为类型和地点筛选，并通过 `limit`、`offset` 分页。

本文只增加业务代码，直接复用仓库已经存在的 PostgreSQL Engine、`AsyncSessionFactory`、请求级 `AsyncSession`、Dishka 容器以及 Alembic 连接配置。不要复制本文代码去创建第二套 Engine、Session 或容器。
> 仓库基线说明：`Base` 从 `artifex.models` 导出，全局 API 前缀在 `artifex.api.router` 中设置为 `/api/v1`，各业务 Router 单独使用 `DishkaRoute`。Alembic head 取决于当前 checkout 的分支和提交，不能从其他 checkout 推断；开始迁移前必须在正在开发的目录执行 `uv run alembic heads`。本文迁移示例使用 `<current_head>` 占位，不代表当前仓库的 revision。

## 1. 先分析业务需求

业务句子是：

> 小明在 12:00 于日新楼吃了广东肠粉。

可以拆成五个输入：

| 业务信息 | 示例 | 是否必填 |
| --- | --- | --- |
| 人物 | 小明 | 是 |
| 发生时间 | `2026-07-17T12:00:00+08:00` | 是 |
| 地点 | 日新楼 | 是 |
| 行为类型 | `eat` | 是 |
| 行为内容 | 广东肠粉 | 是 |

系统还需要生成三个字段：

| 系统字段 | 作用 |
| --- | --- |
| `id` | 全局唯一标识一条记录 |
| `created_at` | 该记录第一次写入数据库的时间 |
| `updated_at` | 该记录最后一次被修改的时间 |

不要把“发生时间”和“创建时间”混为一谈。某件事可能 12:00 发生，但用户 12:05 才提交记录，因此 `occurred_at` 是业务事实，`created_at` 是系统审计信息。

在写代码之前，再明确本示例的边界：

- 只创建和查询行为记录，不增加认证、缓存、消息队列或删除、更新接口。
- 查询条件采用精确匹配。
- 列表按 `occurred_at DESC, id DESC` 排序，保证分页顺序稳定。
- `action_type` 只接受 `eat`、`drink`、`other`。
- 客户端必须提交带时区偏移的 `occurred_at`。

## 2. 设计 PostgreSQL 表

表名为 `activity_records`：

| 字段 | PostgreSQL / SQLAlchemy 类型 | 约束 | 含义 |
| --- | --- | --- | --- |
| `id` | `UUID` | 主键、非空 | 行为记录 ID，由应用的 `uuid4()` 生成 |
| `person_name` | `VARCHAR(100)` | 非空、索引 | 人物名称 |
| `occurred_at` | `TIMESTAMP WITH TIME ZONE` | 非空、索引 | 行为实际发生的时间点 |
| `location` | `VARCHAR(200)` | 非空、索引 | 行为发生地点 |
| `action_type` | `VARCHAR(20)` | 非空、索引、CHECK | `eat`、`drink` 或 `other` |
| `action_content` | `TEXT` | 非空 | 行为的具体内容 |
| `created_at` | `TIMESTAMP WITH TIME ZONE` | 非空、数据库默认当前时间 | 记录创建时间 |
| `updated_at` | `TIMESTAMP WITH TIME ZONE` | 非空、数据库默认当前时间 | 记录更新时间 |

### 2.1 为什么时间不能存普通字符串

使用 PostgreSQL 时间类型而不是 `VARCHAR` 有四个直接好处：

1. 数据库能够拒绝非法时间，而不是把任意文本存进去。
2. 可以正确排序、比较和执行时间范围查询。
3. 可以使用 PostgreSQL 的日期时间函数和时间索引。
4. `TIMESTAMP WITH TIME ZONE` 能把不同时区表达的同一时刻正确比较。

`occurred_at` 使用 SQLAlchemy 的 `DateTime(timezone=True)`，在 PostgreSQL 中对应 `TIMESTAMP WITH TIME ZONE`（常写作 `timestamptz`）。PostgreSQL 会按绝对时间点保存它，并按当前数据库会话时区显示。因此输入 `2026-07-17T12:00:00+08:00` 后，响应或 `psql` 也可能显示等价的 `2026-07-17T04:00:00+00:00`。两者代表同一时刻，测试时不要只比较字符串中的时区偏移。

### 2.2 为什么所有业务字段都非空

本业务的一条完整记录必须能回答“谁、何时、何地、做了什么”。缺少任意业务字段都会让记录失去意义，所以 `person_name`、`occurred_at`、`location`、`action_type` 和 `action_content` 都设置为 `nullable=False`。系统字段和主键同样非空。

### 2.3 索引如何选择

本示例为三个筛选字段 `person_name`、`action_type`、`location` 建立普通 B-tree 索引，并为排序和未来时间范围查询使用的 `occurred_at` 建立索引。`action_content` 不参与筛选，不建立普通索引；未来若要全文检索，应单独设计 PostgreSQL full-text 或搜索服务，而不是盲目添加 B-tree 索引。

索引会占用空间并增加写入成本。真实数据量和查询模式明确后，可以用 `EXPLAIN ANALYZE` 判断是否需要例如 `(person_name, action_type, occurred_at)` 的组合索引，不要预先堆叠大量索引。

### 2.4 `action_type` 为什么不使用独立表或 PostgreSQL 原生枚举

本示例选择：

- 数据库列使用字符串；
- Python 使用 `StrEnum`；
- 数据库增加 `CHECK` 约束。

三种常见方案的取舍如下：

| 方案 | 优点 | 缺点 | 本示例是否采用 |
| --- | --- | --- | --- |
| 无约束字符串 | 修改灵活 | 容易写入拼写错误 | 否 |
| PostgreSQL 原生枚举 | 数据约束强 | 增删枚举值需要额外迁移，跨数据库复用较弱 | 否 |
| 独立行为类型表 | 可附加名称、状态等元数据 | 对三个固定值过度设计，需要外键和管理接口 | 否 |
| 字符串 + Python 枚举 + CHECK | API 和数据库都有约束，迁移直观 | 新增类型仍需迁移 CHECK | 是 |

## 3. 创建 SQLAlchemy ORM 模型
d
### 3.1 新建模型文件

文件：`backend/src/artifex/models/activity_record.py`

```python
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.data_source import Base


class ActionType(StrEnum):
    EAT = "eat"
    DRINK = "drink"
    OTHER = "other"


class ActivityRecord(Base):
    __tablename__ = "activity_records"
    __table_args__ = (
        CheckConstraint(
            "action_type IN ('eat', 'drink', 'other')",
            name="ck_activity_records_action_type",
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    person_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    location: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        index=True,
    )
    action_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
    )
    action_content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
```

这里直接复用当前项目的 `Base`，没有创建新的 `DeclarativeBase`。`id` 的 `default=uuid4` 是 Python 端默认值；它会在 INSERT/flush 时生成，因此不依赖 PostgreSQL 扩展。`created_at` 和 `updated_at` 则由数据库默认值生成。`eager_defaults=True` 会让 SQLAlchemy 在 PostgreSQL 上通过 INSERT RETURNING 把这些数据库默认值取回，因此 Repository 完成 `flush()` 后，响应所需字段已经可用，不需要 Service 再调用 `refresh()`。

`onupdate=func.now()` 会在 SQLAlchemy 参与的 UPDATE 中更新 `updated_at`。它不是 PostgreSQL 触发器；如果将来允许其他程序直接执行 SQL 更新，并要求数据库无条件维护该字段，需要另行设计触发器。

### 3.2 让 Alembic 能加载模型

当前 `database/postgres/migrations/env.py` 已经使用：

```python
from artifex.models import Base

target_metadata = Base.metadata
```

因此不修改 `env.py`，只需要让 `artifex.models` 在导入时加载新模型。

文件：`backend/src/artifex/models/__init__.py`

在现有导入中增加：

```python
from artifex.models.activity_record import ActivityRecord, ActionType
```

并在现有 `__all__` 中增加：

```python
__all__ = [
    # 保留当前已有名称……
    "ActivityRecord",
    "ActionType",
]
```

不要用上面的片段替换整个现有 `__all__`；应保留 `DataSource`、`ImportTask` 等当前导出，只新增两个名称。关键不是 `__all__` 本身，而是模块导入会执行 `ActivityRecord` 类定义，从而把 `activity_records` 注册进同一个 `Base.metadata`。

可在生成迁移前验证元数据：

```bash
cd backend
uv run python -c "from artifex.models import Base; print('activity_records' in Base.metadata.tables)"
```

预期输出：

```text
True
```

如果是 `False`，先修复模型导入；否则 `--autogenerate` 可能生成空迁移。

## 4. 创建并检查 Alembic 迁移

所有 Alembic 命令都从 `backend` 目录执行。项目已经配置好 `backend/alembic.ini` 和 `database/postgres/migrations/env.py`，不要重新初始化 Alembic，也不要在本功能中重新配置数据库 URL。

### 4.1 确认当前迁移 head

```bash
cd backend
uv run alembic heads
uv run alembic current
```

- `heads` 显示代码仓库中的最新迁移。
- `current` 显示当前数据库已经执行到的版本；它需要连接现有 PostgreSQL。

本文不固定某个 checkout 的 `heads` 或 `current` 值；示例迁移的 `down_revision` 必须替换为你实际执行 `uv run alembic heads` 得到的当前 head。切换分支、提交或数据库后，不能沿用本文旧示例中的 revision。

### 4.2 自动生成迁移

```bash
uv run alembic revision --autogenerate -m "create activity records table"
```

命令会在 `database/postgres/migrations/versions/` 下创建文件。文件名和 `revision` 由实际命令输出决定，不要为了照抄本文而覆盖 Alembic 生成的 ID。

当前仓库的 `backend/alembic.ini` 如果仍然写成：

```ini
script_location = ../database/postgres/migrations
```

那么 `heads`、`current` 和 `upgrade` 可以正常工作，但创建 revision 时，当前 Alembic/Mako 组合会拒绝加载位于相对上级目录中的 `script.py.mako`，并报错：

```text
TemplateLookupException: Template uri "../database/postgres/migrations/script.py.mako" is invalid - it cannot be relative outside of the root path.
```

这不是 ORM、自动检测或 PostgreSQL 的错误。把同一行改成基于 `alembic.ini` 所在目录展开的可移植路径：

```ini
script_location = %(here)s/../database/postgres/migrations
```

然后重新执行自动生成命令。失败发生在写入迁移文件之前，因此日志中显示的 `f50b3937cd45_create_activity_records_table.py` 实际并未创建；重新执行时 Alembic 可能生成另一个 revision ID，这是正常现象。

### 4.3 人工检查迁移文件

下面是迁移结构示例。实际自动生成结果的 revision ID 和 `down_revision` 会随 checkout 变化；只保留经过人工检查的 `upgrade()`、`downgrade()`、字段、约束和索引。

文件：`database/postgres/migrations/versions/f50b3937cd45_create_activity_records_table.py`（示例 ID；以重新执行命令后的实际文件名为准）

```python
"""create activity records table

Revision ID: f50b3937cd45
Revises: <current_head>
Create Date: 2026-07-17
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f50b3937cd45"
down_revision: str | None = "<current_head>"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "activity_records",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "person_name",
            sa.String(length=100),
            nullable=False,
        ),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "location",
            sa.String(length=200),
            nullable=False,
        ),
        sa.Column(
            "action_type",
            sa.String(length=20),
            nullable=False,
        ),
        sa.Column(
            "action_content",
            sa.Text(),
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
            "action_type IN ('eat', 'drink', 'other')",
            name="ck_activity_records_action_type",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_activity_records_person_name"),
        "activity_records",
        ["person_name"],
        unique=False,
    )
    op.create_index(
        op.f("ix_activity_records_occurred_at"),
        "activity_records",
        ["occurred_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_activity_records_location"),
        "activity_records",
        ["location"],
        unique=False,
    )
    op.create_index(
        op.f("ix_activity_records_action_type"),
        "activity_records",
        ["action_type"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_activity_records_action_type"),
        table_name="activity_records",
    )
    op.drop_index(
        op.f("ix_activity_records_location"),
        table_name="activity_records",
    )
    op.drop_index(
        op.f("ix_activity_records_occurred_at"),
        table_name="activity_records",
    )
    op.drop_index(
        op.f("ix_activity_records_person_name"),
        table_name="activity_records",
    )
    op.drop_table("activity_records")
```

必须人工检查，不能假定 Alembic 自动生成结果完全正确。至少逐项确认：

- `down_revision` 是否指向生成时真正的 head。
- 没有误删当前已有表、字段或索引。
- `id` 是 PostgreSQL UUID 主键且非空。
- 三个时间字段都使用 `timezone=True`。
- 所有业务字段都非空。
- `CHECK` 中的值与 `ActionType` 完全一致。
- 四个索引在 `upgrade()` 中创建，并在 `downgrade()` 中删除。
- `downgrade()` 会删除整张表及其中数据，只在开发或确认可丢数据的环境演练。

自动生成的迁移中看不到 `default=uuid4` 是正常的，因为它是 Python 端默认值，不是数据库 server default。

### 4.4 升级、查看版本和回滚演练

执行升级：

```bash
uv run alembic upgrade head
```

查看当前版本：

```bash
uv run alembic current
```

在可丢弃的本地开发数据库中回滚最近一次迁移：

```bash
uv run alembic downgrade -1
```

确认表被删除后，恢复到最新版本，方便继续开发：

```bash
uv run alembic upgrade head
```

### 4.5 后续修改模型时怎么办

不要修改已经进入共享环境的迁移文件。修改 ORM 模型后，重新生成一个后续迁移：

```bash
uv run alembic revision --autogenerate -m "change activity records table"
```

然后重复“人工检查 → upgrade → current → 在可丢弃环境验证 downgrade/upgrade”的流程。

## 5. 定义请求与响应 Schema

Schema 负责 API 边界的输入校验和输出序列化。数据库模型描述“如何存”，Schema 描述“客户端允许传什么、会收到什么”，两者不能互相替代。

文件：`backend/src/artifex/api/schemas/activity_record.py`

```python
from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from artifex.models.activity_record import ActionType


PersonName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=100,
    ),
]
Location = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
    ),
]
ActionContent = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=2000,
    ),
]


class ActivityRecordCreate(BaseModel):
    person_name: PersonName
    occurred_at: datetime
    location: Location
    action_type: ActionType
    action_content: ActionContent

    @field_validator("occurred_at")
    @classmethod
    def occurred_at_must_have_timezone(
        cls,
        value: datetime,
    ) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at 必须包含时区偏移")
        return value


class ActivityRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    person_name: str
    occurred_at: datetime
    location: str
    action_type: ActionType
    action_content: str
    created_at: datetime
    updated_at: datetime


class ActivityRecordList(BaseModel):
    items: list[ActivityRecordRead]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)
```

校验效果包括：

- 空字符串或全空白人物、地点、内容会被拒绝。
- 字符串长度与数据库列上限一致。
- `action_type` 只能是三个枚举值。
- `occurred_at` 必须是可解析的 ISO 8601 时间，并包含例如 `+08:00` 或 `Z` 的时区信息。
- `limit` 只能在 `1..100`，`offset` 不能为负数。

## 6. 编写 Repository

Repository 只负责数据库操作。它知道 SQLAlchemy 和 ORM 模型，但不知道 HTTP 状态码，也不负责提交事务。

文件：`backend/src/artifex/storage/postgres/activity_records.py`

```python
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from artifex.models.activity_record import ActivityRecord


class ActivityRecordRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _filters(
        *,
        person_name: str | None,
        action_type: str | None,
        location: str | None,
    ) -> list[ColumnElement[bool]]:
        filters: list[ColumnElement[bool]] = []
        if person_name is not None:
            filters.append(
                ActivityRecord.person_name == person_name
            )
        if action_type is not None:
            filters.append(
                ActivityRecord.action_type == action_type
            )
        if location is not None:
            filters.append(
                ActivityRecord.location == location
            )
        return filters

    async def create(
        self,
        record: ActivityRecord,
    ) -> ActivityRecord:
        self._session.add(record)
        await self._session.flush()
        return record

    async def list(
        self,
        *,
        person_name: str | None,
        action_type: str | None,
        location: str | None,
        limit: int,
        offset: int,
    ) -> list[ActivityRecord]:
        filters = self._filters(
            person_name=person_name,
            action_type=action_type,
            location=location,
        )
        result = await self._session.scalars(
            select(ActivityRecord)
            .where(*filters)
            .order_by(
                ActivityRecord.occurred_at.desc(),
                ActivityRecord.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
        return list(result.all())

    async def count(
        self,
        *,
        person_name: str | None,
        action_type: str | None,
        location: str | None,
    ) -> int:
        filters = self._filters(
            person_name=person_name,
            action_type=action_type,
            location=location,
        )
        total = await self._session.scalar(
            select(func.count())
            .select_from(ActivityRecord)
            .where(*filters)
        )
        return int(total or 0)
```

几个关键点：

- `AsyncSession` 由构造函数传入，Repository 不创建也不关闭 Session。
- `add()` 只是把对象加入 Session；`flush()` 真正发送 INSERT，并尽早暴露非空、CHECK 等数据库错误。
- `flush()` 不是 `commit()`，事务仍可回滚。
- 筛选条件统一由 `_filters()` 构建，Router 不拼 SQL。
- `list()` 只查询当前页；`count()` 单独执行 `COUNT(*)`。
- `total` 不能写成 `len(items)`。例如总共有 35 条数据、当前页只有 20 条时，`len(items)` 是 20，但正确 `total` 是 35。
- count 和 list 共用同一个 `AsyncSession`，应顺序执行，不要对一个 Session 使用 `asyncio.gather()` 并发发起查询。

## 7. 编写 Service，并沿用项目的请求级事务

Service 负责创建业务对象和编排 Repository，不直接管理 Session。本示例沿用 ARTIFEX 当前的请求级事务模式：Repository 执行 `add()`、`flush()` 和查询；请求级 Dishka Session Provider 在请求成功时统一提交，出现异常时统一回滚，最后关闭 Session。

文件：`backend/src/artifex/activity/__init__.py`

```python
"""Activity-record business services."""
```

文件：`backend/src/artifex/activity/service.py`

```python
from artifex.api.schemas.activity_record import (
    ActivityRecordCreate,
    ActivityRecordList,
    ActivityRecordRead,
)
from artifex.models.activity_record import ActivityRecord
from artifex.storage.postgres.activity_records import (
    ActivityRecordRepository,
)


class ActivityRecordService:
    def __init__(
        self,
        repository: ActivityRecordRepository,
    ) -> None:
        self._repository = repository

    async def create_activity_record(
        self,
        data: ActivityRecordCreate,
    ) -> ActivityRecord:
        record = ActivityRecord(
            person_name=data.person_name,
            occurred_at=data.occurred_at,
            location=data.location,
            action_type=data.action_type.value,
            action_content=data.action_content,
        )
        return await self._repository.create(record)

    async def list_activity_records(
        self,
        *,
        person_name: str | None,
        action_type: str | None,
        location: str | None,
        limit: int,
        offset: int,
    ) -> ActivityRecordList:
        items = await self._repository.list(
            person_name=person_name,
            action_type=action_type,
            location=location,
            limit=limit,
            offset=offset,
        )
        total = await self._repository.count(
            person_name=person_name,
            action_type=action_type,
            location=location,
        )
        return ActivityRecordList(
            items=[
                ActivityRecordRead.model_validate(item)
                for item in items
            ],
            total=total,
            limit=limit,
            offset=offset,
        )
```

创建流程中的职责是统一的：

1. Repository 执行 `add + flush`，不提交。
2. `flush` 通过 PostgreSQL INSERT RETURNING 取得 UUID 和数据库默认时间字段，但数据仍处于未提交事务中。
3. Service 不捕获或吞掉数据库异常，也不调用 `commit`、`rollback`、`refresh`。
4. Router 只调用 Service，不操作 Session 或事务。
5. 请求正常完成时，现有 Session Provider 统一 `commit`；任一步骤抛出异常时统一 `rollback`。
6. Provider 最终关闭 Session。

事务不能分散在多个 Repository 或 Service 方法中。一个请求未来可能同时写入行为记录、审计记录和其他表；如果中间某个方法自行提交，后续操作失败时就无法整体回滚。把事务边界放在请求级 Provider，可以让同一请求共享的 Session 一次提交或整体回滚。

### 7.1 统一事务规则：由请求级 Provider 管理

当前 `backend/src/artifex/ioc/provider.py` 中的 `provide_postgres_session()` 已经定义了完整事务边界：

- 请求处理没有异常时调用 `session.commit()`；
- 请求抛出异常时调用 `session.rollback()`；
- 最终关闭 Session。

本功能直接使用这套规则，不再由 Service 重复提交或回滚。Repository 的 `flush()` 如果失败，异常会依次离开 Repository、Service 和 Router，Dishka 退出 REQUEST Scope 时能够看到异常并执行 `rollback()`；正常返回时则统一提交。这样只有一个事务拥有者，与当前其他业务的正常写入流程一致，也避免“Service 提交一次、Provider 又提交一次”的职责重叠。

数据库事务提交发生在 REQUEST Scope 退出阶段；提交本身失败时，异常会由基础设施继续向上抛出并记录。业务 Service 不介入这个公共生命周期。接口验收不能只看 `201 Created`，还必须按本文后续步骤查询 PostgreSQL，确认记录确实已经提交。

## 8. 在现有 Dishka Provider 注册依赖

当前项目没有为整个 `api_router` 全局设置 `DishkaRoute`，而是每个业务 Router 自己设置。因此本功能也沿用现有写法。

先在 Provider 顶部增加导入。

文件：`backend/src/artifex/ioc/provider.py`

```python
from artifex.activity.service import ActivityRecordService
from artifex.storage.postgres.activity_records import (
    ActivityRecordRepository,
)
```

然后在现有 `AppProvider` 类中增加两个方法：

```python
class AppProvider(Provider):
    # 保留所有现有 Provider……

    @provide(scope=Scope.REQUEST)
    def provide_activity_record_repository(
        self,
        session: AsyncSession,
    ) -> ActivityRecordRepository:
        return ActivityRecordRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_activity_record_service(
        self,
        repository: ActivityRecordRepository,
    ) -> ActivityRecordService:
        return ActivityRecordService(repository)
```

这里没有注册或创建新的 `AsyncSession`：它只注入 Repository，`session` 参数由当前已有的 `provide_postgres_session()` 提供。Service 只依赖 Repository，不直接获取 Session。

Repository 和 Service 都使用 `Scope.REQUEST`，原因是：

- 同一次请求中的 Repository 和 Service 共享同一个请求级 Session。
- 不同请求不会共享 Session，避免事务和 ORM 状态串到其他请求。
- 请求结束时，现有 Provider 负责关闭 Session。

依赖关系为：

```text
现有 AsyncSession (REQUEST)
    └── ActivityRecordRepository (REQUEST)
            └── ActivityRecordService (REQUEST)
```

Router 只注入 Service。若 Router 直接获取 Repository 或 Session，HTTP 层就会承担查询、事务等职责，破坏分层，也会让业务逻辑难以复用和单元测试。

## 9. 编写 FastAPI Router

文件：`backend/src/artifex/api/routers/activity_records.py`

```python
from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, Query, status

from artifex.activity.service import ActivityRecordService
from artifex.api.schemas.activity_record import (
    ActivityRecordCreate,
    ActivityRecordList,
    ActivityRecordRead,
)
from artifex.models.activity_record import ActionType


router = APIRouter(
    prefix="/activity-records",
    tags=["activity-records"],
    route_class=DishkaRoute,
)


@router.post(
    "",
    response_model=ActivityRecordRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_activity_record(
    data: ActivityRecordCreate,
    service: FromDishka[ActivityRecordService],
) -> ActivityRecordRead:
    record = await service.create_activity_record(data)
    return ActivityRecordRead.model_validate(record)


@router.get(
    "",
    response_model=ActivityRecordList,
)
async def list_activity_records(
    service: FromDishka[ActivityRecordService],
    person_name: str | None = Query(
        default=None,
        min_length=1,
        max_length=100,
    ),
    action_type: ActionType | None = None,
    location: str | None = Query(
        default=None,
        min_length=1,
        max_length=200,
    ),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ActivityRecordList:
    return await service.list_activity_records(
        person_name=person_name,
        action_type=(
            action_type.value
            if action_type is not None
            else None
        ),
        location=location,
        limit=limit,
        offset=offset,
    )
```

Router 的职责只有三项：

- 通过 Pydantic 和 `Query` 校验请求参数。
- 通过 `FromDishka` 获取 Service，并调用对应方法。
- 把 Service 结果转换成响应 Schema。

它没有 SQL、没有 `AsyncSession`、没有 `commit()` 或 `rollback()`。

当前 `artifex.main` 已把 FastAPI 的默认请求校验异常统一转换为 HTTP `400`，因此非法枚举、无时区时间、`limit=0` 或负数 `offset` 都会返回 `400 Bad Request`。未处理的数据库故障会继续向上抛出，由请求级 Session Provider 回滚，最终是 `500 Internal Server Error`；不要在 Repository 或 Service 中吞掉它并伪装成成功响应。

### 9.1 响应外层格式说明

附件给出的成功响应是裸的 `ActivityRecordRead` / `ActivityRecordList`，所以上面代码严格采用该格式。当前仓库已有的 `data-sources` 等接口使用 `success/data/error/meta` 统一信封。如果这个示例要正式进入公共 API，合并前应由接口契约负责人确认是否改为统一信封，并同步更新 `contracts/api/openapi.yaml`、响应 Schema 和契约测试；不要只改 Router 导致实现与契约不一致。

## 10. 注册 Router

文件：`backend/src/artifex/api/router.py`

增加导入：

```python
from artifex.api.routers.activity_records import (
    router as activity_records_router,
)
```

在现有 Router 注册代码后增加：

```python
api_router.include_router(activity_records_router)
```

不要在业务 Router 中重复写 `/api/v1`。现有：

```python
api_router = APIRouter(prefix="/api/v1")
```

会与业务前缀 `/activity-records` 合并，得到最终路径 `/api/v1/activity-records`。

## 11. 启动项目

先确认迁移已经执行，再启动 Uvicorn：

```bash
cd backend
uv run alembic upgrade head
uv run uvicorn artifex.main:app --reload
```

默认地址为 `http://127.0.0.1:8000`。当前应用启动过程还会检查已配置的 PostgreSQL、Neo4j 和 LLM 等依赖；若在进入 Swagger UI 前启动失败，应先根据日志修复现有环境配置或依赖连通性，而不是在本功能里重新创建数据库基础设施。

## 12. 测试 POST 接口

### 12.1 使用 Swagger UI

打开：

```text
http://127.0.0.1:8000/docs
```

找到 `POST /api/v1/activity-records`，点击 **Try it out**，输入：

```json
{
  "person_name": "小明",
  "occurred_at": "2026-07-17T12:00:00+08:00",
  "location": "日新楼",
  "action_type": "eat",
  "action_content": "广东肠粉"
}
```

执行后确认状态码为 `201`，响应包含合法 UUID 以及 `created_at`、`updated_at`。

### 12.2 使用 curl

`-i` 会把 HTTP 状态行和响应头一起显示出来，方便确认 `201 Created`：

```bash
curl -i -X POST "http://127.0.0.1:8000/api/v1/activity-records" \
  -H "Content-Type: application/json" \
  -d '{
    "person_name": "小明",
    "occurred_at": "2026-07-17T12:00:00+08:00",
    "location": "日新楼",
    "action_type": "eat",
    "action_content": "广东肠粉"
  }'
```

成功响应形状如下；时间值以数据库实际返回为准：

```json
{
  "id": "3ac4c697-8f66-49a8-8505-2a62359b4c71",
  "person_name": "小明",
  "occurred_at": "2026-07-17T12:00:00+08:00",
  "location": "日新楼",
  "action_type": "eat",
  "action_content": "广东肠粉",
  "created_at": "2026-07-17T12:05:00+08:00",
  "updated_at": "2026-07-17T12:05:00+08:00"
}
```

## 13. 测试 GET、筛选与分页

查询人物：

```bash
curl "http://127.0.0.1:8000/api/v1/activity-records?person_name=小明"
```

同时筛选并分页时，推荐让 curl 负责 URL 编码中文：

```bash
curl --get "http://127.0.0.1:8000/api/v1/activity-records" \
  --data-urlencode "person_name=小明" \
  --data-urlencode "action_type=eat" \
  --data-urlencode "limit=20" \
  --data-urlencode "offset=0"
```

成功响应：

```json
{
  "items": [
    {
      "id": "3ac4c697-8f66-49a8-8505-2a62359b4c71",
      "person_name": "小明",
      "occurred_at": "2026-07-17T12:00:00+08:00",
      "location": "日新楼",
      "action_type": "eat",
      "action_content": "广东肠粉",
      "created_at": "2026-07-17T12:05:00+08:00",
      "updated_at": "2026-07-17T12:05:00+08:00"
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

依次验证：

1. 不带筛选条件时能得到全部记录中的第一页。
2. `person_name=小明` 只返回人物匹配的记录。
3. `action_type=eat` 只返回吃这一类型。
4. `location=日新楼` 只返回地点匹配的记录。
5. 多个条件一起出现时按 AND 组合。
6. 连续插入至少三条数据后，分别请求 `limit=2&offset=0` 和 `limit=2&offset=2`，两页数据不重复。
7. 两页响应的 `total` 相同，且不是当前页 `items` 的长度。
8. `limit=0`、`limit=101`、`offset=-1` 返回 `400`。

## 14. 可选：使用 HTTP 请求文件

如果 IDE 支持 `.http` 文件，可创建本地请求文件。是否提交它由团队约定决定。

文件：`backend/tests/http/activity_records.http`

```http
### 新增行为记录
POST http://127.0.0.1:8000/api/v1/activity-records
Content-Type: application/json

{
  "person_name": "小明",
  "occurred_at": "2026-07-17T12:00:00+08:00",
  "location": "日新楼",
  "action_type": "eat",
  "action_content": "广东肠粉"
}

### 查询行为记录
GET http://127.0.0.1:8000/api/v1/activity-records?person_name=小明&action_type=eat&limit=20&offset=0
```

## 15. 直接在 PostgreSQL 中确认数据

使用项目当前数据库连接信息进入目标数据库后执行：

```sql
SELECT *
FROM activity_records
ORDER BY created_at DESC;
```

也可以只查看本示例相关字段：

```sql
SELECT
    id,
    person_name,
    occurred_at,
    location,
    action_type,
    action_content,
    created_at,
    updated_at
FROM activity_records
WHERE person_name = '小明'
ORDER BY created_at DESC;
```

确认以下事实：

- `id` 与 POST 响应中的 UUID 相同。
- 只出现一条对应记录；一次请求没有被重复插入。
- `occurred_at` 与提交值表示同一绝对时间。
- `created_at` 是数据库写入时间，不是业务发生时间。
- GET 能查到这条记录，筛选和分页结果与 SQL 中的数据一致。

如果想按上海时区显示发生时间，可执行：

```sql
SELECT
    id,
    occurred_at AT TIME ZONE 'Asia/Shanghai'
        AS occurred_at_shanghai
FROM activity_records
ORDER BY created_at DESC;
```

## 16. 验证数据库异常会到达请求事务边界

本功能需要验证两件事：Service 不吞掉 Repository 异常；现有请求级 Session Provider 在消费者抛出异常时执行回滚。前者增加一个业务单元测试，后者复用仓库已有的 Provider 测试，不在 Service 测试中伪造另一套事务规则。

文件：`backend/tests/unit/test_activity_records.py`

```python
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import SQLAlchemyError

from artifex.activity.service import ActivityRecordService
from artifex.api.schemas.activity_record import ActivityRecordCreate
from artifex.storage.postgres.activity_records import (
    ActivityRecordRepository,
)


def test_create_propagates_repository_error() -> None:
    repository = MagicMock(spec=ActivityRecordRepository)
    repository.create = AsyncMock(
        side_effect=SQLAlchemyError("write failed")
    )
    data = ActivityRecordCreate(
        person_name="小明",
        occurred_at="2026-07-17T12:00:00+08:00",
        location="日新楼",
        action_type="eat",
        action_content="广东肠粉",
    )

    with pytest.raises(SQLAlchemyError):
        asyncio.run(
            ActivityRecordService(
                repository,
            ).create_activity_record(data)
        )
```

先执行本功能的 Service 测试，再执行现有请求级事务测试：

```bash
cd backend
uv run pytest tests/unit/test_activity_records.py
uv run pytest \
  tests/unit/test_postgres.py::test_request_scope_rolls_back_and_closes_session_on_consumer_error
```

这两个测试连起来证明：Repository 的数据库异常不会被 Service 转换成正常返回；异常到达 REQUEST Scope 后，现有 Provider 会回滚并关闭 Session。成功路径的统一提交由现有 `test_request_scope_commits_and_closes_session_on_success` 覆盖。

再执行完整测试，确认没有破坏已有 API：

```bash
uv run pytest
```

若要做真实数据库集成验证，可在可丢弃的测试库中临时制造 CHECK 或非空约束失败，确认请求返回非成功状态且查询不到半成品记录。不要在共享或生产数据库中故意破坏表结构。

## 17. 一次 POST 请求到底经历了什么

完整执行过程如下：

```text
客户端发送 POST 请求
    ↓
FastAPI Router 校验请求参数
    ↓
Dishka 从当前 REQUEST Scope 获取 AsyncSession
    ↓
Dishka 创建 ActivityRecordRepository
    ↓
Dishka 创建 ActivityRecordService
    ↓
Router 调用 Service
    ↓
Service 创建 ORM 对象
    ↓
Service 调用 Repository
    ↓
Repository 将对象加入 AsyncSession 并 flush
    ↓
Service 将 ORM 对象返回 Router
    ↓
Router 转换为响应 Schema
    ↓
Router 构造 201 响应
    ↓
Dishka Session Provider 提交事务
    ↓
Session Provider 关闭 AsyncSession
    ↓
完成请求级资源清理
```

每一步与代码的对应关系：

| 步骤 | 对应代码 | 作用 |
| --- | --- | --- |
| 接收和校验请求 | `create_activity_record()` Router + `ActivityRecordCreate` | FastAPI/Pydantic 把 JSON 转成已校验对象 |
| 获取请求 Session | 现有 `AppProvider.provide_postgres_session()` | 从已有 SessionFactory 创建本请求唯一 Session |
| 创建 Repository | `provide_activity_record_repository()` | 把同一个 Session 传给 Repository 构造函数 |
| 创建 Service | `provide_activity_record_service()` | 只把 Repository 传给 Service |
| 调用业务逻辑 | Router 中 `service.create_activity_record(data)` | Router 不接触数据库 |
| 创建 ORM 对象 | `ActivityRecordService.create_activity_record()` | 把请求数据转成 `ActivityRecord` |
| 写入待提交事务 | `ActivityRecordRepository.create()` | `add()` 后 `flush()`，并通过 RETURNING 取得数据库默认字段 |
| 序列化 | `ActivityRecordRead.model_validate(record)` | ORM 对象转为稳定响应结构 |
| 提交 | 现有 Session Provider 的成功分支 | HTTP 处理无异常时，在请求边界统一提交事务 |
| 清理 | 现有 Session Provider 的 `finally` | 关闭 Session；本文不重复实现 |
| 响应 | Router 的 `status_code=201` | 构造 `201 Created` 响应；仍需用数据库查询确认提交结果 |

如果 `flush()` 抛出 SQLAlchemy 异常，Service 和 Router 都不会吞掉它；请求级 Provider 会在退出时 `rollback()` 并关闭 Session。如果 Provider 的 `commit()` 失败，异常同样继续向上抛出并进入服务日志。因为提交位于公共请求生命周期中，功能验收必须同时检查 HTTP 状态和 PostgreSQL 实际数据。

## 18. 最终目录变化

按本文实现后，与本功能直接相关的文件应是：

```text
backend/src/artifex/
├── activity/
│   ├── __init__.py
│   └── service.py
├── api/
│   ├── router.py                         # 注册 Router
│   ├── routers/
│   │   └── activity_records.py
│   └── schemas/
│       └── activity_record.py
├── ioc/
│   └── provider.py                       # 注册 Repository、Service
├── models/
│   ├── __init__.py                       # 导入新模型供 Alembic 加载
│   └── activity_record.py
└── storage/postgres/
    └── activity_records.py

backend/tests/unit/
└── test_activity_records.py

database/postgres/migrations/versions/
└── <revision>_create_activity_records.py
```

现有 `database.py`、Settings、Engine、SessionFactory、Session Provider、Dishka 容器、`main.py` 中的 Dishka 初始化以及 Alembic 数据库连接配置都不需要重写。

## 19. 操作检查清单

提交代码或请求评审前逐项确认：

- [ ] 已创建 `ActivityRecord` ORM 模型。
- [ ] 模型复用了项目当前的 `Base`，没有新建第二套 metadata。
- [ ] `artifex.models` 已导入新模型，元数据检查输出 `True`。
- [ ] 已通过 `--autogenerate` 创建迁移文件。
- [ ] 已人工检查迁移的字段、时区、非空、CHECK、主键和索引。
- [ ] `down_revision` 指向生成时真正的 Alembic head。
- [ ] `uv run alembic upgrade head` 执行成功。
- [ ] `uv run alembic current` 显示新版本。
- [ ] PostgreSQL 中已经存在 `activity_records` 表。
- [ ] 已在可丢弃环境验证 `downgrade -1`，并再次升级到 head。
- [ ] `ActivityRecordRepository` 已注册到现有 `AppProvider`，Scope 为 REQUEST。
- [ ] `ActivityRecordService` 已注册到现有 `AppProvider`，Scope 为 REQUEST。
- [ ] Repository 通过构造函数获得现有 `AsyncSession`。
- [ ] Service 通过构造函数只获得 Repository，不直接获取 `AsyncSession`。
- [ ] Router 通过 `FromDishka` 获得 Service。
- [ ] Router 使用 `DishkaRoute`，与当前其他业务 Router 一致。
- [ ] Router 没有直接注入 Repository。
- [ ] Router 没有直接注入 `AsyncSession`。
- [ ] Repository 只执行 add、flush 和查询，没有 commit。
- [ ] Service 没有调用 commit、rollback 或 refresh，也没有吞掉数据库异常。
- [ ] 请求级 Session Provider 在成功时 commit、异常时 rollback，并始终关闭 Session。
- [ ] POST 返回 `201 Created` 和 UUID。
- [ ] PostgreSQL 中存在与 POST 响应对应的记录。
- [ ] GET 能返回刚新增的记录。
- [ ] `person_name`、`action_type`、`location` 筛选正常。
- [ ] `limit`、`offset` 分页正常，`total` 来自独立统计查询。
- [ ] 非法时间、枚举和分页参数返回 `400`。
- [ ] Service 异常传播测试和现有请求级事务测试通过。
- [ ] 完整 `uv run pytest` 通过。
- [ ] 若准备合并公共 API，已确认响应信封并同步 OpenAPI 契约。

完成这些检查后，开发者就走通了 ARTIFEX 中一个数据库 API 的完整生命周期：需求分析、表设计、ORM、迁移、Schema、Repository、Service、Dishka 注入、Router、接口测试以及 PostgreSQL 数据核验。
