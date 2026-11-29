import enum
from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.models.enums import ActivityAction, _enum_values


class ActivityLogs(Base):
    __tablename__ = "activity_logs"

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
    )

    # Nullable: system events (e.g. failed login attempts) have no account yet.
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
        index=True,
    )

    action: Mapped[ActivityAction] = mapped_column(
        Enum(ActivityAction, name="activity_action", values_callable=_enum_values),
        nullable=False,
    )

    # Nullable: not every action concerns a file.
    # SET NULL: deleting a file (e.g. via a patient cascade) must not be blocked by
    # the audit trail; the log entry stays, only the reference is dropped.
    file_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("files.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Links share actions to the grant they concern so the owner can read the
    # complete trail of one grant, including actions performed by the requester.
    # SET NULL: the audit entry survives even if a grant row is ever removed.
    share_grant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("share_grants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    user: Mapped["User | None"] = relationship(
        "User",
        back_populates="activity_logs",
    )
    file: Mapped["Files | None"] = relationship("Files")
    share_grant: Mapped["ShareGrant | None"] = relationship("ShareGrant")
