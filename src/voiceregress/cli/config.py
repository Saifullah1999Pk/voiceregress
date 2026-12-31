"""``voiceregress.yaml``: which agent, which rules, and where the files are. Paths are relative to that file."""

from __future__ import annotations

import importlib
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import ConfigDict, Field

from voiceregress.evaluation.rules import build_rule
from voiceregress.schema.base import Model, SchemaError, parse
from voiceregress.schema.contracts import Rule, Target
from voiceregress.store.redact import Redaction


class ConfigError(ValueError):
    """The configuration cannot be used; the message says why."""


class _File(Model):
    model_config = ConfigDict(extra="forbid")  # a misspelt setting must not be ignored

    version: Literal[1]
    target: str = Field(pattern=r"^[\w.]+:\w+$", description="package.module:function that builds the agent")
    recogniser: str | None = Field(
        default=None, pattern=r"^[\w.]+:\w+$", description="package.module:function that builds the recogniser"
    )
    session: str | None = Field(
        default=None,
        pattern=r"^[\w.]+:\w+$",
        description="package.module:function that builds the agent's session for barge-in tests: a LiveKit "
        "AgentSession, or on Pipecat the call's processors from the recogniser to the user aggregator",
    )
    driver: Literal["livekit", "pipecat"] = "livekit"
    tool_checks: dict[str, Annotated[str, Field(pattern=r"^[\w.]+:\w+$")]] = Field(
        default={},
        description="tool name -> package.module:function, the agent's own check of a call of it: (arguments, "
        "agent_inputs) -> None, or why the agent's code would refuse it (tool_accepted tests)",
    )
    store: str = ".voiceregress/calls"
    tests: str = "voice-tests"
    timeout: float = Field(default=45.0, gt=0)
    rules: list[Any] = []
    redact: Redaction = Redaction()


@dataclass(frozen=True)
class Config:
    folder: Path
    target: str
    recogniser: str | None
    driver: str
    store: Path
    tests: Path
    timeout: float
    rules: tuple[Rule, ...]
    redact: Redaction
    session: str | None = None
    tool_checks: tuple[tuple[str, str], ...] = ()


def load_config(path: Path) -> Config:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ConfigError(f"no {path.name} in {path.parent.resolve()}") from None
    except (yaml.YAMLError, ValueError) as exc:
        raise ConfigError(f"{path.name} is not a YAML file: {exc}") from exc
    try:
        file = parse(_File, data)
        rules = tuple(build_rule(r) for r in file.rules)
    except SchemaError as exc:
        raise ConfigError(f"{path.name}: {exc}") from exc
    if shared := sorted(rule_id for rule_id, n in Counter(r.id for r in rules).items() if n > 1):
        raise ConfigError(
            f"{path.name}: two rules are both called {', '.join(shared)}: give each a 'name', so that their findings "
            "and test files can be told apart"
        )
    folder = path.parent
    return Config(
        folder=folder,
        target=file.target,
        recogniser=file.recogniser,
        driver=file.driver,
        store=folder / file.store,
        tests=folder / file.tests,
        timeout=file.timeout,
        rules=rules,
        redact=file.redact,
        session=file.session,
        tool_checks=tuple(file.tool_checks.items()),
    )


def load_target(config: Config, what: str = "target") -> Target:
    """``what``: the setting naming the function: ``target`` (the agent), ``recogniser`` or ``session``."""
    spec = {"target": config.target, "recogniser": config.recogniser, "session": config.session}[what]
    if spec is None:
        raise ConfigError(f"voiceregress.yaml names no {what}: add {what}: package.module:function")
    return _function(config, what, spec)


def load_tool_checks(config: Config, tools: set[str] | None = None) -> dict[str, Callable[..., Any]]:
    """The project's check of each tool it names (Milestone 32), or only of these: a broken check of another tool must
    not stop a test that does not need it."""
    return {
        tool: _function(config, f"the check of {tool}", spec)
        for tool, spec in config.tool_checks
        if tools is None or tool in tools
    }


def _function(config: Config, what: str, spec: str) -> Callable[..., Any]:
    module, _, name = spec.partition(":")
    if (folder := str(config.folder.resolve())) not in sys.path:
        sys.path.insert(0, folder)  # an agent beside its configuration, as pytest does
    try:
        found = getattr(importlib.import_module(module), name)
    except (Exception, SystemExit) as exc:
        raise ConfigError(f"{what} {spec} could not be loaded: {type(exc).__name__}: {exc}") from exc
    if not callable(found):
        raise ConfigError(f"{what} {spec} is not a function")
    target: Target = found
    return target
