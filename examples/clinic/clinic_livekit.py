"""The clinic agent on LiveKit Agents: the same prompt, tools and model as ``clinic_agent`` (Pipecat), so one
recorded failure can be replayed on either framework. ``replay`` is what voiceregress calls
(``target: clinic_livekit:replay``, ``driver: livekit``). Needs ``livekit-agents`` and ``livekit-plugins-google``.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

import clinic_agent  # the prompt, the free times and the model name
from livekit.agents import Agent, function_tool
from livekit.plugins import google


@function_tool
async def check_availability(day: str) -> str:
    """The free appointment times on a day.

    Args:
        day: A weekday, for example Friday
    """
    day = day.strip().lower()
    return json.dumps({"day": day, "free": clinic_agent.FREE.get(day, [])})


@function_tool
async def book_appointment(day: str, time: str, name: str) -> str:
    """Book an appointment.

    Args:
        day: A weekday
        time: 24-hour time the caller said, for example 15:00; never one they did not say
        name: The caller's name
    """
    return json.dumps({"booked": True, "day": day, "time": time, "name": name})


def build_agent(today: datetime) -> Agent:
    instructions = f"{clinic_agent.PROMPT}\nToday is {today:%A %d %B %Y}."
    model = google.LLM(model=clinic_agent.MODEL, api_key=os.environ["GOOGLE_API_KEY"])
    return Agent(instructions=instructions, tools=[check_availability, book_appointment], llm=model)


def replay(agent_inputs: dict[str, Any], started_at: datetime) -> Agent:
    """For voiceregress: a new agent with its own model; the tools are never run in a replay."""
    return build_agent(started_at)
