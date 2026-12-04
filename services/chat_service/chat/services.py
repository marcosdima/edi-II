import json
import os
import urllib.error
import urllib.request

from .extensions import db
from .models import (
    SENDER_TYPES,
    Conversation,
    Message,
    Participant,
    User,
    is_reserved_username,
)


class UserService:
    """Business service handling user identity and registration."""

    @staticmethod
    def register(username: str, display_name: str | None = None) -> tuple[User, bool]:
        """Registers a human user if not exists. Returns (User, was_created)."""
        clean_user = username.strip().lower()
        if is_reserved_username(clean_user):
            raise ValueError(f"Username '{clean_user}' is reserved and cannot be registered.")

        existing = User.query.filter_by(username=clean_user).first()
        if existing:
            return existing, False

        user = User(username=clean_user, display_name=display_name)
        db.session.add(user)
        db.session.commit()
        return user, True

    @staticmethod
    def get_by_username(username: str) -> User | None:
        """Retrieves human user by username (never matches reserved system identities)."""
        clean_user = username.strip().lower()
        if is_reserved_username(clean_user):
            return None
        return User.query.filter_by(username=clean_user).first()

    @staticmethod
    def list_users(limit: int = 100) -> list[User]:
        """Lists registered human users."""
        return User.query.order_by(User.username.asc()).limit(limit).all()


class ConversationService:
    """Business service handling conversation lifecycle and transactions."""

    @staticmethod
    def create(title: str, participants: list[str]) -> Conversation:
        """Creates a conversation and associates existing registered participants."""
        clean_names = [username.strip().lower() for username in participants]
        reserved = [name for name in clean_names if is_reserved_username(name)]
        if reserved:
            raise ValueError(
                f"Reserved username(s) cannot join conversations: {', '.join(reserved)}."
            )

        users: list[User] = []
        missing: list[str] = []
        for name in clean_names:
            user = UserService.get_by_username(name)
            if user is None:
                missing.append(name)
            else:
                users.append(user)

        if missing:
            raise ValueError(
                f"Unregistered user(s): {', '.join(missing)}. Register before creating a conversation."
            )

        clean_title = title.strip() if isinstance(title, str) else ""
        conversation = Conversation(title=clean_title or "Conver")
        db.session.add(conversation)
        db.session.flush()

        if not clean_title:
            conversation.title = f"Conver #{conversation.id}"

        for user in users:
            db.session.add(Participant(conversation_id=conversation.id, user_id=user.id))

        db.session.commit()
        return conversation

    @staticmethod
    def get_by_id(conv_id: int) -> Conversation | None:
        """Retrieves a conversation by primary key."""
        return db.session.get(Conversation, conv_id)

    @staticmethod
    def update_title(conv_id: int, new_title: str) -> Conversation | None:
        """Updates conversation title and persists change."""
        conversation = db.session.get(Conversation, conv_id)
        if conversation:
            conversation.title = new_title
            db.session.commit()
        return conversation

    @staticmethod
    def clear_messages(conv_id: int) -> int:
        """Deletes all messages in a conversation and commits."""
        deleted_count = Message.query.filter_by(conversation_id=conv_id).delete()
        db.session.commit()
        return deleted_count


class ParticipantService:
    """Business service handling conversation participant operations."""

    @staticmethod
    def add_participant(conv_id: int, username: str) -> Participant:
        """Adds a human user to a conversation if not already present."""
        clean_name = username.strip().lower()
        user, _ = UserService.register(clean_name)

        existing = Participant.query.filter_by(conversation_id=conv_id, user_id=user.id).first()
        if existing:
            return existing

        participant = Participant(conversation_id=conv_id, user_id=user.id)
        db.session.add(participant)
        db.session.commit()
        return participant

    @staticmethod
    def remove_participant(conv_id: int, username: str) -> bool:
        """Removes a participant from a conversation."""
        user = UserService.get_by_username(username)
        if not user:
            return False
        participant = Participant.query.filter_by(conversation_id=conv_id, user_id=user.id).first()
        if not participant:
            return False

        db.session.delete(participant)
        db.session.commit()
        return True

    @staticmethod
    def is_participant(conv_id: int, username: str) -> bool:
        """Checks if a human user is an active participant in a conversation."""
        user = UserService.get_by_username(username)
        if not user:
            return False
        return (
            Participant.query.filter_by(conversation_id=conv_id, user_id=user.id).first()
            is not None
        )

    @staticmethod
    def get_participants(conv_id: int) -> list[Participant]:
        """Returns all participants in a conversation."""
        return (
            Participant.query.filter_by(conversation_id=conv_id)
            .order_by(Participant.joined_at.asc())
            .all()
        )

    @staticmethod
    def list_user_participations(username: str) -> list[Participant]:
        """Lists all conversation participations for a human user, ordered by creation date."""
        user = UserService.get_by_username(username)
        if not user:
            return []
        return (
            Participant.query.filter_by(user_id=user.id)
            .join(Conversation)
            .order_by(Conversation.created_at.desc())
            .all()
        )


class MessageService:
    """Business service handling chat message storage and retrieval."""

    @staticmethod
    def create_message(
        conv_id: int,
        content: str,
        *,
        sender: str = "",
        user_id: int | None = None,
        sender_type: str = "user",
    ) -> Message:
        """Persists a user or non-human ('ai'/'system') message to a conversation."""
        clean_type = sender_type.strip().lower()
        if clean_type not in SENDER_TYPES:
            raise ValueError(f"Invalid sender_type '{sender_type}'.")

        resolved_user_id: int | None = None
        if clean_type == "user":
            user = (
                db.session.get(User, user_id)
                if user_id is not None
                else UserService.get_by_username(sender)
            )
            if user is None:
                raise ValueError(f"Unknown user '{sender}' for user message.")
            resolved_user_id = user.id

        message = Message(
            conversation_id=conv_id,
            content=content,
            user_id=resolved_user_id,
            sender_type=clean_type,
        )
        db.session.add(message)
        db.session.commit()
        return message

    @staticmethod
    def get_messages(conv_id: int, limit: int = 50) -> list[Message]:
        """Retrieves the latest messages for a conversation ordered chronologically."""
        messages = (
            Message.query.filter_by(conversation_id=conv_id)
            .order_by(Message.id.desc())
            .limit(limit)
            .all()
        )
        return list(reversed(messages))

    @staticmethod
    def get_last_messages(conv_id: int, limit: int = 3) -> list[Message]:
        """Retrieves the latest messages for a conversation in chronological order."""
        messages = (
            Message.query.filter_by(conversation_id=conv_id)
            .order_by(Message.id.desc())
            .limit(limit)
            .all()
        )
        return list(reversed(messages))


class ChatAIService:
    """Internal bridge connecting chat-service to ai-service over the Docker network."""

    @staticmethod
    def ask(prompt: str) -> str:
        """Queries the AI microservice and returns the reply text (with offline fallback)."""
        ai_url = os.getenv("AI_SERVICE_URL", "http://ai-service:8000/generate").strip()
        payload = json.dumps(
            {
                "prompt": prompt,
                "system_prompt": (
                    "You are an AI assistant participating in a multi-user chat room. "
                    "Provide a helpful, concise response."
                ),
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            ai_url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                reply = data.get("response", {}).get("reply", "").strip()
                if reply:
                    return reply
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            pass

        return f"[Simulated AI Assistant (Offline Mode)] Received question in chat: '{prompt}'."
