"""add digital signature tables

Revision ID: c2d3e4f5a6b7
Revises: f1a2b3c4d5e6
Create Date: 2026-11-30 17:00:00.000000

Tugas 3 adds two tables and one nullable self-FK on files:

    users.id 1 ──< signing_keys 1 ──< document_signatures >── 1 files
    files.id 1 ──< files.signed_from_file_id (signed copy -> plain original)

The five new activity labels are appended to the existing enum. PostgreSQL
cannot drop one enum label, so the downgrade leaves them in place.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c2d3e4f5a6b7"
down_revision: str | Sequence[str] | None = "f1a2b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SIGNING_ACTIONS = (
    "sign_keygen",
    "sign_document",
    "sign_pin_failed",
    "sign_verify",
    "sign_key_revoke",
)

SIGNING_KEY_STATUS = postgresql.ENUM(
    "active", "revoked", name="signing_key_status", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()

    for label in SIGNING_ACTIONS:
        bind.execute(
            sa.text(f"ALTER TYPE activity_action ADD VALUE IF NOT EXISTS '{label}'")
        )

    SIGNING_KEY_STATUS.create(bind, checkfirst=True)

    op.create_table(
        "signing_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("public_key_spki", sa.LargeBinary(), nullable=False),
        sa.Column("certificate_der", sa.LargeBinary(), nullable=False),
        sa.Column("fingerprint_sha256", sa.LargeBinary(), nullable=False),
        sa.Column("private_key_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("kdf_salt", sa.LargeBinary(), nullable=False),
        sa.Column("kdf_params", postgresql.JSON(), nullable=False),
        sa.Column(
            "failed_attempts",
            sa.SmallInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", SIGNING_KEY_STATUS, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "length(fingerprint_sha256) = 32", name="ck_signing_keys_fingerprint_len"
        ),
        sa.CheckConstraint("length(kdf_salt) = 16", name="ck_signing_keys_salt_len"),
        sa.CheckConstraint(
            "failed_attempts >= 0", name="ck_signing_keys_attempts_non_negative"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fingerprint_sha256"),
    )
    op.create_index("ix_signing_keys_user_id", "signing_keys", ["user_id"])
    op.create_index(
        "uq_signing_keys_active_user",
        "signing_keys",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "document_signatures",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("signed_file_id", sa.Uuid(), nullable=False),
        sa.Column("source_file_id", sa.Uuid(), nullable=True),
        sa.Column("signing_key_id", sa.Uuid(), nullable=False),
        sa.Column("byte_range", postgresql.ARRAY(sa.BigInteger()), nullable=False),
        sa.Column("document_digest", sa.LargeBinary(), nullable=False),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason_encrypted", sa.LargeBinary(), nullable=True),
        sa.CheckConstraint(
            "length(document_digest) = 32", name="ck_document_signatures_digest_len"
        ),
        sa.CheckConstraint(
            "array_length(byte_range, 1) = 4",
            name="ck_document_signatures_byte_range_len",
        ),
        sa.ForeignKeyConstraint(
            ["signed_file_id"], ["files.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["source_file_id"], ["files.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["signing_key_id"], ["signing_keys.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("signed_file_id"),
    )
    op.create_index(
        "ix_document_signatures_source_file_id",
        "document_signatures",
        ["source_file_id"],
    )
    op.create_index(
        "ix_document_signatures_signing_key_id",
        "document_signatures",
        ["signing_key_id"],
    )

    op.add_column(
        "files", sa.Column("signed_from_file_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        "fk_files_signed_from_file_id",
        "files",
        "files",
        ["signed_from_file_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_files_signed_from_file_id", "files", ["signed_from_file_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_files_signed_from_file_id", table_name="files")
    op.drop_constraint("fk_files_signed_from_file_id", "files", type_="foreignkey")
    op.drop_column("files", "signed_from_file_id")

    op.drop_index("ix_document_signatures_signing_key_id", table_name="document_signatures")
    op.drop_index("ix_document_signatures_source_file_id", table_name="document_signatures")
    op.drop_table("document_signatures")

    op.drop_index("uq_signing_keys_active_user", table_name="signing_keys")
    op.drop_index("ix_signing_keys_user_id", table_name="signing_keys")
    op.drop_table("signing_keys")
    SIGNING_KEY_STATUS.drop(op.get_bind(), checkfirst=True)
