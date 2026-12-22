from voiceregress.regression.modes import replay_modes
from voiceregress.schema.base import parse
from voiceregress.schema.calls import CallRecord
from voiceregress.schema.cases import content_hash


def test_a_call_without_audio_is_transcript_only(call_data):
    assert replay_modes(parse(CallRecord, call_data)) == {"transcript": None, "audio": "no caller audio"}


def test_a_call_with_the_callers_audio_allows_both(call_data):
    call_data["audio"] = [
        {"channel": "caller", "file": "a.ogg", "sha256": "0", "sample_rate": 48000, "start_offset_ms": 0, "track": 0}
    ]
    assert replay_modes(parse(CallRecord, call_data)) == {"transcript": None, "audio": None}


def test_a_call_without_caller_lines_cannot_be_replayed(call_data):
    call_data["events"] = [e for e in call_data["events"] if e.get("speaker") != "caller"]
    call_data["audio"] = [
        {"channel": "agent", "file": "a.ogg", "sha256": "0", "sample_rate": 48000, "start_offset_ms": 0}
    ]
    assert replay_modes(parse(CallRecord, call_data)) == {
        "transcript": "no caller lines",
        "audio": "no caller lines; no caller audio",
    }


def test_new_optional_fields_change_no_existing_hash(call_data, tmp_path):
    from voiceregress.evaluation.rules import ArgumentSaid
    from voiceregress.regression.draft import draft

    call = parse(CallRecord, call_data)
    before = content_hash(draft(call, ArgumentSaid("confirm", "minutes").check(call)[0]))
    assert (
        before == "423aa9bf76f5ff2b538345ae9d6307ba8db781d3036aec3241434459a1ee423a"
    )  # from the code before these fields existed
    call_data["events"][0]["interrupted"] = True
    assert parse(CallRecord, call_data).events[0].interrupted is True
