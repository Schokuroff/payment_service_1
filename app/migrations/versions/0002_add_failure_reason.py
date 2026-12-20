"""Колонка payments.failure_reason (ADR-0032).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

# op.f: имя готовое, соглашение об именах из app/models/base.py к нему не применять

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("failure_reason", sa.String(32), nullable=True))
    op.create_check_constraint(
        op.f("ck_payments_failure_reason_known"),
        "payments",
        "failure_reason IS NULL OR failure_reason IN ('insufficient_funds', 'card_declined', 'limit_exceeded')",
    )
    op.create_check_constraint(
        op.f("ck_payments_failure_reason_only_failed"),
        "payments",
        "failure_reason IS NULL OR status = 'failed'",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_payments_failure_reason_only_failed"), "payments", type_="check")
    op.drop_constraint(op.f("ck_payments_failure_reason_known"), "payments", type_="check")
    op.drop_column("payments", "failure_reason")
