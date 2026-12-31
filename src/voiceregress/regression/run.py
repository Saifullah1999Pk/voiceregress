"""Running approved tests. A wrong answer is a failure; a run that could not happen is an error (ADR-05)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable

from voiceregress.evaluation.checks import judge
from voiceregress.regression.approval import is_approved
from voiceregress.regression.tool_checks import ToolCheckError, ToolChecks, check_tools, missing, still_refused
from voiceregress.schema.base import unknown_fields
from voiceregress.schema.cases import CLIP_MODES, TestCase, content_hash
from voiceregress.schema.contracts import CaseResult, Observation, ReplayDriver, Target

RETRY_WAIT_SECS = 5.0


async def run_case(
    case: TestCase,
    driver: ReplayDriver,
    target: Target,
    *,
    repeat: int = 1,
    interval: float = 0.0,
    retries: int = 2,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    tool_checks: ToolChecks | None = None,
) -> CaseResult:
    """``repeat`` replays, one started every ``interval`` seconds. Only errors are retried, never a wrong answer.

    Replays that play a clip run one at a time, ``interval`` seconds after the last one ended: each holds a recogniser
    connection while it runs, and providers limit how many are open (LiveKit's free plan: 5)."""
    result = CaseResult(case.test_id)
    if not is_approved(case):
        if case.approval is None:
            result.errors.append("not approved")
        elif case.approval.content_hash != content_hash(case):
            result.errors.append("not approved: it was edited after its approval")
        else:
            result.errors.append("not approved: the approval does not say the clip was listened to")
        return result
    if unknown := unknown_fields(case):  # a newer release wrote it; this one could replay or judge the wrong thing
        result.errors.append(f"it has fields this version does not know ({', '.join(unknown)}): upgrade voiceregress")
        return result
    try:
        problems = missing(case, tool_checks) or still_refused(case, tool_checks, case.agent_inputs)
    except ToolCheckError as exc:
        problems = [str(exc)]
    if problems:  # judged with a check that is not the agent's, the test could pass on the very call it caught
        result.errors += problems
        return result
    if blockers := driver.blockers(case, target):
        result.errors += blockers
        return result

    async def once(delay: float) -> Observation:
        await sleep(delay)
        seen = await driver.run(case, target)
        for attempt in range(1, retries + 1):
            if seen.error is None:
                break
            await sleep(RETRY_WAIT_SECS * attempt)
            seen = await driver.run(case, target)
        try:
            return check_tools(case, seen, tool_checks, case.agent_inputs)
        except ToolCheckError as exc:
            return Observation(error=str(exc), model=seen.model)

    if case.mode in CLIP_MODES:
        observations = [await once(interval if i else 0.0) for i in range(repeat)]
    else:
        observations = await asyncio.gather(*(once(i * interval) for i in range(repeat)))
    for seen in observations:
        if seen.model:
            result.models.add(seen.model)
        if seen.error is not None:
            result.errors.append(seen.error)
        elif reasons := judge(case, seen):
            result.failures.append("; ".join(reasons))
        else:
            result.passed += 1
    return result


def exit_code(results: Iterable[CaseResult]) -> int:
    """0: everything passed. 1: at least one failure. 2: no failure, but something (or everything) did not run."""
    results = list(results)
    if any(r.failures for r in results):
        return 1
    return 2 if not results or any(r.errors or not r.passed for r in results) else 0
