"""The ``voiceregress`` command: it connects a store, a driver and the engines, and explains what happened."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import re
import sys
import traceback
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from voiceregress.adapters.folder import RecordingSource
from voiceregress.cli.config import Config, ConfigError, load_config, load_target, load_tool_checks
from voiceregress.evaluation.timing import cut_offs, replies
from voiceregress.regression.approval import ApprovalError, approve, verify
from voiceregress.regression.chain import ThenAgentDriver
from voiceregress.regression.draft import (
    DraftError,
    audio_test_id,
    barge_in_window,
    caller_audio,
    clip_bounds,
    draft,
    draft_audio,
    follow_findings,
)
from voiceregress.regression.modes import describe, replay_modes
from voiceregress.regression.run import exit_code, run_case
from voiceregress.regression.tool_checks import needed
from voiceregress.schema.base import SchemaError, unknown_fields
from voiceregress.schema.calls import CallRecord, Event, NoteEvent, ToolCallEvent, TurnEvent
from voiceregress.schema.cases import AudioClip, TestCase
from voiceregress.schema.contracts import CaseResult, Finding, ReplayDriver, Target
from voiceregress.store.audio import Audio, AudioError, cut, read_wav, wav_bytes
from voiceregress.store.files import FileCallStore, JsonCallSource, StoreError, load_case, save_case
from voiceregress.store.redact import has_phone, redact

_ID = re.compile(r"\b(request_id|id)=[^,\s]+")  # differs on every attempt, so it would split one error into many
PROBLEMS = (SchemaError, StoreError, DraftError, ApprovalError, ConfigError, AudioError, OSError)


MODES = ("transcript", "audio", "audio_then_agent", "barge_in")


def build_driver(config: Config, mode: str, folders: dict[str, Path]) -> ReplayDriver:
    """``folders``: where each test's file is, for the clips of audio tests."""
    if mode == "barge_in":  # the clip into the agent's own session (ADR-12)
        if config.driver == "pipecat":
            try:
                from voiceregress.adapters.pipecat.session import SessionDriver as PipecatSessionDriver
            except ImportError as exc:
                raise ConfigError(f"the pipecat driver needs: pip install 'voiceregress[pipecat]' ({exc})") from exc
            from loguru import logger

            logger.remove()
            logger.add(sys.stderr, level="WARNING")
            return PipecatSessionDriver(folders, timeout=config.timeout)
        try:
            from voiceregress.adapters.livekit.session import SessionDriver
        except ImportError as exc:
            raise ConfigError(f"the livekit driver needs: pip install 'voiceregress[livekit]' ({exc})") from exc
        return SessionDriver(folders, timeout=config.timeout)
    if config.driver == "pipecat":
        try:
            from voiceregress.adapters.pipecat.transcript import TranscriptDriver as PipecatDriver
        except ImportError as exc:
            raise ConfigError(f"the pipecat driver needs: pip install 'voiceregress[pipecat]' ({exc})") from exc
        from loguru import logger  # Pipecat logs every frame at DEBUG: a repeated run would drown in it

        logger.remove()
        logger.add(sys.stderr, level="WARNING")
        if mode == "audio":
            from voiceregress.adapters.pipecat.audio import AudioDriver as PipecatAudioDriver

            return PipecatAudioDriver(folders, timeout=config.timeout)
        return PipecatDriver(timeout=config.timeout)
    try:
        from voiceregress.adapters.livekit.audio import AudioDriver
        from voiceregress.adapters.livekit.transcript import TranscriptDriver
    except ImportError as exc:
        raise ConfigError(f"the livekit driver needs: pip install 'voiceregress[livekit]' ({exc})") from exc
    if mode == "audio":
        return AudioDriver(folders, timeout=config.timeout)
    return TranscriptDriver(timeout=config.timeout)


def _warn_unknown(name: str, document: CallRecord | TestCase) -> None:
    if unknown := unknown_fields(document):
        print(f"warning: {name}: kept, but not understood: {', '.join(unknown)}", file=sys.stderr)


def _load_test(path: Path) -> TestCase:
    case = load_case(path)
    _warn_unknown(path.name, case)
    return case


