from datetime import datetime
from typing import Literal, TypedDict
from uuid import UUID

from odin.config import settings
from odin.db import connection


class ConversationMessage(TypedDict):
    role: Literal["user", "assistant"]
    content: str


class StoredConversationMessage(ConversationMessage):
    created_at: datetime


def _validate_tenant(tenant: str) -> None:
    if not tenant or not tenant.strip():
        raise ValueError("tenant must be a non-empty string")


def history(
    tenant: str,
    conversation_id: UUID,
) -> list[ConversationMessage]:
    _validate_tenant(tenant)
    memory_turns = settings().MEMORY_TURNS
    if memory_turns < 0:
        raise ValueError("MEMORY_TURNS must not be negative")

    with connection() as conn:
        rows = conn.execute(
            """
            SELECT role, content FROM (
                SELECT id, role, content
                FROM chat_messages
                WHERE tenant_id=%s AND conversation_id=%s
                ORDER BY id DESC
                LIMIT %s
            ) recent
            ORDER BY id ASC
            """,
            (tenant, conversation_id, memory_turns * 2),
        ).fetchall()
    return rows


def save_turn(
    tenant: str,
    conversation_id: UUID,
    question: str,
    response: str,
) -> None:
    _validate_tenant(tenant)
    with connection() as conn:
        conn.execute(
            """
            INSERT INTO chat_messages (tenant_id, conversation_id, role, content)
            VALUES (%s, %s, 'user', %s), (%s, %s, 'assistant', %s)
            """,
            (tenant, conversation_id, question, tenant, conversation_id, response),
        )


def list_messages(
    tenant: str,
    conversation_id: UUID,
) -> list[StoredConversationMessage]:
    _validate_tenant(tenant)
    with connection() as conn:
        rows = conn.execute(
            """
            SELECT role, content, created_at
            FROM chat_messages
            WHERE tenant_id=%s AND conversation_id=%s
            ORDER BY id ASC
            LIMIT 100
            """,
            (tenant, conversation_id),
        ).fetchall()
    return rows