import json

import pytest

from voiceregress.evaluation.rules import ArgumentSaid
from voiceregress.regression.draft import draft
from voiceregress.schema.base import SchemaError, parse
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import content_hash
from voiceregress.store.files import FileCallStore, JsonCallSource, StoreError, load_case, save_case


def test_get_returns_exactly_what_was_put(tmp_path, call_data):
    store, call = FileCallStore(tmp_path / "calls"), parse(CallRecord, call_data)
    assert list(store.ids()) == []
    store.put(call)
    store.put(call)  # the same call again is fine
    assert store.get("call-1") == call
    assert list(store.ids()) == ["call-1"]


def test_a_stored_call_is_never_overwritten(tmp_path, call_data):
    store = FileCallStore(tmp_path)
    store.put(parse(CallRecord, call_data))
    call_data["gaps"] = []
    with pytest.raises(StoreError, match="call-1"):
        store.put(parse(CallRecord, call_data))
    assert store.get("call-1").gaps != []


def test_an_unknown_call_is_named(tmp_path):
    with pytest.raises(StoreError, match="nope"):
        FileCallStore(tmp_path).get("nope")
    with pytest.raises(StoreError):
        FileCallStore(tmp_path).get("../secret")


def test_the_source_refuses_what_is_not_a_call(tmp_path):
    file = tmp_path / "a.json"
    for text in ("not json", "[]", json.dumps({"schema_version": 1})):
        file.write_text(text, encoding="utf-8")
        with pytest.raises(SchemaError):
            JsonCallSource().load(file)


def test_a_case_file_keeps_its_text_and_hash(tmp_path, call_data):
    call = parse(CallRecord, call_data)
    case = draft(call, ArgumentSaid("confirm", "minutes").check(call)[0])
    file = tmp_path / "t.yaml"
    save_case(file, case)
    assert load_case(file) == case
    text = file.read_text(encoding="utf-8")
    assert "It’s 1,750 rupees." in text
    file.write_bytes(
        text.replace("'2026-12-18T15:44:24+05:00'", "2026-12-18T15:44:24+05:00").replace("\n", "\r\n").encode()
    )
    assert content_hash(load_case(file)) == content_hash(case)


def test_a_case_with_an_impossible_date_is_refused(tmp_path):
    file = tmp_path / "t.yaml"
    file.write_text("started_at: 2026-13-45T00:00:00Z", encoding="utf-8")
    with pytest.raises(SchemaError, match=r"t\.yaml"):
        load_case(file)