def _import(config: Config, args: argparse.Namespace) -> int:
    path = Path(args.file)
    call = (RecordingSource() if path.is_dir() else JsonCallSource()).load(path)
    _warn_unknown(args.file, call)
    call, replaced = redact(call, config.redact)
    if replaced and call.audio:
        print("warning: the audio was not changed and may still hold what was replaced in the text", file=sys.stderr)
    if config.redact.phones and has_phone(call.call_id, config.redact.region):
        print("warning: the call id looks like it holds a phone number; it was kept", file=sys.stderr)
    FileCallStore(config.store).put(call)
    print(f"Imported {call.call_id}: {len(call.events)} events")
    print(f"  replay: {describe(replay_modes(call))}")
    for gap in call.gaps:
        print(f"  known gap: {gap}")
    return 0


def _findings(config: Config, call: CallRecord) -> list[Finding]:
    if not config.rules:
        raise ConfigError("the configuration has no rules")
    return [finding for rule in config.rules for finding in rule.check(call)]


def _describe(event: Event) -> str:
    if isinstance(event, TurnEvent):
        return f"{event.speaker}: {event.text}"
    if isinstance(event, NoteEvent):
        return f"note ({event.role}): {event.text}"
    return f"tool call: {event.name}" if isinstance(event, ToolCallEvent) else f"tool result: {event.content}"


def _secs(ms: int) -> str:
    """Seconds, with a second decimal below a tenth so a short time does not read as none."""
    return f"{ms / 1000:.1f}" if abs(ms) >= 100 else f"{ms / 1000:.2f}"


def _when(event: Event) -> str:
    """When it was spoken, if the record says; otherwise when it was added."""
    if isinstance(event, TurnEvent) and event.spoke_from_ms is not None:
        if event.spoke_to_ms is not None:
            return f"{event.spoke_from_ms / 1000:.1f}-{event.spoke_to_ms / 1000:.1f} s"
        return f"from {event.spoke_from_ms / 1000:.1f} s"
    return f"{event.offset_ms / 1000:.1f} s"


def _timing_notes(call: CallRecord) -> dict[int, list[str]]:
    notes: dict[int, list[str]] = {}
    for reply in replies(call):
        seconds = _secs(abs(reply.after_ms))
        text = (
            f"replied {seconds} s after the caller stopped"
            if reply.after_ms >= 0
            else f"began {seconds} s before the caller stopped"
        )
        notes.setdefault(reply.event_seq, []).append(text)
    for cutoff in cut_offs(call):
        into = cutoff.into_ms
        text = "cut off" if into is None else f"cut off: the caller began {_secs(into)} s in"
        notes.setdefault(cutoff.event_seq, []).append(text)
    return notes


def _show(config: Config, args: argparse.Namespace) -> int:
    call = FileCallStore(config.store).get(args.call_id)
    notes = _timing_notes(call)
    print(f"{call.call_id}: {len(call.events)} event{'' if len(call.events) == 1 else 's'}")
    width = max((len(_when(e)) for e in call.events), default=0)
    for event in call.events:
        said = f"  [{'; '.join(notes[event.seq])}]" if event.seq in notes else ""
        text = " ".join(_describe(event).split())  # one line per event
        print(f"{event.seq:>4}  {_when(event):<{width}}  {text}{said}")
    return 0


def _timing_line(call: CallRecord) -> str | None:
    """One line on the call's timing, when its turns have times (Milestone 25)."""
    if not any(isinstance(e, TurnEvent) and e.spoke_from_ms is not None for e in call.events):
        return None
    parts = []
    if measured := replies(call):
        slowest = max(measured, key=lambda r: r.after_ms)
        many = "reply" if len(measured) == 1 else "replies"
        wait = (
            f"{_secs(slowest.after_ms)} s"
            if slowest.after_ms >= 0
            else f"began {_secs(-slowest.after_ms)} s before the caller stopped"
        )
        parts.append(f"{len(measured)} {many} measured, slowest {wait} (event {slowest.event_seq})")
    else:
        parts.append("no reply could be measured")
    if cuts := cut_offs(call):
        which = ", ".join(str(c.event_seq) for c in cuts)
        parts.append(f"the agent was cut off at event{'' if len(cuts) == 1 else 's'} {which}")
    return f"  timing: {'; '.join(parts)}" if parts else None


