"""Calls as JSON files in a folder, test cases as YAML files. Always UTF-8, whatever the machine's own setting."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

import yaml

from voiceregress.schema.base import SchemaError, parse
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import TestCase


class StoreError(ValueError):
    """The store cannot do what was asked; the message says why."""


class JsonCallSource:
    """Reads a call that is already in this package's format, as an agent's own exporter writes it."""

    def load(self, path: Path) -> CallRecord:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise SchemaError(f"{path.name} is not a JSON file: {exc}") from exc
        return parse(CallRecord, data)


class FileCallStore:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def _path(self, call_id: str) -> Path:
        return self._folder / f"{call_id}.json"

    def put(self, call: CallRecord) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        text = call.model_dump_json(indent=2) + "\n"
        try:
            with self._path(call.call_id).open("x", encoding="utf-8", newline="\n") as file:
                file.write(text)
        except FileExistsError:
            path = self._path(call.call_id)
            stored = JsonCallSource().load(path)  # by content: a field an older release left out is not a change
            if stored.model_dump(mode="json", exclude_none=True) != call.model_dump(mode="json", exclude_none=True):
                raise StoreError(
                    f"call {call.call_id} is already stored with different content: a stored call is never "
                    f"overwritten; delete {path} to store this one instead"
                ) from None

    def get(self, call_id: str) -> CallRecord:
        if call_id not in self.ids():
            raise StoreError(f"no stored call {call_id!r}")
        return JsonCallSource().load(self._path(call_id))

    def ids(self) -> Iterable[str]:
        return sorted(p.stem for p in self._folder.glob("*.json"))


class _CaseDumper(yaml.SafeDumper):
    """Writes a text with U+0085 ("next line") double-quoted, as \\N: YAML reads it back as a space otherwise."""


def _text(dumper: yaml.SafeDumper, text: str) -> yaml.ScalarNode:
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style='"' if "\x85" in text else None)


_CaseDumper.add_representer(str, _text)


def save_case(path: Path, case: TestCase) -> None:
    data = case.model_dump(mode="json", exclude_none=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.dump(data, Dumper=_CaseDumper, sort_keys=False, allow_unicode=True, width=110),
        encoding="utf-8",
        newline="\n",
    )


def load_case(path: Path) -> TestCase:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (yaml.YAMLError, ValueError) as exc:
        raise SchemaError(f"{path.name} is not a YAML file: {exc}") from exc
    return parse(TestCase, data)
