"""Idempotent SQLite schema migration from username-based rows to user_id + sender_type."""

from datetime import UTC, datetime

from sqlalchemy import text

from .extensions import db
from .models import RESERVED_USERNAMES


def _table_columns(table_name: str) -> set[str]:
    rows = db.session.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
    return {str(row[1]) for row in rows}


def migrate_legacy_chat_schema() -> None:
    """Upgrade legacy conversation_participants/messages tables and purge reserved 'ai' user rows."""
    part_cols = _table_columns("conversation_participants")
    msg_cols = _table_columns("messages")
    needs_part_migration = bool(part_cols) and "user_id" not in part_cols
    needs_msg_migration = bool(msg_cols) and (
        "user_id" not in msg_cols or "sender_type" not in msg_cols
    )

    if not needs_part_migration and not needs_msg_migration:
        if _table_columns("users"):
            placeholders = ", ".join(f"'{name}'" for name in sorted(RESERVED_USERNAMES))
            db.session.execute(text(f"DELETE FROM users WHERE lower(username) IN ({placeholders})"))
            db.session.commit()
        return

    now_iso = datetime.now(UTC).isoformat()
    db.session.execute(text("PRAGMA foreign_keys=OFF"))

    try:
        # Ensure every human username referenced in legacy tables exists in users
        legacy_names: set[str] = set()
        if needs_part_migration and "username" in part_cols:
            for (uname,) in db.session.execute(
                text("SELECT DISTINCT lower(trim(username)) FROM conversation_participants")
            ):
                if uname and uname not in RESERVED_USERNAMES:
                    legacy_names.add(str(uname))

        if needs_msg_migration and "sender" in msg_cols:
            for (sender_name,) in db.session.execute(
                text("SELECT DISTINCT lower(trim(sender)) FROM messages")
            ):
                if sender_name and sender_name not in RESERVED_USERNAMES:
                    legacy_names.add(str(sender_name))

        for uname in sorted(legacy_names):
            existing = db.session.execute(
                text("SELECT id FROM users WHERE lower(username) = :u"),
                {"u": uname},
            ).fetchone()
            if existing is None:
                db.session.execute(
                    text(
                        "INSERT INTO users (username, display_name, created_at) VALUES (:u, :d, :c)"
                    ),
                    {"u": uname, "d": uname.capitalize(), "c": now_iso},
                )

        if needs_part_migration:
            db.session.execute(
                text(
                    """
                    CREATE TABLE conversation_participants_new (
                        conversation_id INTEGER NOT NULL,
                        user_id INTEGER NOT NULL,
                        joined_at DATETIME NOT NULL,
                        PRIMARY KEY (conversation_id, user_id),
                        FOREIGN KEY(conversation_id) REFERENCES conversations (id) ON DELETE CASCADE,
                        FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
                    )
                    """
                )
            )
            db.session.execute(
                text(
                    """
                    INSERT OR IGNORE INTO conversation_participants_new (conversation_id, user_id, joined_at)
                    SELECT cp.conversation_id, u.id, cp.joined_at
                    FROM conversation_participants AS cp
                    JOIN users AS u ON lower(u.username) = lower(trim(cp.username))
                    WHERE lower(trim(cp.username)) NOT IN ('ai', 'system')
                    """
                )
            )
            db.session.execute(text("DROP TABLE conversation_participants"))
            db.session.execute(
                text(
                    "ALTER TABLE conversation_participants_new RENAME TO conversation_participants"
                )
            )

        if needs_msg_migration:
            db.session.execute(
                text(
                    """
                    CREATE TABLE messages_new (
                        id INTEGER NOT NULL PRIMARY KEY,
                        conversation_id INTEGER NOT NULL,
                        user_id INTEGER,
                        sender_type VARCHAR(16) NOT NULL DEFAULT 'user',
                        content TEXT NOT NULL,
                        created_at DATETIME NOT NULL,
                        CONSTRAINT ck_messages_sender_type CHECK (sender_type IN ('user', 'ai', 'system')),
                        CONSTRAINT ck_messages_user_sender_consistency CHECK (
                            (sender_type = 'user' AND user_id IS NOT NULL)
                            OR (sender_type IN ('ai', 'system') AND user_id IS NULL)
                        ),
                        FOREIGN KEY(conversation_id) REFERENCES conversations (id) ON DELETE CASCADE,
                        FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
                    )
                    """
                )
            )
            db.session.execute(
                text(
                    """
                    INSERT INTO messages_new (id, conversation_id, user_id, sender_type, content, created_at)
                    SELECT
                        m.id,
                        m.conversation_id,
                        CASE
                            WHEN lower(trim(m.sender)) IN ('ai', 'system') THEN NULL
                            ELSE u.id
                        END,
                        CASE
                            WHEN lower(trim(m.sender)) IN ('ai', 'system') THEN lower(trim(m.sender))
                            ELSE 'user'
                        END,
                        m.content,
                        m.created_at
                    FROM messages AS m
                    LEFT JOIN users AS u ON lower(u.username) = lower(trim(m.sender))
                    WHERE lower(trim(m.sender)) IN ('ai', 'system') OR u.id IS NOT NULL
                    """
                )
            )
            db.session.execute(text("DROP TABLE messages"))
            db.session.execute(text("ALTER TABLE messages_new RENAME TO messages"))
            db.session.execute(text("CREATE INDEX ix_messages_user_id ON messages (user_id)"))

        placeholders = ", ".join(f"'{name}'" for name in sorted(RESERVED_USERNAMES))
        db.session.execute(text(f"DELETE FROM users WHERE lower(username) IN ({placeholders})"))
        db.session.commit()
    finally:
        db.session.execute(text("PRAGMA foreign_keys=ON"))
        db.session.commit()
