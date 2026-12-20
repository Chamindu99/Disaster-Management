"""In-memory timestamped MessageBus for inter-agent communication and auditability."""

from __future__ import annotations

from typing import Any
from app.models import AgentMessage, EventType, utc_now_iso


class MessageBus:
    """Records structured, timestamped inter-agent events for UI inspection and viva logs."""

    def __init__(self) -> None:
        self._messages: list[AgentMessage] = []
        self._counter: int = 0

    def publish(
        self,
        event_type: EventType,
        sender: str,
        recipient: str,
        summary: str,
        *,
        incident_id: str | None = None,
        district: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> AgentMessage:
        self._counter += 1
        message = AgentMessage(
            id=self._counter,
            timestamp=utc_now_iso(),
            event_type=event_type,
            sender=sender,
            recipient=recipient,
            incident_id=incident_id,
            district=district,
            summary=summary,
            payload=payload or {},
        )
        self._messages.append(message)
        return message

    def get_messages(self) -> list[AgentMessage]:
        return list(self._messages)

    def clear(self) -> None:
        self._messages.clear()
        self._counter = 0
