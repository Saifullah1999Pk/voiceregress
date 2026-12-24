"""Writing a recording folder (format "voiceregress 1"): its folder, ``recording.json`` and ``events.jsonl``.

Plain Python, for the recorders of every framework. Writing is synchronous: a recorder calls it from its framework's
event loop, so lines never interleave.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from voiceregress.adapters.folder import RECORDER
from voiceregress.store.redact import has_phone

MAX_ERRORS = 20


def write_json(path: Path, value: Any) -> None:
    """Whole or not at all: a crash while writing leaves the previous file. What JSON has no form for (a time, a
    path) is written as its text, so that odd agent inputs never leave a call unrecorded."""
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(value, indent=2, default=str), encoding="utf-8")  # a time or a path as text
    os.replace(part, path)


def _plain(value: Any) -> bool:
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return False
    return True


def new_folder(root: Path, name: str) -> Path:
    """``<name>-<UTC time>`` inside ``root``, never one that exists. A name holding a phone number becomes "call"."""
    name = "call" if has_phone(name) else re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-._") or "call"
    stem = f"{name}-{datetime.now(UTC):%Y%m%d-%H%M%S}"
    for n in range(1, 1000):
        folder = Path(root) / (stem if n == 1 else f"{stem}-{n}")
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            continue
    raise FileExistsError(f"no free folder name for {stem} in {root}")


class FolderWriter:
    def __init__(
        self,
        folder: Path,
        *,
        framework: str,
        agent_name: str,
        agent_inputs: dict[str, Any] | None,
        agent_version: str | None,
    ) -> None:
        self.folder = folder
        self.meta: dict[str, Any] = {
            "recorder": RECORDER,
            "framework": framework,
            "call_id": folder.name,
            "agent_name": agent_name,
            "agent_version": agent_version,
            "agent_inputs": agent_inputs or {},
            "started_at": time.time(),
            "audio_started_at": None,
            "finished": False,
            "errors": [],
        }
        self.save()
        if as_text := [key for key, value in (agent_inputs or {}).items() if not _plain(value)]:
            self.note(f"agent inputs written as text: {', '.join(map(str, as_text))}")

    def save(self) -> None:
        write_json(self.folder / "recording.json", self.meta)

    def note(self, text: str) -> None:
        """Written down, no more than ``MAX_ERRORS`` in all."""
        errors: list[str] = self.meta["errors"]
        if len(errors) < MAX_ERRORS:
            errors.append(text[:300])
        elif len(errors) == MAX_ERRORS:
            errors.append("and more errors after these: see the agent's log")
        else:
            return
        with contextlib.suppress(Exception):
            self.save()

    def write(self, items: Iterable[dict[str, Any]]) -> None:
        with (self.folder / "events.jsonl").open("a", encoding="utf-8") as file:
            for item in items:
                file.write(json.dumps(item) + "\n")
            file.flush()
