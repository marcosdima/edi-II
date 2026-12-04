from datetime import UTC, datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .extensions import db

RESERVED_USERNAMES: frozenset[str] = frozenset({"ai", "system"})
SENDER_TYPES: frozenset[str] = frozenset({"user", "ai", "system"})


def is_reserved_username(username: str) -> bool:
    """Return True if username is reserved for non-human system/AI identities."""
    return username.strip().lower() in RESERVED_USERNAMES


class User(db.Model):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))

    participations: Mapped[list["Participant"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="select",
    )
    messages: Mapped[list["Message"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="select",
    )

    def __init__(self, username: str, display_name: str | None = None) -> None:
        self.username = username.strip().lower()
        self.display_name = display_name.strip() if display_name else self.username

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "display_name": self.display_name,
            "created_at": self.created_at.isoformat(),
        }


class Conversation(db.Model):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120), default="Untitled Conversation")
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))

    participants: Mapped[list["Participant"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        lazy="joined",
    )
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        lazy="select",
    )

    def __init__(self, title: str = "Untitled Conversation") -> None:
        self.title = title

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "created_at": self.created_at.isoformat(),
        }


class Participant(db.Model):
    __tablename__ = "conversation_participants"

    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    joined_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))

    conversation: Mapped["Conversation"] = relationship(back_populates="participants")
    user: Mapped["User"] = relationship(back_populates="participations", lazy="joined")

    def __init__(self, conversation_id: int, user_id: int) -> None:
        self.conversation_id = conversation_id
        self.user_id = user_id

    @property
    def username(self) -> str:
        return self.user.username if self.user is not None else ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "username": self.username,
            "joined_at": self.joined_at.isoformat(),
        }


class Message(db.Model):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("sender_type IN ('user', 'ai', 'system')", name="ck_messages_sender_type"),
        CheckConstraint(
            "(sender_type = 'user' AND user_id IS NOT NULL) "
            "OR (sender_type IN ('ai', 'system') AND user_id IS NULL)",
            name="ck_messages_user_sender_consistency",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    sender_type: Mapped[str] = mapped_column(String(16), nullable=False, default="user")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")
    user: Mapped["User | None"] = relationship(back_populates="messages", lazy="joined")

    def __init__(
        self,
        conversation_id: int,
        content: str,
        user_id: int | None = None,
        sender_type: str = "user",
    ) -> None:
        self.conversation_id = conversation_id
        self.user_id = user_id
        self.sender_type = sender_type
        self.content = content

    @property
    def sender(self) -> str:
        """Resolved sender identifier for API compatibility ('ai'/'system' or username)."""
        if self.sender_type == "user" and self.user is not None:
            return self.user.username
        return self.sender_type

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "user_id": self.user_id,
            "sender": self.sender,
            "sender_type": self.sender_type,
            "content": self.content,
            "created_at": self.created_at.isoformat(),
        }
