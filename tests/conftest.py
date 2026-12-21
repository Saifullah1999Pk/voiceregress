from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

CALL: dict[str, Any] = {
    "schema_version": 1,
    "call_id": "call-1",
    "source": {"framework": "livekit", "agent_name": "demo", "agent_version": "abc", "importer": "test"},
    "started_at": "2026-12-18T15:44:24+05:00",
    "ended_at": "2026-12-18T10:46:10Z",
    "events": [
        {
            "type": "turn",
            "seq": 1,
            "offset_ms": 0,
            "speaker": "agent",
            "text": "What is the total and the time?",
        },
        {
            "type": "tool_call",
            "seq": 2,
            "offset_ms": 10,
            "id": "t1",
            "name": "look_up",
            "arguments": {"q": "x"},
        },
        {"type": "tool_result", "seq": 3, "offset_ms": 20, "call_id": "t1", "ok": True, "content": "found"},
        {
            "type": "turn",
            "seq": 4,
            "offset_ms": 900,
            "speaker": "caller",
            "text": "Let me see.",
            "recogniser": "w",
        },
        {"type": "turn", "seq": 5, "offset_ms": 990, "speaker": "caller", "text": "It’s 1,750 rupees."},
        {
            "type": "tool_call",
            "seq": 6,
            "offset_ms": 1200,
            "id": "t2",
            "name": "confirm",
            "arguments": {"total": 1750, "minutes": 45},
        },
        {
            "type": "tool_result",
            "seq": 7,
            "offset_ms": 1210,
            "call_id": "t2",
            "ok": False,
            "content": "refused",
        },
        {"type": "turn", "seq": 8, "offset_ms": 2000, "speaker": "caller", "text": "40 minutes."},
        {
            "type": "tool_call",
            "seq": 9,
            "offset_ms": 2100,
            "id": "t3",
            "name": "confirm",
            "arguments": {"total": 1750, "minutes": 40},
        },
    ],
    "agent_inputs": {"goal": "dinner"},
    "outcome": {"label": "done", "reason": "ok"},
    "gaps": ["cut-off tool calls are not recorded"],
}


@pytest.fixture
def call_data() -> dict[str, Any]:
    return deepcopy(CALL)
