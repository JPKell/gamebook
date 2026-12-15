"""users and auth: multi-user accounts, OIDC sessions and series ownership

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-12 12:15:00.000000
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

from gamebook.ids import new_id

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user",
        sa.Column("oidc_sub", sa.String(length=255), nullable=True),
        sa.Column("username", sa.String(length=200), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("groups", sa.JSON(), nullable=False),
        sa.Column("is_admin", sa.Boolean(), nullable=False),
        sa.Column("demo_seeded", sa.Boolean(), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user")),
    )
    op.create_index(op.f("ix_user_oidc_sub"), "user", ["oidc_sub"], unique=True)
    op.create_index(op.f("ix_user_username"), "user", ["username"], unique=False)

    op.create_table(
        "user_session",
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("oidc_sid", sa.String(length=255), nullable=True),
        sa.Column("access_token", sa.Text(), nullable=True),
        sa.Column("refresh_token", sa.Text(), nullable=True),
        sa.Column("id_token", sa.Text(), nullable=True),
        sa.Column("scope", sa.String(length=500), nullable=False),
        sa.Column("access_token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_user_session_user_id_user"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_session")),
    )
    op.create_index(op.f("ix_user_session_token_hash"), "user_session", ["token_hash"], unique=True)
    op.create_index(op.f("ix_user_session_user_id"), "user_session", ["user_id"], unique=False)

    op.create_table(
        "oidc_auth_state",
        sa.Column("state", sa.String(length=128), nullable=False),
        sa.Column("nonce", sa.String(length=128), nullable=False),
        sa.Column("code_verifier", sa.String(length=128), nullable=False),
        sa.Column("next_path", sa.String(length=500), nullable=False),
        sa.Column("extra", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("state", name=op.f("pk_oidc_auth_state")),
    )

    with op.batch_alter_table("series", schema=None) as batch_op:
        batch_op.add_column(sa.Column("owner_id", sa.String(length=36), nullable=True))
        batch_op.drop_constraint("uq_series_key", type_="unique")
        batch_op.create_unique_constraint(batch_op.f("uq_series_owner_id_key"), ["owner_id", "key"])
        batch_op.create_index(batch_op.f("ix_series_owner_id"), ["owner_id"], unique=False)
        batch_op.create_foreign_key(
            batch_op.f("fk_series_owner_id_user"),
            "user",
            ["owner_id"],
            ["id"],
            ondelete="CASCADE",
        )

    with op.batch_alter_table("job", schema=None) as batch_op:
        batch_op.add_column(sa.Column("owner_id", sa.String(length=36), nullable=True))
        batch_op.create_index(batch_op.f("ix_job_owner_id"), ["owner_id"], unique=False)
        batch_op.create_foreign_key(
            batch_op.f("fk_job_owner_id_user"),
            "user",
            ["owner_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("llm_call", schema=None) as batch_op:
        batch_op.add_column(sa.Column("owner_id", sa.String(length=36), nullable=True))
        batch_op.create_index(batch_op.f("ix_llm_call_owner_id"), ["owner_id"], unique=False)
        batch_op.create_foreign_key(
            batch_op.f("fk_llm_call_owner_id_user"),
            "user",
            ["owner_id"],
            ["id"],
            ondelete="SET NULL",
        )

    # Link any pre-existing data (existing series/jobs/llm calls) to the legacy `jpk` user.
    # On a fresh empty DB (e.g. unit tests) nothing is created.
    conn = op.get_bind()
    existing_series = conn.execute(sa.text("SELECT COUNT(*) FROM series")).scalar() or 0
    if existing_series > 0:
        jpk_id = new_id()
        now = datetime.now(UTC)
        conn.execute(
            sa.text(
                'INSERT INTO "user" '
                "(id, oidc_sub, username, display_name, email, groups, is_admin, demo_seeded, "
                "last_login_at, created_at, updated_at) "
                "VALUES (:id, NULL, :username, :display_name, NULL, '[]', 1, 1, NULL, :now, :now)"
            ),
            {"id": jpk_id, "username": "jpk", "display_name": "jpk", "now": now},
        )
        conn.execute(
            sa.text("UPDATE series SET owner_id = :uid WHERE owner_id IS NULL"), {"uid": jpk_id}
        )
        conn.execute(
            sa.text("UPDATE job SET owner_id = :uid WHERE owner_id IS NULL"), {"uid": jpk_id}
        )
        conn.execute(
            sa.text("UPDATE llm_call SET owner_id = :uid WHERE owner_id IS NULL"), {"uid": jpk_id}
        )


def downgrade() -> None:
    with op.batch_alter_table("llm_call", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_llm_call_owner_id_user"), type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_llm_call_owner_id"))
        batch_op.drop_column("owner_id")

    with op.batch_alter_table("job", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_job_owner_id_user"), type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_job_owner_id"))
        batch_op.drop_column("owner_id")

    with op.batch_alter_table("series", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_series_owner_id_user"), type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_series_owner_id"))
        batch_op.drop_constraint(batch_op.f("uq_series_owner_id_key"), type_="unique")
        batch_op.create_unique_constraint("uq_series_key", ["key"])
        batch_op.drop_column("owner_id")

    op.drop_table("oidc_auth_state")
    op.drop_index(op.f("ix_user_session_user_id"), table_name="user_session")
    op.drop_index(op.f("ix_user_session_token_hash"), table_name="user_session")
    op.drop_table("user_session")
    op.drop_index(op.f("ix_user_username"), table_name="user")
    op.drop_index(op.f("ix_user_oidc_sub"), table_name="user")
    op.drop_table("user")