def _check(config: Config, args: argparse.Namespace) -> int:
    call = FileCallStore(config.store).get(args.call_id)
    findings = _findings(config, call)
    print(f"{call.call_id}: {len(findings)} finding{'' if len(findings) == 1 else 's'}")
    print(f"  replay: {describe(replay_modes(call))}")
    if timing := _timing_line(call):
        print(timing)
    lines = {e.seq: _describe(e) for e in call.events}
    if not any(isinstance(e, TurnEvent) and e.speaker == "caller" for e in call.events):
        print("  the record has no caller lines, so little can be checked")
    for number, finding in enumerate(findings, 1):
        print(f"{number}. [{finding.rule}] event {finding.event_seq}: {finding.message}")
        for seq in finding.evidence:
            print(f"     event {seq}  {lines[seq]}")
    return 0


def _draft(config: Config, args: argparse.Namespace) -> int:
    call = FileCallStore(config.store).get(args.call_id)
    findings = _findings(config, call)
    if not 1 <= args.finding <= len(findings):
        raise DraftError(f"{args.call_id} has {len(findings)} findings; there is no number {args.finding}")
    case = draft(call, findings[args.finding - 1])
    path = config.tests / f"{case.test_id}.yaml"
    if path.exists():
        raise DraftError(f"{path} already exists")
    save_case(path, case)
    print(f"Wrote {path}. Read it, correct it if needed, then verify and approve it.")
    return 0


def _read_audio(path: Path, track: int | None) -> Audio:
    if path.suffix.lower() == ".wav":
        return read_wav(path, track)
    try:
        from voiceregress.adapters.livekit.audio_file import read_audio

        return read_audio(path, track)
    except ImportError as exc:  # PyAV comes with LiveKit Agents
        raise ConfigError(f"reading {path.suffix} audio needs: pip install 'voiceregress[livekit]' ({exc})") from exc


def _draft_audio(config: Config, args: argparse.Namespace) -> int:
    call = FileCallStore(config.store).get(args.call_id)
    # the rules see the line as the caller said it: on the call, an agent that did what it misheard looks right
    if args.over_agent and (args.then or args.from_ms is not None or args.to_ms is not None):
        raise DraftError("--over-agent sets its own clip, and cannot go with --then, --from-ms or --to-ms")
    then = None
    if args.then:
        if not config.rules:
            raise ConfigError("the configuration has no rules")
        then = follow_findings(call, args.event, args.said, config.rules)
    if args.audio:
        source, at, track = Path(args.audio), args.audio_at_ms, None
    else:
        ref = caller_audio(call)
        source, at, track = Path(ref.file), ref.start_offset_ms, ref.track
        if hashlib.sha256(source.read_bytes()).hexdigest() != ref.sha256:
            raise DraftError(f"{source} has changed since the call was imported; it is not the call's audio")
    if args.over_agent:
        start, end, _, _ = barge_in_window(call, args.event)
    else:
        start, end = clip_bounds(call, args.event, from_ms=args.from_ms, to_ms=args.to_ms)
    audio = _read_audio(source, track)
    try:
        clip = cut(audio, start - at, end - at)
    except AudioError as exc:
        fix = (
            "a barge-in test needs the caller's audio for all of it"
            if args.over_agent
            else "give --from-ms and --to-ms"
        )
        raise DraftError(
            f"the clip ({start} to {end} ms of the call) is not inside the caller's audio, which covers "
            f"{at} to {at + audio.ms} ms; {fix} ({exc})"
        ) from exc
    data = wav_bytes(clip)
    test_id = audio_test_id(call, args.event, then=args.then, over_agent=args.over_agent)
    file = f"clips/{test_id}.wav"
    found = AudioClip(
        file=file, sha256=hashlib.sha256(data).hexdigest(), sample_rate=clip.rate, from_ms=start, to_ms=end
    )
    case = draft_audio(
        call,
        args.event,
        said=args.said,
        heard=args.heard,
        number=args.number,
        clip=found,
        then=then,
        over_agent=args.over_agent,
    )
    path, clip_path = config.tests / f"{case.test_id}.yaml", config.tests / file
    for existing in (path, clip_path):
        if existing.exists():
            raise DraftError(f"{existing} already exists")
    clip_path.parent.mkdir(parents=True, exist_ok=True)
    clip_path.write_bytes(data)
    save_case(path, case)
    print(f"Wrote {path} and {clip_path} ({start} to {end} ms of the call).")
    print("The clip is the caller's voice: keep it out of public repositories.")
    print("Listen to it, check that --said is what the caller said, then approve it with --listened.")
    others = [e for e in call.events if isinstance(e, TurnEvent) and e.speaker == "caller" and e.seq != args.event]
    if also := [e.text for e in others if start < e.offset_ms < end]:
        print(f"warning: the clip also holds other caller lines: {' / '.join(also)}", file=sys.stderr)
    reasons = verify(call, case, load_tool_checks(config, needed(case)))
    if reasons:
        print(f"Good: the test fails on the original call: {'; '.join(reasons)}")
    else:
        if args.then:
            print(
                "Not useful yet: the agent's step passes on the original call, so it does not detect a wrong decision."
            )
        else:
            print("Not useful yet: the test passes on what the call heard, so it does not detect the mishearing.")
    return 0


