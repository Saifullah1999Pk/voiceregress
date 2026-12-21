"""The published JSON Schemas: ``python -m voiceregress.schema.export`` rewrites the files in ``schemas/``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import TestCase


def json_schemas() -> dict[str, dict[str, Any]]:
    return {
        "call-record-v1.json": CallRecord.model_json_schema(),
        "test-case-v1.json": TestCase.model_json_schema(),
    }


if __name__ == "__main__":
    for name, schema in json_schemas().items():
        Path("schemas", name).write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8", newline="\n")
