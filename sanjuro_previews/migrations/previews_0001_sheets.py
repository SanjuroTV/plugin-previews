"""Seek previews' table

`preview_sheets` holds, by file fingerprint, the sheets of frames made for that file: read by primary key for the
watch page and the queue.

Revision ID: previews_0001
Revises:
Create Date: 2026-12-13
"""
import sqlalchemy as sa
from alembic import op

revision = "previews_0001"
down_revision = None
branch_labels = ("previews",)
# No `depends_on` a core revision: a plugin's migrations run only once the core's are done.
depends_on = None


def upgrade():
    op.create_table(
        "preview_sheets",
        sa.Column("fingerprint", sa.String(64), primary_key=True),
        sa.Column("tag", sa.String(32), nullable=False),
        sa.Column("chosen", sa.Integer, nullable=False),
        sa.Column("every", sa.Integer, nullable=False),
        sa.Column("width", sa.Integer, nullable=False),
        sa.Column("height", sa.Integer, nullable=False),
        sa.Column("columns", sa.Integer, nullable=False),
        sa.Column("rows", sa.Integer, nullable=False),
        sa.Column("count", sa.Integer, nullable=False),
        sa.Column("sheets", sa.Integer, nullable=False),
        sa.Column("bytes", sa.Integer, nullable=False),
        sa.Column("seconds", sa.Float, nullable=False),
        sa.Column("made_at", sa.DateTime, nullable=False),
    )


def downgrade():
    op.drop_table("preview_sheets")
