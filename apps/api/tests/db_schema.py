"""Expected database schema for SiArsip, transcribed from the ER diagram.

Legend used by the diagram:
    PK  primary key          FK  foreign key
    UQ  unique               KEY ciphertext / wrapped key
    name?  nullable column

Relationships:
    users.id      1 ──< patients.owner_id   (exactly one, NOT NULL)  "owns"
    users.id      1 ──< files.owner_id      (exactly one, NOT NULL)  "owns" (denormalised)
    patients.id   1 ──< files.patient_id    (exactly one, NOT NULL)  "has"
    users.id      0 ──< activity_logs.user_id?  (nullable)           "acts"
    files.id      0 ──< activity_logs.file_id?  (nullable)           "logged_in"
"""

from dataclasses import dataclass, field

UUID = "uuid"
BYTEA = "bytea"
VARCHAR = "character varying"
BIGINT = "bigint"
SMALLINT = "smallint"
INTEGER = "integer"
TIMESTAMPTZ = "timestamp with time zone"
JSON = "json"
ARRAY = "ARRAY"


@dataclass(frozen=True)
class Column:
    type: str
    length: int | None = None
    nullable: bool = False
    # For enum columns: expected labels in order.
    enum: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Table:
    name: str
    # A single column name, or a tuple for a composite primary key.
    primary_key: str | tuple[str, ...]
    columns: dict[str, Column]
    # Single-column uniques are declared on the column spec (UQ flag in the diagram).
    unique: set[str] = field(default_factory=set)
    # Composite uniques, rendered with a horizontal UQ bar under both columns.
    composite_unique: set[frozenset[str]] = field(default_factory=set)
    # Foreign key column -> referenced table. All FKs point at the referenced table's PK.
    foreign_keys: dict[str, str] = field(default_factory=dict)


USERS = Table(
    name="users",
    primary_key="id",
    columns={
        "id": Column(UUID),
        "name": Column(VARCHAR, 255),
        "email": Column(VARCHAR, 320),
        "password_hash": Column(VARCHAR, 255),
        "stego_key_wrapped?": Column(BYTEA, nullable=True),
        "created_at": Column(TIMESTAMPTZ),
    },
    unique={"email"},
)

PATIENTS = Table(
    name="patients",
    primary_key="id",
    columns={
        "id": Column(UUID),
        "owner_id": Column(UUID),
        "data_encrypted": Column(BYTEA),
        "data_nonce": Column(BYTEA, 12),
        "dek_wrapped": Column(BYTEA),
        "created_at": Column(TIMESTAMPTZ),
        "updated_at": Column(TIMESTAMPTZ),
    },
    foreign_keys={"owner_id": "users"},
)

FILES = Table(
    name="files",
    primary_key="id",
    columns={
        "id": Column(UUID),
        "owner_id": Column(UUID),
        "patient_id": Column(UUID),
        "category": Column(
            "file_category",
            enum=("identity_scan", "office_document", "video", "clinical_image"),
        ),
        "pdp_class": Column("pdp_class", enum=("specific", "general")),
        "mime_type": Column(VARCHAR, 127),
        "size_bytes": Column(BIGINT),
        "original_name_encrypted": Column(BYTEA),
        "sha256_plain": Column(BYTEA, 32),
        "algorithm": Column("cipher_algorithm", enum=("aes-gcm", "des-cbc", "rc4")),
        "format_version": Column(SMALLINT),
        "iv?": Column(BYTEA, nullable=True),
        "auth_tag": Column(BYTEA),
        "dek_wrapped": Column(BYTEA),
        "mac_key_wrapped?": Column(BYTEA, nullable=True),
        "storage_key": Column(VARCHAR, 255),
        "signed_from_file_id?": Column(UUID, nullable=True),
        "created_at": Column(TIMESTAMPTZ),
    },
    unique={"storage_key"},
    foreign_keys={
        "owner_id": "users",
        "patient_id": "patients",
        "signed_from_file_id": "files",
    },
)

ACTIVITY_LOGS = Table(
    name="activity_logs",
    primary_key="id",
    columns={
        "id": Column(BIGINT),
        "user_id?": Column(UUID, nullable=True),
        "action": Column(
            "activity_action",
            enum=(
                "upload",
                "download",
                "view",
                "update",
                "delete",
                "login",
                "logout",
                "share_image",
                "share_request",
                "share_approve",
                "share_reject",
                "share_open",
                "share_key_failed",
                "share_revoke",
                "sign_keygen",
                "sign_document",
                "sign_pin_failed",
                "sign_verify",
                "sign_key_revoke",
            ),
        ),
        "file_id?": Column(UUID, nullable=True),
        "share_grant_id?": Column(UUID, nullable=True),
        "created_at": Column(TIMESTAMPTZ),
    },
    foreign_keys={"user_id": "users", "file_id": "files", "share_grant_id": "share_grants"},
)

