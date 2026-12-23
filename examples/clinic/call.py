"""A scripted caller phones the clinic agent, in text, with the voiceregress recorder attached.

    uv run python examples/clinic/call.py [quiet]  (needs GOOGLE_API_KEY; writes examples/clinic/recordings/<call>/)

``quiet``: the caller goes quiet once, and the clinic's code adds a note for the model, as a pipeline does when a
caller says nothing (Milestone 7).

Each line is sent when the agent has finished its reply (no tool call left), as a person waits for an answer.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from pipecat.frames.frames import (
    EndFrame,
    FunctionCallsStartedFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMMessagesAppendFrame,
    LLMTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import clinic_agent  # noqa: E402

from voiceregress.adapters.pipecat.recorder import CallRecorder  # noqa: E402

SCRIPTS: dict[str, list[str | None]] = {
    "booking": [  # Milestone 5
        "Hi, I'd like to book a cleaning on Friday at 3 in the afternoon.",
        "My name is Sara Malik.",
        "Great, thank you. Bye.",
    ],
    "quiet": [  # Milestone 7: None is a silence, answered by the clinic's code
        "Hi, I'd like to book a cleaning on Friday. My name is Sara Malik.",
        None,
        "Sorry, I was away for a moment. Bye.",
    ],
}
QUIET_NOTE = "The caller has gone quiet. Move the booking along so the call can end."


class TurnWatcher(FrameProcessor):
    """Between the model and the assistant aggregator: a reply with no tool call ends the agent's turn."""

    def __init__(self) -> None:
        super().__init__()
        self.turn_over = asyncio.Event()
        self._tools = False
        self._words: list[str] = []

    async def process_frame(self, frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if direction == FrameDirection.DOWNSTREAM:
            if isinstance(frame, LLMFullResponseStartFrame):
                self._tools, self._words = False, []
            elif isinstance(frame, FunctionCallsStartedFrame):
                self._tools = True
            elif isinstance(frame, LLMTextFrame):
                self._words.append(frame.text)
            elif isinstance(frame, LLMFullResponseEndFrame) and not self._tools:
                print(f"  clinic: {''.join(self._words).strip()}")
                self.turn_over.set()
        await self.push_frame(frame, direction)


def version() -> str | None:
    try:
        git = ["git", "-C", str(HERE)]
        head = subprocess.run([*git, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True)
        changed = subprocess.run([*git, "status", "--porcelain", "."], capture_output=True, text=True, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return (head.stdout.strip() + ("+changes" if changed.stdout.strip() else "")) or None


async def main(script: str) -> None:
    now = datetime.now().astimezone()
    llm = clinic_agent.build_llm()
    llm.register_function("check_availability", clinic_agent.check_availability)
    llm.register_function("book_appointment", clinic_agent.book_appointment)
    context: LLMContext = clinic_agent.build_context(now)
    pair = LLMContextAggregatorPair(context)
    watcher = TurnWatcher()
    recorder = CallRecorder(HERE / "recordings", agent_name="clinic", agent_inputs={}, agent_version=version())
    task = PipelineTask(Pipeline([pair.user(), llm, watcher, pair.assistant()]), observers=[recorder])
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        for line in SCRIPTS[script]:
            print(f"caller: {line}" if line else f"(quiet; the clinic's code adds: {QUIET_NOTE})")
            message = {"role": "user", "content": line} if line else {"role": "system", "content": QUIET_NOTE}
            watcher.turn_over.clear()
            await task.queue_frame(LLMMessagesAppendFrame(messages=[message], run_llm=True))
            await asyncio.wait_for(watcher.turn_over.wait(), 60)
        await task.queue_frame(EndFrame())
        await asyncio.wait_for(runner, 30)
    finally:
        if not runner.done():
            await task.cancel()
    print(f"recorded: {recorder.folder}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "booking"))
