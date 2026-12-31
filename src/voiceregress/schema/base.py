"""Reading versioned documents: what is refused, and how it is explained."""

from __future__ import annotations

import base64
import re
from collections.abc import Iterator
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, ValidationError


class SchemaError(ValueError):
    """A document that cannot be used. The message names each field and what is wrong with it."""


class Model(BaseModel):
    """Unknown fields are kept, so a file from a newer version loses nothing (ADR-01).

    A field added later must default to None: the content hash leaves None out, so old approvals stay valid.
    """

    model_config = ConfigDict(extra="allow")


def _usable(pattern: str) -> str:
    try:
        compiled = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        raise ValueError(f"{pattern!r} is not a regular expression: {exc}") from exc
    if (common := next((text for text in ("", "x", "ok") if compiled.search(text)), None)) is not None:
        matched = "an empty line" if common == "" else repr(common)  # it would flag almost every line
        raise ValueError(f"{pattern!r} would match almost every line: it matches {matched}")
    return pattern


Pattern = Annotated[str, AfterValidator(_usable)]


def _base64(value: str) -> str:
    try:
        base64.b64decode(value, validate=True)
    except ValueError:
        raise ValueError("not base64: a signature is kept exactly as the model gave it") from None
    return value


Signature = Annotated[str, AfterValidator(_base64)]  # a model's opaque state for a step (ADR-10)


def parse[M: BaseModel](model: type[M], data: Any) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise SchemaError("; ".join(_explain(e["loc"], e["msg"]) for e in exc.errors())) from exc


def _explain(loc: tuple[int | str, ...], message: str) -> str:
    message = message.removeprefix("Value error, ")
    # A union adds the chosen kind to the path ("events", 3, "turn", "seq"); the reader's file has no such level.
    path = [
        str(p)
        for i, p in enumerate(loc)
        if not (isinstance(p, str) and i and isinstance(loc[i - 1], int) and i < len(loc) - 1)
    ]
    return f"{'.'.join(path)}: {message}" if path else message


def unknown_fields(model: BaseModel) -> list[str]:
    """The path of every field this version does not know."""
    return list(_unknown(model, ""))


def _unknown(value: Any, path: str) -> Iterator[str]:
    if isinstance(value, BaseModel):
        yield from (f"{path}{name}" for name in value.model_extra or {})
        for name in type(value).model_fields:
            yield from _unknown(getattr(value, name), f"{path}{name}.")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _unknown(item, f"{path}{i}.")
