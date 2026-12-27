"""Masked analyst view, bizpulse_analyst role, and revoked internal tables.

Revision ID: 0002_analyst_access
Revises: 0001_initial_schema
Create Date: 2026-12-24
"""

from pathlib import Path

from alembic import op

revision = "0002_analyst_access"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None

SQL_PATH = Path(__file__).resolve().parents[2] / "database" / "analyst_access.sql"


def upgrade() -> None:
    op.get_bind().exec_driver_sql(SQL_PATH.read_text(encoding="utf-8"))


def downgrade() -> None:
    # Role là đối tượng cấp cluster nên được giữ lại; chỉ gỡ view và schema.
    op.execute("DROP SCHEMA IF EXISTS analyst_safe CASCADE;")
