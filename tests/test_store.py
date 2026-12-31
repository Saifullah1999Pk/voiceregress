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


# Found by the randomised check: YAML reads a quoted U+0085 ("next line") back as a space.
def test_a_line_with_a_next_line_character_is_kept(tmp_path, call_data):
    call = parse(CallRecord, call_data)
    case = draft(call, ArgumentSaid("confirm", "minutes").check(call)[0])
    case = case.model_copy(update={"caller_lines": ["one\x85two", *case.caller_lines]})
    file = tmp_path / "t.yaml"
    save_case(file, case)
    assert load_case(file).caller_lines[0] == "one\x85two"
    assert "It’s 1,750 rupees." in file.read_text(encoding="utf-8")


def test_a_case_with_an_impossible_date_is_refused(tmp_path):
    file = tmp_path / "t.yaml"
    file.write_text("started_at: 2026-13-45T00:00:00Z", encoding="utf-8")
    with pytest.raises(SchemaError, match=r"t\.yaml"):
        load_case(file)


def test_a_call_stored_by_an_older_release_is_the_same_call(tmp_path, call_data):
    """Milestone 25 review: a new optional field (null) made a re-import of the same folder 'different content'."""
    call = parse(CallRecord, call_data)
    store = FileCallStore(tmp_path)
    store.put(call)
    path = tmp_path / "call-1.json"
    older = json.loads(path.read_text(encoding="utf-8"))
    for event in older["events"]:
        event.pop("spoke_from_ms", None)
        event.pop("spoke_to_ms", None)
    path.write_text(json.dumps(older, indent=2) + "\n", encoding="utf-8")
    store.put(call)  # no error: only fields this release leaves empty differ


def test_a_different_call_with_the_same_id_says_how_to_replace_it(tmp_path, call_data):
    store = FileCallStore(tmp_path)
    store.put(parse(CallRecord, call_data))
    call_data["events"][0]["spoke_from_ms"] = 0
    with pytest.raises(StoreError, match=r"delete .*call-1\.json"):
        store.put(parse(CallRecord, call_data))