def _verify(config: Config, args: argparse.Namespace) -> int:
    case = _load_test(Path(args.test))
    call = FileCallStore(config.store).get(case.origin.call_id)
    reasons = verify(call, case, load_tool_checks(config, needed(case)))
    if not reasons:
        print("Not useful: the test passes on the original call, so it does not detect the problem.")
        return 1
    print(f"Good: the test fails on the original call: {'; '.join(reasons)}")
    return 0


def _approve(config: Config, args: argparse.Namespace) -> int:
    path = Path(args.test)
    case = _load_test(path)
    store = FileCallStore(config.store)
    checks = load_tool_checks(config, needed(case))
    approved = approve(
        store.get(case.origin.call_id), case, args.by, datetime.now(UTC), listened=args.listened, tool_checks=checks
    )
    save_case(path, approved)
    print(f"Approved by {args.by}: {case.test_id}")
    return 0


def _run(config: Config, args: argparse.Namespace) -> int:
    paths = [Path(p) for p in args.tests] or sorted(p for p in config.tests.glob("*") if p.suffix in (".yaml", ".yml"))
    if not paths:
        raise ConfigError(f"there are no tests in {config.tests}")
    cases: list[TestCase] = []
    folders: dict[str, Path] = {}
    unread: list[CaseResult] = []
    for path in paths:
        if args.tests and not path.exists():
            raise ConfigError(f"no test file {path}")
        try:
            case = _load_test(path)
        except SchemaError as exc:  # the other tests still run: one of them may have found a failure
            unread.append(CaseResult(path.name, errors=[str(exc)]))
            continue
        if case.test_id in folders:
            unread.append(CaseResult(path.name, errors=[f"the same test id as another file: {case.test_id}"]))
            continue
        cases.append(case)
        folders[case.test_id] = path.parent
    options = {"repeat": args.repeat, "interval": args.interval, "retries": args.retries}
    checks = load_tool_checks(config, {tool for case in cases for tool in needed(case)})

    async def replay(group: list[TestCase], driver: ReplayDriver, target: Target) -> list[CaseResult]:
        return [await run_case(case, driver, target, tool_checks=checks, **options) for case in group]

    for result in unread:
        _report(result)
    results = list(unread)
    for mode in MODES:  # each mode's results apart: one never stands in for the other (ADR-08)
        group = [case for case in cases if case.mode == mode]
        if not group:
            continue
        print(f"{mode} tests")
        try:
            if mode == "audio_then_agent":  # the recogniser's words go on to the agent (ADR-11)
                listen = build_driver(config, "audio", folders)
                driver: ReplayDriver = ThenAgentDriver(
                    listen, load_target(config, "recogniser"), build_driver(config, "transcript", folders)
                )
                target = load_target(config, "target")
            else:
                target = load_target(config, {"transcript": "target", "barge_in": "session"}.get(mode, "recogniser"))
                driver = build_driver(config, mode, folders)
            done = asyncio.run(replay(group, driver, target))
        except ConfigError as exc:  # one mode's agent or recogniser does not stop the other mode
            done = [CaseResult(case.test_id, errors=[str(exc)]) for case in group]
        for result in done:
            _report(result)
        passed = sum(1 for r in done if r.passed and not r.failures and not r.errors)
        print(f"  {passed} of {len(done)} passed")
        results += done
    return exit_code(results)


