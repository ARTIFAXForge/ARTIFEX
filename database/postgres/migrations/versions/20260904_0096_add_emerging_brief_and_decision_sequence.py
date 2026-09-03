"""新兴岗位候选补齐岗位五要素；Agent 监督会话拆出独立的决策序号。

两处都是"后端功能缺口"审计批次（B5）里的结构性修正：

1. ``emerging_role_candidates`` 此前只持久化名称 / 摘要 / 技能画像，赛题要求的
   「核心职责」「典型行业应用场景」没有落库列，候选详情永远拿不到这两项。新增
   ``core_responsibilities`` 与 ``application_scenarios`` 两个 JSONB 字符串数组，
   由 define 流水线从成员岗位版本的职责 / 场景聚合得到；历史候选回填为空数组。
2. ``agent_supervision_sessions.command_sequence`` 此前同时承担「运行控制命令
   计数」和「R2 Action 审批决策的绑定修订号」两种职责：approve → pause → resume
   之后 command_sequence 已经前移，已批准但尚未执行的 Action 在执行前的活体校验里
   被判为过期而永久失效。新增 ``decision_sequence`` 只在决策边界（人工决策落库、
   取消运行使挂起 Action 失效）前移，决策契约改绑它；``command_sequence`` 对外
   语义不变。回填为当前 command_sequence，使迁移前已批准未执行的决策
   （其 supervision_ref.revision == 当时的 command_sequence）在迁移后仍然有效。

Revision ID: 20260904_0096
Revises: 20260904_0095
Create Date: 2026-09-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "20260904_0096"
down_revision: str | Sequence[str] | None = "20260904_0095"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "emerging_role_candidates",
        sa.Column(
            "core_responsibilities",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "emerging_role_candidates",
        sa.Column(
            "application_scenarios",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )

    op.add_column(
        "agent_supervision_sessions",
        sa.Column(
            "decision_sequence",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.create_check_constraint(
        "ck_agent_supervision_decision_sequence",
        "agent_supervision_sessions",
        "decision_sequence >= 0",
    )
    # 迁移前落库的决策契约把 supervision_ref.revision 绑在当时的 command_sequence 上；
    # 让 decision_sequence 从同一个值起步，已批准未执行的 Action 才不会因迁移失效。
    op.execute(
        "UPDATE agent_supervision_sessions SET decision_sequence = command_sequence"
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_agent_supervision_decision_sequence",
        "agent_supervision_sessions",
        type_="check",
    )
    op.drop_column("agent_supervision_sessions", "decision_sequence")
    op.drop_column("emerging_role_candidates", "application_scenarios")
    op.drop_column("emerging_role_candidates", "core_responsibilities")
