"""add cross-account sharing tables

Revision ID: f1a2b3c4d5e6
Revises: b7c2d1e4a9f0
Create Date: 2026-11-29 10:00:00.000000

Tugas 2 adds one hierarchy:

    share_requests 1 ──< share_grants 1 ──< share_grant_files >── 1 files

The new activity labels are appended to the existing activity_action enum; a
grant-scoped audit column is added to activity_logs. PostgreSQL cannot remove a
single enum label, so the downgrade leaves the six sharing labels in place.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, Sequence[str], None] = "b7c2d1e4a9f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHARE_ACTIONS = (
    "share_request",
    "share_approve",
    "share_reject",
    "share_open",
    "share_key_failed",
    "share_revoke",
)

SHARE_REQUEST_STATUS = postgresql.ENUM(
    "pending",
    "approved",
    "rejected",
    "revoked",
    "expired",
    "locked",
    name="share_request_status",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()

    # 1. Extend the audit enum. ADD VALUE IF NOT EXISTS keeps this idempotent for
    #    databases where a label was already patched in by hand.
    for label in SHARE_ACTIONS:
        bind.execute(
            sa.text(f"ALTER TYPE activity_action ADD VALUE IF NOT EXISTS '{label}'")
        )

    # 2. Request lifecycle enum and the three tables.
    SHARE_REQUEST_STATUS.create(bind, checkfirst=True)

    op.create_table(
        "share_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("requester_id", sa.Uuid(), nullable=False),
        sa.Column("owner_email_lower", sa.String(length=320), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("reason_encrypted", sa.LargeBinary(), nullable=False),
        sa.Column("requester_pubkey_spki", sa.LargeBinary(), nullable=False),
        sa.Column("pubkey_fingerprint", sa.String(length=32), nullable=False),
        sa.Column("status", SHARE_REQUEST_STATUS, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "length(pubkey_fingerprint) = 32",
            name="ck_share_requests_fingerprint_len",
        ),
        sa.CheckConstraint(
            "length(requester_pubkey_spki) > 0",
            name="ck_share_requests_pubkey_not_empty",
        ),
        sa.ForeignKeyConstraint(["requester_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_share_requests_requester_id", "share_requests", ["requester_id"])
    op.create_index(
        "ix_share_requests_owner_email_lower", "share_requests", ["owner_email_lower"]
    )
    op.create_index("ix_share_requests_owner_id", "share_requests", ["owner_id"])
    op.create_index("ix_share_requests_status", "share_requests", ["status"])

    op.create_table(
        "share_grants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("patient_id", sa.Uuid(), nullable=False),
        sa.Column("share_key_wrapped", sa.LargeBinary(), nullable=True),
        sa.Column("patient_snapshot_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "failed_attempts",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "failed_attempts >= 0", name="ck_share_grants_attempts_non_negative"
        ),
        sa.ForeignKeyConstraint(
            ["request_id"], ["share_requests.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_share_grants_request_id", "share_grants", ["request_id"])
    op.create_index("ix_share_grants_patient_id", "share_grants", ["patient_id"])
    op.create_index("ix_share_grants_expires_at", "share_grants", ["expires_at"])

    op.create_table(
        "share_grant_files",
        sa.Column("grant_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("dek_wrapped_by_share", sa.LargeBinary(), nullable=True),
        sa.Column("mac_key_wrapped_by_share", sa.LargeBinary(), nullable=True),
        sa.ForeignKeyConstraint(["grant_id"], ["share_grants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["file_id"], ["files.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("grant_id", "file_id"),
    )
    op.create_index("ix_share_grant_files_file_id", "share_grant_files", ["file_id"])

    # 3. Grant-scoped audit trail. SET NULL so deleting a grant never blocks on
    #    the log table; the audit entry itself survives.
    op.add_column("activity_logs", sa.Column("share_grant_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_activity_logs_share_grant_id",
        "activity_logs",
        "share_grants",
        ["share_grant_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_activity_logs_share_grant_id", "activity_logs", ["share_grant_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_activity_logs_share_grant_id", table_name="activity_logs")
    op.drop_constraint(
        "fk_activity_logs_share_grant_id", "activity_logs", type_="foreignkey"
    )
    op.drop_column("activity_logs", "share_grant_id")

    op.drop_index("ix_share_grant_files_file_id", table_name="share_grant_files")
    op.drop_table("share_grant_files")
    op.drop_index("ix_share_grants_expires_at", table_name="share_grants")
    op.drop_index("ix_share_grants_patient_id", table_name="share_grants")
    op.drop_index("ix_share_grants_request_id", table_name="share_grants")
    op.drop_table("share_grants")
    op.drop_index("ix_share_requests_status", table_name="share_requests")
    op.drop_index("ix_share_requests_owner_id", table_name="share_requests")
    op.drop_index("ix_share_requests_owner_email_lower", table_name="share_requests")
    op.drop_index("ix_share_requests_requester_id", table_name="share_requests")
    op.drop_table("share_requests")
    SHARE_REQUEST_STATUS.drop(op.get_bind(), checkfirst=True)
    # The six activity_action labels stay: PostgreSQL cannot drop one value.
