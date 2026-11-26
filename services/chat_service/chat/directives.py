from enum import StrEnum
from typing import Any

from flask import Response, jsonify

from .services import (
    ChatAIService,
    ConversationService,
    MessageService,
    ParticipantService,
    UserService,
)
from .ws import room_broker


class DirectiveType(StrEnum):
    TITLE = "/title"
    MEMBERS = "/members"
    INVITE = "/invite"
    AI = "/ai"
    LEAVE = "/leave"
    CLEAR = "/clear"
    HELP = "/help"


def _directive_success(directive: DirectiveType, payload: dict[str, Any]) -> tuple[Response, int]:
    """Standardizes successful system directive responses."""
    return (
        jsonify(
            {
                "type": "system_directive",
                "directive": directive.value,
                "status": "success",
                **payload,
            }
        ),
        200,
    )


def _directive_error(message: str, status_code: int = 400) -> tuple[Response, int]:
    """Standardizes error responses for system directives."""
    return (
        jsonify(
            {
                "type": "system_directive",
                "error": message,
            }
        ),
        status_code,
    )


def execute_system_directive(conv_id: int, sender: str, raw_command: str) -> tuple[Response, int]:
    """
    Executes a system directive instead of storing a message.
    Directives modify conversation state or return operational metadata.
    """
    parts = raw_command.strip().split(maxsplit=1)
    raw_cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    conversation = ConversationService.get_by_id(conv_id)
    if not conversation:
        return jsonify({"error": f"Conversation {conv_id} not found."}), 404

    try:
        directive = DirectiveType(raw_cmd)
    except ValueError:
        return _directive_error(
            f"Unknown directive '{raw_cmd}'. Type /help for available commands."
        )

    match directive:
        case DirectiveType.TITLE:
            if not arg:
                return _directive_error("Usage: /title <new title>")
            ConversationService.update_title(conv_id, arg)
            return _directive_success(
                directive, {"message": f"Conversation title updated to '{arg}'"}
            )

        case DirectiveType.MEMBERS:
            members = [p.to_dict() for p in ParticipantService.get_participants(conv_id)]
            return _directive_success(directive, {"total": len(members), "members": members})

        case DirectiveType.INVITE:
            target_user = arg.split()[0].strip().lower() if arg else ""
            if not target_user:
                return _directive_error("Usage: /invite <username>")
            if not UserService.get_by_username(target_user):
                return _directive_error(
                    f"User '{target_user}' is not registered. Register before inviting."
                )
            if ParticipantService.is_participant(conv_id, target_user):
                return _directive_success(
                    directive,
                    {
                        "added_username": target_user,
                        "message": f"User '{target_user}' is already in '{conversation.title}'.",
                    },
                )
            ParticipantService.add_participant(conv_id, target_user)
            return _directive_success(
                directive,
                {
                    "added_username": target_user,
                    "message": f"User '{target_user}' invited to '{conversation.title}'.",
                },
            )

        case DirectiveType.AI:
            if not arg:
                return _directive_error("Usage: /ai <question> (or @ai <question>)")

            user_msg = MessageService.create_message(
                conv_id=conv_id, sender=sender, content=f"@ai {arg}"
            )
            user_event = {
                "type": "chat_message",
                "id": user_msg.id,
                "conversation_id": conv_id,
                "sender": sender,
                "content": user_msg.content,
                "created_at": user_msg.created_at.isoformat(),
            }
            room_broker.broadcast(conv_id, user_event)

            UserService.register("ai", display_name="AI Assistant")
            ParticipantService.add_participant(conv_id, "ai")
            ai_reply = ChatAIService.ask(arg)
            ai_msg = MessageService.create_message(conv_id=conv_id, sender="ai", content=ai_reply)
            ai_event = {
                "type": "chat_message",
                "id": ai_msg.id,
                "conversation_id": conv_id,
                "sender": "ai",
                "content": ai_msg.content,
                "created_at": ai_msg.created_at.isoformat(),
            }
            room_broker.broadcast(conv_id, ai_event)

            return _directive_success(
                directive,
                {
                    "message": ai_reply,
                    "user_message": user_event,
                    "ai_message": ai_event,
                },
            )

        case DirectiveType.LEAVE:
            ParticipantService.remove_participant(conv_id, sender)
            return _directive_success(
                directive,
                {"message": f"User '{sender}' has left conversation {conv_id}."},
            )

        case DirectiveType.CLEAR:
            ConversationService.clear_messages(conv_id)
            return _directive_success(
                directive,
                {"message": f"Message history cleared for conversation {conv_id}."},
            )

        case DirectiveType.HELP:
            available = [
                {"command": "/title <name>", "description": "Rename the conversation"},
                {
                    "command": "/members",
                    "description": "List all current conversation participants",
                },
                {
                    "command": "/invite <user>",
                    "description": "Invite a registered user to this conversation",
                },
                {
                    "command": "/ai <prompt>",
                    "description": "Ask the AI assistant inside this conversation (or @ai <prompt>)",
                },
                {"command": "/leave", "description": "Leave this conversation"},
                {
                    "command": "/clear",
                    "description": "Wipe message history in this conversation",
                },
                {"command": "/help", "description": "List available directives"},
            ]
            return _directive_success(directive, {"available_directives": available})
