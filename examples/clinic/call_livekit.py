"""A scripted caller phones the clinic agent on LiveKit, in text (no room, no audio), with the voiceregress LiveKit
recorder attached: the same scripts as ``call.py``.

    python examples/clinic/call_livekit.py [quiet]   (needs GOOGLE_API_KEY, livekit-agents and livekit-plugins-google)

In a real call LiveKit gives the recorder its job; ``TextJob`` stands in for it here.
"""

from __future__ import annotations

import asyncio
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from livekit.agents import AgentSession

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import clinic_livekit  # noqa: E402
from call import QUIET_NOTE, SCRIPTS, version  # noqa: E402

from voiceregress.adapters.livekit.recorder import record  # noqa: E402


class TextJob:
    """What the recorder needs of LiveKit's job context: a room name, the end of the call, a session report."""

    def __init__(self) -> None:
        self.room = type("Room", (), {"name": "clinic-livekit"})()
        self._ends: list[Any] = []

    def add_shutdown_callback(self, callback: Any) -> None:
        self._ends.append(callback)

    def make_session_report(self, session: AgentSession) -> Any:
        history = session.history.to_dict(exclude_timestamp=False)
        return type("Report", (), {"to_dict": lambda _: {"timestamp": time.time(), "chat_history": history}})()

    async def end(self) -> None:
        for callback in self._ends:
            await callback()


async def main(script: str) -> None:
    agent = clinic_livekit.build_agent(datetime.now().astimezone())
    session: AgentSession = AgentSession()
    job = TextJob()
    await session.start(agent)
    folder = await record(
        job, session, HERE / "recordings", agent_name="clinic-livekit", agent_version=version(), audio=False
    )
    try:
        for line in SCRIPTS[script]:
            if line:
                print(f"caller: {line}")
                await session.run(user_input=line)
            else:  # the caller is quiet: the clinic's code adds a note, as order-agent's nudge does
                print(f"(quiet; the clinic's code adds: {QUIET_NOTE})")
                context = agent.chat_ctx.copy()
                context.add_message(role="system", content=QUIET_NOTE)
                await agent.update_chat_ctx(context)
                await session.generate_reply()
            print(f"  clinic: {_last_reply(session)}")
    finally:
        await job.end()
        await session.aclose()
    print(f"recorded: {folder}")


def _last_reply(session: AgentSession) -> str:
    said = [i for i in session.history.items if getattr(i, "role", None) == "assistant"]
    return (said[-1].text_content or "").strip() if said else ""


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "booking"))
