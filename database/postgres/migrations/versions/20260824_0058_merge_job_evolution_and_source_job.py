"""merge job evolution and source job discovery

文件名按仓库约定（YYYYMMDD_NNNN_描述）重命名；Revision ID 保持 alembic 自动生成的
5cc2f6fc2da3，已 stamp 到该修订的数据库不受影响。

Revision ID: 5cc2f6fc2da3
Revises: 20260823_0057, 20260823_0058
Create Date: 2026-08-24 08:28:11.096293
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '5cc2f6fc2da3'
down_revision: Union[str, Sequence[str], None] = ('20260823_0057', '20260823_0058')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