def _report(result: CaseResult) -> None:
    word = "FAIL " if result.failures else "ERROR" if result.errors else "PASS "
    total = result.passed + len(result.failures) + len(result.errors)
    models = f"  [{', '.join(sorted(result.models))}]" if result.models else ""
    print(f"{word} {result.test_id}  {result.passed}/{total} passed{models}")
    for label, reasons in (("failed", result.failures), ("could not run", result.errors)):
        for reason, count in Counter(_ID.sub(r"\1=...", r) for r in reasons).most_common():
            print(f"      {label} x{count}: {reason}")


def _positive(text: str) -> int:
    if (value := int(text)) < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="voiceregress", description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("voiceregress.yaml"))
    commands = parser.add_subparsers(required=True, metavar="command")

    def command(name: str, action: object, text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=text, description=text)
        sub.set_defaults(action=action)
        return sub

    command(
        "import", _import, "check a call record (a JSON file or a LiveKit recording folder) and store it"
    ).add_argument("file")
    command("check", _check, "find problems in a stored call").add_argument("call_id")
    command("show", _show, "list a stored call's events, with when they were spoken").add_argument("call_id")
    sub = command("draft", _draft, "write a draft test from a finding")
    sub.add_argument("call_id")
    sub.add_argument("finding", type=int, help="its number in the list 'check' prints")
    command("verify", _verify, "confirm that a test fails on its original call").add_argument("test")
    sub = command("approve", _approve, "record who approved a test, and exactly what they approved")
    sub.add_argument("test")
    sub.add_argument("--by", required=True, help="the approver's name")
    sub.add_argument("--listened", action="store_true", help="tests with a clip: you listened to it")
    sub = command(
        "draft-audio",
        _draft_audio,
        "write a draft audio test from a caller line the agent misheard (--then: and follow it into the agent's reply)",
    )
    sub.add_argument("call_id")
    sub.add_argument("event", type=int, help="the caller line's event number")
    sub.add_argument("--said", required=True, help="what the caller really said, as you hear it in the clip")
    sub.add_argument("--heard", help="a pattern the recogniser must hear")
    sub.add_argument("--number", type=int, help="a number the recogniser must hear")
    sub.add_argument("--from-ms", type=int, help="where the clip starts in the call (default: the event before)")
    sub.add_argument("--to-ms", type=int, help="where it ends (default: when the line was heard)")
    sub.add_argument("--audio", help="the caller's audio, for a call whose record has none")
    sub.add_argument("--audio-at-ms", type=int, default=0, help="where that audio starts in the call")
    sub.add_argument(
        "--then",
        action="store_true",
        help="go on to the agent: the problems the rules find in its first step after it (numbers against --said)",
    )
    sub.add_argument(
        "--over-agent",
        action="store_true",
        help="a barge-in test: the line was said while the agent spoke; replayed into the agent's session",
    )
    sub = command("run", _run, "replay approved tests; exits 0 passed, 1 failed, 2 could not run")
    sub.add_argument("tests", nargs="*", help="test files (default: every one in the tests folder)")
    sub.add_argument("--repeat", type=_positive, default=1, help="replays of each test")
    sub.add_argument(
        "--interval", type=float, default=0.0, help="seconds between two starts, for a provider's rate limit"
    )
    sub.add_argument("--retries", type=int, default=2, help="tries after a provider error (never after a wrong answer)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        code: int = args.action(load_config(args.config), args)
        return code
    except PROBLEMS as exc:
        print(f"error: {exc}", file=sys.stderr)
    except Exception as exc:  # Python's own exit code would be 1, which means "the agent failed"
        traceback.print_exc()
        print(f"unexpected error: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 2


def entry() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())


if __name__ == "__main__":
    entry()
