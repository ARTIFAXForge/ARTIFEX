"""rebuild skill categories as a flat universal taxonomy

Revision ID: 20260803_0018
Revises: 20260801_0017
Create Date: 2026-08-03
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260803_0018"
down_revision: str | Sequence[str] | None = "20260801_0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_CATEGORY_CHECK = (
    "category IN ('software_development', 'data_ai', 'digital_tools', "
    "'infrastructure_network', 'cybersecurity_privacy', "
    "'hardware_automation', 'science_engineering', "
    "'quantitative_methods', 'business_finance', 'sales_marketing', "
    "'operations_supply_chain', 'service_customer', "
    "'law_policy_compliance', 'quality_safety', 'domain_knowledge', "
    "'design_creative', 'education_training', "
    "'language_communication', 'interpersonal', "
    "'management_leadership', 'physical_practical')"
)


def upgrade() -> None:
    op.drop_constraint("ck_skills_category", "skills", type_="check")
    op.execute(
        sa.text(
            """
            UPDATE skills
            SET category = CASE category
                WHEN 'programming_language' THEN 'software_development'
                WHEN 'framework' THEN 'software_development'
                WHEN 'database' THEN 'data_ai'
                WHEN 'cloud_native' THEN 'infrastructure_network'
                WHEN 'ai_foundation' THEN 'data_ai'
                WHEN 'ai_application' THEN 'data_ai'
                WHEN 'data_engineering' THEN 'data_ai'
                WHEN 'iot' THEN 'hardware_automation'
                WHEN 'engineering_practice' THEN 'science_engineering'
                WHEN 'soft_skill' THEN 'interpersonal'
                ELSE category
            END
            WHERE category IN (
                'programming_language', 'framework', 'database',
                'cloud_native', 'ai_foundation', 'ai_application',
                'data_engineering', 'iot', 'engineering_practice', 'soft_skill'
            )
            """
        )
    )
    op.create_check_constraint(
        "ck_skills_category",
        "skills",
        _CATEGORY_CHECK,
    )


def downgrade() -> None:
    op.drop_constraint("ck_skills_category", "skills", type_="check")
    op.execute(
        sa.text(
            """
            UPDATE skills
            SET category = CASE category
                WHEN 'software_development' THEN 'programming_language'
                WHEN 'data_ai' THEN 'data_engineering'
                WHEN 'digital_tools' THEN 'engineering_practice'
                WHEN 'infrastructure_network' THEN 'cloud_native'
                WHEN 'cybersecurity_privacy' THEN 'engineering_practice'
                WHEN 'hardware_automation' THEN 'iot'
                WHEN 'science_engineering' THEN 'engineering_practice'
                WHEN 'quantitative_methods' THEN 'data_engineering'
                WHEN 'business_finance' THEN 'engineering_practice'
                WHEN 'sales_marketing' THEN 'soft_skill'
                WHEN 'operations_supply_chain' THEN 'engineering_practice'
                WHEN 'service_customer' THEN 'soft_skill'
                WHEN 'law_policy_compliance' THEN 'engineering_practice'
                WHEN 'quality_safety' THEN 'engineering_practice'
                WHEN 'domain_knowledge' THEN 'engineering_practice'
                WHEN 'design_creative' THEN 'engineering_practice'
                WHEN 'education_training' THEN 'soft_skill'
                WHEN 'language_communication' THEN 'soft_skill'
                WHEN 'interpersonal' THEN 'soft_skill'
                WHEN 'management_leadership' THEN 'soft_skill'
                WHEN 'physical_practical' THEN 'engineering_practice'
                ELSE category
            END
            """
        )
    )
    op.create_check_constraint(
        "ck_skills_category",
        "skills",
        "category IN ('programming_language', 'framework', 'database', "
        "'cloud_native', 'ai_foundation', 'ai_application', "
        "'data_engineering', 'iot', 'engineering_practice', 'soft_skill')",
    )
