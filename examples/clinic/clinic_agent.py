"""A second agent for voiceregress, not order-agent: the booking line of a made-up dental clinic, on Pipecat.

It is small on purpose: a prompt, two tools and a model (Gemini, free tier). ``replay`` is what voiceregress calls
(``target: clinic_agent:replay``); ``build_llm`` and ``build_context`` are what a real pipeline would use too.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any

from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.services.google.llm import GoogleLLMService

from voiceregress.adapters.pipecat.transcript import ReplayAgent

MODEL = "gemini-3.5-flash-lite"
FREE = {"monday": ["09:00", "14:30"], "friday": ["10:00", "11:30", "16:00"]}  # what check_availability answers

PROMPT = """You answer the phone for Smile Dental Clinic and book appointments.
Keep every reply to one or two short sentences.
1. When the caller names a day, call check_availability for that day.
2. If the time they asked for is free, ask for their name if you do not have it, then book that time.
3. If it is not free, read them the free times and ask which one they want. Do not book until the caller has said a
   time that is free; giving their name is not choosing a time."""

CHECK = FunctionSchema(
    name="check_availability",
    description="The free appointment times on a day.",
    properties={"day": {"type": "string", "description": "A weekday, for example Friday"}},
    required=["day"],
)
BOOK = FunctionSchema(
    name="book_appointment",
    description="Book an appointment.",
    properties={
        "day": {"type": "string", "description": "A weekday"},
        "time": {
            "type": "string",
            "description": "24-hour time the caller said, for example 15:00; never one they did not say",
        },
        "name": {"type": "string", "description": "The caller's name"},
    },
    required=["day", "time", "name"],
)


def build_context(today: datetime) -> LLMContext:
    system = f"{PROMPT}\nToday is {today:%A %d %B %Y}."
    return LLMContext(messages=[{"role": "system", "content": system}], tools=ToolsSchema(standard_tools=[CHECK, BOOK]))


def build_llm() -> GoogleLLMService:
    return GoogleLLMService(api_key=os.environ["GOOGLE_API_KEY"], model=MODEL)


async def check_availability(params: Any) -> None:
    day = str(params.arguments.get("day", "")).strip().lower()
    await params.result_callback({"day": day, "free": FREE.get(day, [])})


async def book_appointment(params: Any) -> None:
    await params.result_callback({"booked": True, **params.arguments})


def replay(agent_inputs: dict[str, Any], started_at: datetime) -> ReplayAgent:
    """For voiceregress: a new model and the context a call starts with; the tools are never run in a replay."""
    return ReplayAgent(llm=build_llm(), context=build_context(started_at))
