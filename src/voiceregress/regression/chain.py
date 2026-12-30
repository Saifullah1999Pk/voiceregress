"""An audio_then_agent replay: the clip through the recogniser, then what it heard to the agent (ADR-11).

It composes the project's own audio and transcript drivers, so it runs on any framework that has both."""

from __future__ import annotations

from typing import Literal

from voiceregress.schema.cases import HEARING, TestCase
from voiceregress.schema.contracts import Observation, ReplayDriver, Target


class ThenAgentDriver:
    def __init__(self, listen: ReplayDriver, recogniser: Target, answer: ReplayDriver) -> None:
        self._listen, self._recogniser, self._answer = listen, recogniser, answer

    @property
    def mode(self) -> Literal["audio_then_agent"]:
        return "audio_then_agent"

    def blockers(self, case: TestCase, target: Target) -> list[str]:
        told = _told(case, case.caller_lines[0])
        return self._listen.blockers(_heard(case), self._recogniser) + self._answer.blockers(told, target)

    async def run(self, case: TestCase, target: Target) -> Observation:
        heard = await self._listen.run(_heard(case), self._recogniser)
        if heard.error is not None:
            return Observation(error=f"the recogniser: {heard.error}", model=heard.model)
        if not heard.heard.strip():  # a failure, judged as one: the agent has nothing to answer
            return Observation(heard=heard.heard, model=heard.model)
        seen = await self._answer.run(_told(case, heard.heard), target)
        return Observation(
            heard=heard.heard,
            said=seen.said,
            tool_calls=seen.tool_calls,
            model=" -> ".join(m for m in (heard.model, seen.model) if m) or None,  # the recogniser's, then the agent's
            error=None if seen.error is None else f"the agent: {seen.error} (after hearing {heard.heard!r})",
        )


def _heard(case: TestCase) -> TestCase:
    """The audio test inside: the clip, and the hearing checks. Copies are not validated, so either part may have
    no checks of its own."""
    expect = [check for check in case.expect if check.check in HEARING]
    return case.model_copy(update={"mode": "audio", "expect": expect})


def _told(case: TestCase, heard: str) -> TestCase:
    """The transcript test inside: the history, what was heard as the caller's line, and the agent's checks."""
    expect = [check for check in case.expect if check.check not in HEARING]
    return case.model_copy(update={"mode": "transcript", "clip": None, "caller_lines": [heard], "expect": expect})