SHARE_REQUESTS = Table(
    name="share_requests",
    primary_key="id",
    columns={
        "id": Column(UUID),
        "requester_id": Column(UUID),
        "owner_email_lower": Column(VARCHAR, 320),
        "owner_id?": Column(UUID, nullable=True),
        "reason_encrypted": Column(BYTEA),
        "requester_pubkey_spki": Column(BYTEA),
        "pubkey_fingerprint": Column(VARCHAR, 32),
        "status": Column(
            "share_request_status",
            enum=("pending", "approved", "rejected", "revoked", "expired", "locked"),
        ),
        "created_at": Column(TIMESTAMPTZ),
        "decided_at?": Column(TIMESTAMPTZ, nullable=True),
    },
    foreign_keys={"requester_id": "users", "owner_id": "users"},
)

SHARE_GRANTS = Table(
    name="share_grants",
    primary_key="id",
    columns={
        "id": Column(UUID),
        "request_id": Column(UUID),
        "patient_id": Column(UUID),
        "share_key_wrapped?": Column(BYTEA, nullable=True),
        "patient_snapshot_encrypted?": Column(BYTEA, nullable=True),
        "expires_at": Column(TIMESTAMPTZ),
        "failed_attempts": Column(INTEGER),
        "revoked_at?": Column(TIMESTAMPTZ, nullable=True),
        "created_at": Column(TIMESTAMPTZ),
    },
    foreign_keys={"request_id": "share_requests", "patient_id": "patients"},
)

SHARE_GRANT_FILES = Table(
    name="share_grant_files",
    primary_key=("grant_id", "file_id"),
    columns={
        "grant_id": Column(UUID),
        "file_id": Column(UUID),
        "dek_wrapped_by_share?": Column(BYTEA, nullable=True),
        "mac_key_wrapped_by_share?": Column(BYTEA, nullable=True),
    },
    foreign_keys={"grant_id": "share_grants", "file_id": "files"},
)

SIGNING_KEYS = Table(
    name="signing_keys",
    primary_key="id",
    columns={
        "id": Column(UUID),
        "user_id": Column(UUID),
        "public_key_spki": Column(BYTEA),
        "certificate_der": Column(BYTEA),
        "fingerprint_sha256": Column(BYTEA, 32),
        "private_key_encrypted?": Column(BYTEA, nullable=True),
        "kdf_salt": Column(BYTEA, 16),
        "kdf_params": Column(JSON),
        "failed_attempts": Column(SMALLINT),
        "locked_until?": Column(TIMESTAMPTZ, nullable=True),
        "status": Column("signing_key_status", enum=("active", "revoked")),
        "created_at": Column(TIMESTAMPTZ),
        "revoked_at?": Column(TIMESTAMPTZ, nullable=True),
    },
    unique={"fingerprint_sha256"},
    foreign_keys={"user_id": "users"},
)

DOCUMENT_SIGNATURES = Table(
    name="document_signatures",
    primary_key="id",
    columns={
        "id": Column(UUID),
        "signed_file_id": Column(UUID),
        "source_file_id?": Column(UUID, nullable=True),
        "signing_key_id": Column(UUID),
        "byte_range": Column(ARRAY),
        "document_digest": Column(BYTEA, 32),
        "signed_at": Column(TIMESTAMPTZ),
        "reason_encrypted?": Column(BYTEA, nullable=True),
    },
    unique={"signed_file_id"},
    foreign_keys={
        "signed_file_id": "files",
        "source_file_id": "files",
        "signing_key_id": "signing_keys",
    },
)

TABLES: dict[str, Table] = {
    t.name: t
    for t in (
        USERS,
        PATIENTS,
        FILES,
        ACTIVITY_LOGS,
        SHARE_REQUESTS,
        SHARE_GRANTS,
        SHARE_GRANT_FILES,
        SIGNING_KEYS,
        DOCUMENT_SIGNATURES,
    )
}


def real_columns(table: Table) -> dict[str, Column]:
    """{column_name: Column} with the diagram's trailing '?' stripped."""
    return {name.rstrip("?"): col for name, col in table.columns.items()}


def nullable_columns(table: Table) -> set[str]:
    return {name.rstrip("?") for name, col in table.columns.items() if col.nullable}


def non_nullable_columns(table: Table) -> set[str]:
    return {name.rstrip("?") for name, col in table.columns.items() if not col.nullable}
