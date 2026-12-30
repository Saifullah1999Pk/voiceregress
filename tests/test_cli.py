import json
import sys

import pytest

from voiceregress.cli import main as cli
from voiceregress.schema.contracts import Observation

CONFIG = """
version: 1
target: {module}:build
rules:
  - {{rule: argument_said, tool: confirm, argument: minutes, unit: minutes}}
"""


class FakeDriver:
    mode = "transcript"
    said = Observation(said="How long?", model="fake-1")

    def blockers(self, case, target):
        return []

    async def run(self, case, target):
        return self.said


class FakeAudio:
    mode = "audio"
    heard = Observation(heard="It's 1,450 rupees.", model="fake-nova")

    def blockers(self, case, target):
        return []

    async def run(self, case, target):
        return self.heard


@pytest.fixture
def project(tmp_path, monkeypatch, call_data):
    module = f"agent_{tmp_path.name.replace('-', '_')}"
    (tmp_path / f"{module}.py").write_text("def build(inputs, started_at):\n    return None\n", encoding="utf-8")
    (tmp_path / "voiceregress.yaml").write_text(CONFIG.format(module=module), encoding="utf-8")
    (tmp_path / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", list(sys.path))
    drivers = {"transcript": FakeDriver, "audio": FakeAudio}
    monkeypatch.setattr(cli, "build_driver", lambda config, mode, folders: drivers[mode]())
    return tmp_path


def run(*argv):
    return cli.main(list(argv))


TEST = "voice-tests/call-1-6-argument-said-minutes.yaml"
REAL_DRIVER = cli.build_driver


def test_the_whole_path_from_a_call_to_a_passing_test(project, capsys):
    assert run("import", "call.json") == 0
    assert "cut-off tool calls are not recorded" in capsys.readouterr().out
    assert run("check", "call-1") == 0
    out = capsys.readouterr().out
    assert "1 finding" in out
    assert "replay: transcript yes; audio no (no caller audio)" in out
    assert "It’s 1,750 rupees." in out
    assert run("draft", "call-1", "1") == 0
    assert (project / TEST).exists()
    assert run("verify", TEST) == 0
    assert run("run") == 2  # not approved yet
    assert run("approve", TEST, "--by", "Saif") == 0
    capsys.readouterr()
    assert run("run", "--repeat", "3") == 0
    out = capsys.readouterr().out
    assert "3/3" in out
    assert "fake-1" in out


def test_a_failing_agent_gives_exit_code_1(project, monkeypatch, capsys):
    for step in (["import", "call.json"], ["draft", "call-1", "1"], ["approve", TEST, "--by", "S"]):
        assert run(*step) == 0
    monkeypatch.setattr(FakeDriver, "said", Observation())
    assert run("run", TEST) == 1
    assert "said nothing" in capsys.readouterr().out


def test_problems_are_explained_with_exit_code_2(project, capsys):
    for argv, words in [
        (["import", "gone.json"], "gone.json"),
        (["check", "nope"], "nope"),
        (["run", "nope.yaml"], "nope.yaml"),
        (["run"], "no tests"),
    ]:
        assert run(*argv) == 2
        assert words in capsys.readouterr().err
    assert run("import", "call.json") == 0
    assert run("draft", "call-1", "7") == 2
    assert run("draft", "call-1", "1") == 0
    assert run("draft", "call-1", "1") == 2  # never writes over a test
    assert "already" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("version: 2", "version"),
        ("version: 1\ntarget: nocolon", "target"),
        ("version: 1\ntarget: a:b\nrule: x", "rule"),
        ("- x", ""),
    ],
)
def test_a_bad_configuration_is_explained(project, capsys, text, words):
    (project / "voiceregress.yaml").write_text(text, encoding="utf-8")
    assert run("check", "call-1") == 2
    assert words in capsys.readouterr().err


def test_a_target_that_cannot_be_loaded_is_not_a_failure(project, capsys):
    for step in (["import", "call.json"], ["draft", "call-1", "1"], ["approve", TEST, "--by", "S"]):
        run(*step)
    text = (project / "voiceregress.yaml").read_text(encoding="utf-8")
    (project / "voiceregress.yaml").write_text(text.replace(":build", ":gone"), encoding="utf-8")
    assert run("run") == 2
    captured = capsys.readouterr()
    assert "gone" in captured.out + captured.err


def approved(project):
    for step in (["import", "call.json"], ["draft", "call-1", "1"], ["approve", TEST, "--by", "S"]):
        assert run(*step) == 0


def test_anything_unexpected_is_an_error_not_a_failure(project, monkeypatch, capsys):
    approved(project)

    async def explode(self, case, target):
        raise ZeroDivisionError("odd")

    monkeypatch.setattr(FakeDriver, "run", explode)
    assert run("run") == 2
    assert "ZeroDivisionError" in capsys.readouterr().err
    (project / "voiceregress.yaml").write_bytes(b"version: 1\ntarget: \xff\xfe:x\n")
    assert run("run") == 2


def test_a_target_that_exits_on_import_is_an_error(project, capsys):
    approved(project)
    (project / "exits_on_import.py").write_text("raise SystemExit('no key')", encoding="utf-8")
    (project / "voiceregress.yaml").write_text("version: 1\ntarget: exits_on_import:build\n", encoding="utf-8")
    assert run("run") == 2
    captured = capsys.readouterr()
    assert "no key" in captured.out + captured.err


def test_one_unreadable_test_does_not_hide_a_failure(project, monkeypatch, capsys):
    approved(project)
    (project / "voice-tests" / "a-broken.yml").write_text("version: [", encoding="utf-8")
    assert run("run") == 2
    out = capsys.readouterr().out
    assert "a-broken.yml" in out
    assert "1/1" in out
    monkeypatch.setattr(FakeDriver, "said", Observation())
    assert run("run") == 1


def test_unknown_fields_are_named(project, call_data, capsys):
    call_data["mood"] = "good"
    (project / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    assert run("import", "call.json") == 0
    assert "mood" in capsys.readouterr().err
    assert run("draft", "call-1", "1") == 0
    text = (project / TEST).read_text(encoding="utf-8")
    (project / TEST).write_text(text + "colour: red\n", encoding="utf-8")
    assert run("verify", TEST) == 0
    assert "colour" in capsys.readouterr().err
    # A newer release may have written it, and the field may change what is replayed (ADR-09): not approved, not run.
    assert run("approve", TEST, "--by", "S") == 2
    assert "this version does not know: colour" in capsys.readouterr().err


def test_two_rules_of_one_kind_need_names_to_tell_their_tests_apart(project, call_data, capsys):
    last = call_data["events"][-1]
    call_data["events"].append(
        {
            "type": "turn",
            "seq": last["seq"] + 1,
            "offset_ms": last["offset_ms"] + 10,
            "speaker": "agent",
            "text": "So what is the total and the time?",
        }
    )
    (project / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    configure(project, "  - {rule: never_say, pattern: 'total'}\n  - {rule: never_say, pattern: 'time'}\n")
    assert run("import", "call.json") == 2
    err = capsys.readouterr().err
    assert "never_say" in err and "name" in err
    assert not (project / ".voiceregress").exists()
    path = project / "voiceregress.yaml"
    text = path.read_text(encoding="utf-8")
    text = text.replace("{rule: never_say, pattern: 'total'}", "{rule: never_say, name: no-total, pattern: 'total'}")
    path.write_text(
        text.replace("{rule: never_say, pattern: 'time'}", "{rule: never_say, name: no-time, pattern: 'time'}")
    )
    assert run("import", "call.json") == 0
    assert run("check", "call-1") == 0
    out = capsys.readouterr().out
    assert "[no-total]" in out and "[no-time]" in out  # a finding names its rule (FR-002)
    assert run("draft", "call-1", "3") == 0  # both fired on event 10
    assert run("draft", "call-1", "5") == 0
    assert sorted(p.name for p in (project / "voice-tests").glob("*.yaml")) == [
        "call-1-10-no-time.yaml",
        "call-1-10-no-total.yaml",
    ]


def test_the_configured_timeout_reaches_the_driver(project):
    pytest.importorskip("livekit.agents")
    from voiceregress.cli.config import load_config

    text = (project / "voiceregress.yaml").read_text(encoding="utf-8")
    (project / "voiceregress.yaml").write_text(text + "timeout: 7\n", encoding="utf-8")
    assert REAL_DRIVER(load_config(project / "voiceregress.yaml"), "transcript", {})._timeout == 7


def configure(project, extra):
    path = project / "voiceregress.yaml"
    path.write_text(path.read_text(encoding="utf-8") + extra, encoding="utf-8")


def test_import_keeps_phone_numbers_out_of_the_store(project, call_data, capsys):
    call_data["events"][7]["text"] = "40 minutes. Call 0300-1234567, House 12, Lahore."
    call_data["audio"] = [
        {"channel": "caller", "file": "a.wav", "sha256": "0", "sample_rate": 16000, "start_offset_ms": 0}
    ]
    (project / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    configure(project, "redact:\n  patterns:\n    address: ['House [^.]*Lahore']\n")
    assert run("import", "call.json") == 0
    out = capsys.readouterr()
    assert "phone x1" in out.out
    assert "address x1" in out.out
    assert "audio" in out.err
    stored = (project / ".voiceregress/calls/call-1.json").read_text(encoding="utf-8")
    assert "Call [phone-A], [address-A]." in stored
    assert "1234567" not in stored


def test_redaction_can_be_turned_off(project, call_data):
    call_data["events"][7]["text"] = "Call 0300-1234567."
    (project / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    configure(project, "redact: {phones: false}\n")
    assert run("import", "call.json") == 0
    assert "0300-1234567" in (project / ".voiceregress/calls/call-1.json").read_text(encoding="utf-8")


def test_a_phone_number_in_the_call_id_is_pointed_out(project, call_data, capsys):
    call_data["call_id"] = "call-_923001234567_ab"
    (project / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    assert run("import", "call.json") == 0
    assert "call id" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["redact: {phone: true}\n", "redact: {patterns: {address: ['(']}}\n"])
def test_a_bad_redact_section_is_refused_before_anything_is_stored(project, capsys, bad):
    configure(project, bad)
    assert run("import", "call.json") == 2
    assert "redact" in capsys.readouterr().err
    assert not (project / ".voiceregress").exists()


def test_the_same_error_is_reported_once_with_its_count(capsys):
    errors = [f"APIStatusError: quota, request_id={i:04x}, body=You exceeded your quota" for i in range(15)]
    cli._report(cli.CaseResult("t", errors=errors))
    out = capsys.readouterr().out
    assert "could not run x15" in out
    assert len(out.splitlines()) == 2


def test_import_takes_a_livekit_recording_folder(project, capsys):
    from voiceregress.adapters.livekit.recording import RECORDER

    folder = project / "rec"
    folder.mkdir()
    meta = {"recorder": RECORDER, "call_id": "room-1", "agent_name": "a", "started_at": 1797933500.0, "finished": True}
    (folder / "recording.json").write_text(json.dumps(meta), encoding="utf-8")
    lines = [
        {"id": "1", "type": "message", "role": "user", "content": ["Call 0300-1234567."], "created_at": 1797933501.0},
        {"id": "2", "type": "message", "role": "assistant", "content": ["Okay."], "created_at": 1797933502.0},
    ]
    (folder / "events.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    assert run("import", "rec") == 0
    out = capsys.readouterr().out
    assert "Imported room-1: 2 events" in out
    assert "no session report" in out
    assert "audio no (no caller audio)" in out
    assert "[phone-A]" in (project / ".voiceregress/calls/room-1.json").read_text(encoding="utf-8")


def test_a_mishearing_becomes_an_approved_audio_test(project, capsys):
    import wave
    from array import array

    with wave.open(str(project / "call.wav"), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(16000)
        out.writeframes(array("h", [7] * 32000).tobytes())
    assert run("import", "call.json") == 0
    capsys.readouterr()
    argv = ["draft-audio", "call-1", "5", "--said", "It's 1,450 rupees.", "--number", "1450", "--audio", "call.wav"]
    assert run(*argv) == 0
    out = capsys.readouterr().out
    test = "voice-tests/call-1-5-heard.yaml"
    assert (project / test).exists() and (project / "voice-tests/clips/call-1-5-heard.wav").exists()
    assert "listen" in out.lower() and "public" in out
    assert "fails on the original call" in out  # the call heard 1,750
    assert run(*argv) == 2  # never overwritten
    assert run("approve", test, "--by", "Saif") == 2
    assert "listen" in capsys.readouterr().err.lower()
    assert run("approve", test, "--by", "Saif", "--listened") == 0


def test_an_audio_draft_needs_the_callers_audio(project, capsys):
    assert run("import", "call.json") == 0
    capsys.readouterr()
    assert run("draft-audio", "call-1", "5", "--said", "x", "--heard", "x") == 2
    assert "--audio" in capsys.readouterr().err


def audio_project(project, capsys, recogniser=True):
    import wave
    from array import array

    with wave.open(str(project / "call.wav"), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(16000)
        out.writeframes(array("h", [7] * 32000).tobytes())
    if recogniser:
        config = project / "voiceregress.yaml"
        target = config.read_text(encoding="utf-8").split("target: ")[1].split()[0]
        config.write_text(config.read_text(encoding="utf-8") + f"recogniser: {target}\n", encoding="utf-8")
    audio = ["draft-audio", "call-1", "5", "--said", "It's 1,450 rupees.", "--number", "1450", "--audio", "call.wav"]
    for step in (["import", "call.json"], ["draft", "call-1", "1"], ["approve", TEST, "--by", "S"], audio):
        assert run(*step) == 0
    assert run("approve", "voice-tests/call-1-5-heard.yaml", "--by", "S", "--listened") == 0
    capsys.readouterr()


def test_transcript_and_audio_results_are_reported_apart(project, capsys):
    audio_project(project, capsys)
    assert run("run", "--repeat", "2") == 0
    out = capsys.readouterr().out
    transcript, audio = out.split("audio tests")
    assert "transcript tests" in transcript and "call-1-6-argument-said-minutes" in transcript
    assert "1 of 1 passed" in transcript
    assert "call-1-5-heard  2/2 passed  [fake-nova]" in audio and "1 of 1 passed" in audio


def test_an_audio_test_without_a_recogniser_cannot_run_and_the_others_still_do(project, capsys):
    audio_project(project, capsys, recogniser=False)
    assert run("run") == 2
    out = capsys.readouterr().out
    assert "PASS  call-1-6-argument-said-minutes" in out
    assert "recogniser:" in out


def test_a_misheard_clip_fails(project, monkeypatch, capsys):
    audio_project(project, capsys)
    monkeypatch.setattr(FakeAudio, "heard", Observation(heard="Could I For 14, 15?"))
    assert run("run") == 1
    assert "does not hold the number 1450" in capsys.readouterr().out


def ramp_wav(path, seconds=2):
    import wave
    from array import array

    with wave.open(str(path), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(16000)
        out.writeframes(array("h", [i % 30000 for i in range(16000 * seconds)]).tobytes())
    return path


def first_sample(path):
    import wave
    from array import array

    with wave.open(str(path)) as clip:
        return array("h", clip.readframes(1))[0]


def test_a_broken_agent_target_does_not_stop_the_audio_tests(project, capsys):
    audio_project(project, capsys)
    config = project / "voiceregress.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace(":build\nrules", ":gone\nrules"), encoding="utf-8")
    assert run("run") == 2
    out = capsys.readouterr().out
    assert "gone" in out.split("audio tests")[0]
    assert "PASS  call-1-5-heard" in out


def test_a_bad_heard_pattern_is_explained(project, capsys):
    ramp_wav(project / "call.wav")
    assert run("import", "call.json") == 0
    assert run("draft-audio", "call-1", "5", "--said", "x", "--heard", "(", "--audio", "call.wav") == 2
    err = capsys.readouterr().err
    assert "pattern" in err and "Traceback" not in err


def test_the_clip_comes_from_where_the_audio_sits_in_the_call(project, capsys):
    ramp_wav(project / "call.wav")
    assert run("import", "call.json") == 0
    argv = ["draft-audio", "call-1", "5", "--said", "x", "--number", "1", "--audio", "call.wav", "--audio-at-ms", "500"]
    assert run(*argv) == 0
    assert first_sample(project / "voice-tests/clips/call-1-5-heard.wav") == 400 * 16  # call 900 ms = audio 400 ms


def test_the_calls_own_audio_is_used_only_if_unchanged(project, call_data, capsys):
    import hashlib
    import json

    wav = ramp_wav(project / "call.wav")
    call_data["audio"] = [
        {
            "channel": "caller",
            "file": wav.resolve().as_posix(),
            "sha256": hashlib.sha256(wav.read_bytes()).hexdigest(),
            "sample_rate": 16000,
            "start_offset_ms": 0,
            "track": 0,
        }
    ]
    (project / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    assert run("import", "call.json") == 0
    ramp_wav(wav, seconds=3)  # replaced after the import
    assert run("draft-audio", "call-1", "5", "--said", "x", "--number", "1") == 2
    assert "changed" in capsys.readouterr().err


def test_a_clip_that_holds_another_caller_line_is_pointed_out(project, capsys):
    ramp_wav(project / "call.wav")
    assert run("import", "call.json") == 0
    capsys.readouterr()
    argv = ["draft-audio", "call-1", "5", "--said", "x", "--number", "1", "--audio", "call.wav", "--from-ms", "800"]
    assert run(*argv) == 0
    captured = capsys.readouterr()
    assert "Let me see." in captured.out + captured.err


def test_two_tests_with_one_id_are_refused(project, capsys):
    import shutil

    audio_project(project, capsys)
    shutil.copy(project / "voice-tests/call-1-5-heard.yaml", project / "voice-tests/copy.yaml")
    assert run("run") == 2
    assert "same test id" in capsys.readouterr().out


def test_an_approved_test_runs_from_a_folder_with_only_the_test_and_the_configuration(
    project, tmp_path_factory, monkeypatch
):
    for step in (["import", "call.json"], ["draft", "call-1", "1"], ["approve", TEST, "--by", "Saif"]):
        assert run(*step) == 0
    clean = tmp_path_factory.mktemp("clean")
    (clean / "voice-tests").mkdir()
    agent = next(project.glob("agent_*.py"))
    for name in (TEST, "voiceregress.yaml", agent.name):
        (clean / name).write_bytes((project / name).read_bytes())
    monkeypatch.chdir(clean)
    assert sorted(p.name for p in clean.iterdir()) == sorted([agent.name, "voice-tests", "voiceregress.yaml"])
    assert run("run") == 0
    assert not (clean / ".voiceregress").exists()  # the call store was neither needed nor made


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (lambda d: d.update(started_at="2026-12-18T15:44:24"), "started_at"),
        (lambda d: d["events"][3].update(seq=3), "events.3.seq"),  # the same seq twice
        (lambda d: d.update(schema_version=2), "schema_version"),
    ],
)
def test_import_refuses_a_bad_record_naming_the_field_and_stores_nothing(project, call_data, capsys, change, field):
    change(call_data)
    (project / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    assert run("import", "call.json") == 2
    assert field in capsys.readouterr().err
    assert not (project / ".voiceregress").exists()


def test_the_command_exits_with_the_code_of_the_run(project, monkeypatch, capsys):
    for step in (["import", "call.json"], ["draft", "call-1", "1"], ["approve", TEST, "--by", "Saif"]):
        assert run(*step) == 0
    monkeypatch.setattr(FakeDriver, "said", Observation())  # the agent says nothing: a failure
    for argv, code in ((["run"], 1), (["check", "nope"], 2)):
        monkeypatch.setattr(sys, "argv", ["voiceregress", *argv])
        with pytest.raises(SystemExit) as stopped:
            cli.entry()
        assert stopped.value.code == code
    capsys.readouterr()


def test_verify_refuses_a_draft_that_passes_on_its_own_call(project, capsys):
    assert run("import", "call.json") == 0
    assert run("draft", "call-1", "1") == 0
    text = (project / TEST).read_text(encoding="utf-8")
    assert "unit: minutes" in text
    (project / TEST).write_text(text.replace("argument: minutes", "argument: total"), encoding="utf-8")  # 1750 was said
    assert run("verify", TEST) == 1
    assert "Not useful" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["", "   "])
def test_an_approval_needs_a_persons_name(project, capsys, name):
    assert run("import", "call.json") == 0
    assert run("draft", "call-1", "1") == 0
    assert run("approve", TEST, "--by", name) == 2
    assert "name" in capsys.readouterr().err
    assert "approval:" not in (project / TEST).read_text(encoding="utf-8")


def test_the_calls_own_audio_is_cut_from_its_track_where_it_sits_in_the_call(project, call_data):
    import hashlib
    import json
    import wave
    from array import array

    wav = project / "call.wav"
    with wave.open(str(wav), "wb") as out:  # the agent on the left, the caller on the right
        out.setnchannels(2), out.setsampwidth(2), out.setframerate(16000)
        out.writeframes(array("h", [v for i in range(32000) for v in (-1, i % 30000)]).tobytes())
    call_data["audio"] = [
        {
            "channel": "caller",
            "file": wav.resolve().as_posix(),
            "sha256": hashlib.sha256(wav.read_bytes()).hexdigest(),
            "sample_rate": 16000,
            "start_offset_ms": 500,
            "track": 1,
        }
    ]
    (project / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    assert run("import", "call.json") == 0
    assert run("draft-audio", "call-1", "5", "--said", "x", "--number", "1") == 0
    assert first_sample(project / "voice-tests/clips/call-1-5-heard.wav") == 400 * 16  # call 900 ms = audio 400 ms


def test_the_audio_driver_is_told_where_each_test_is(project, monkeypatch, capsys):
    audio_project(project, capsys)
    given = {}

    def build(config, mode, folders):
        given[mode] = folders
        return FakeAudio() if mode == "audio" else FakeDriver()

    monkeypatch.setattr(cli, "build_driver", build)
    run("run")
    assert given["audio"]["call-1-5-heard"].resolve() == (project / "voice-tests").resolve()
    capsys.readouterr()


def test_a_clip_ends_where_the_command_says(project):
    import wave

    ramp_wav(project / "call.wav")
    assert run("import", "call.json") == 0
    argv = ["draft-audio", "call-1", "5", "--said", "x", "--number", "1", "--audio", "call.wav", "--to-ms", "1400"]
    assert run(*argv) == 0
    with wave.open(str(project / "voice-tests/clips/call-1-5-heard.wav"), "rb") as clip:
        assert clip.getnframes() == (1400 - 900) * 16


def test_a_phone_number_only_the_projects_country_finds_in_the_call_id_is_pointed_out(project, call_data, capsys):
    call_data["call_id"] = "call-415_555_0132"
    (project / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    configure(project, "redact: {region: US}\n")
    assert run("import", "call.json") == 0
    assert "call id" in capsys.readouterr().err


def test_a_call_id_with_no_phone_number_is_not_pointed_out(project, call_data, capsys):
    call_data["call_id"] = "call-2026-12-28_7"
    (project / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    configure(project, "redact: {region: US}\n")
    assert run("import", "call.json") == 0
    assert "call id" not in capsys.readouterr().err


# Milestone 24: a mishearing followed into the agent's decision.
THEN = "voice-tests/call-1-5-then.yaml"


def then_project(project, capsys, recogniser=True):
    audio_project(project, capsys, recogniser=recogniser)
    argv = ["draft-audio", "call-1", "5", "--said", "It's 1,450 rupees.", "--then", "--audio", "call.wav"]
    assert run(*argv) == 0
    out = capsys.readouterr().out
    assert (project / THEN).exists() and (project / "voice-tests/clips/call-1-5-then.wav").exists()
    assert "fails on the original call" in out and "public" in out
    return argv


def test_a_mishearing_followed_into_the_agent_becomes_an_approved_test(project, capsys):
    argv = then_project(project, capsys)
    assert "mode: audio_then_agent" in (project / THEN).read_text(encoding="utf-8")
    assert run(*argv) == 2  # never overwritten
    assert run("approve", THEN, "--by", "Saif") == 2
    assert "listen" in capsys.readouterr().err.lower()
    assert run("approve", THEN, "--by", "Saif", "--listened") == 0
    capsys.readouterr()
    assert run("run", "--repeat", "2") == 0
    out = capsys.readouterr().out
    before, then = out.split("audio_then_agent tests")
    assert "call-1-5-then" not in before
    assert "call-1-5-then  2/2 passed  [fake-nova -> fake-1]" in then and "1 of 1 passed" in then


def test_an_agent_that_acts_on_what_was_misheard_fails(project, monkeypatch, capsys):
    from voiceregress.schema.cases import ToolCall

    then_project(project, capsys)
    assert run("approve", THEN, "--by", "Saif", "--listened") == 0
    capsys.readouterr()
    monkeypatch.setattr(FakeAudio, "heard", Observation(heard="It's 45 rupees.", model="fake-nova"))
    wrong = (ToolCall(id="c", name="confirm", arguments={"total": 45, "minutes": 45}),)
    monkeypatch.setattr(FakeDriver, "said", Observation(tool_calls=wrong, model="fake-1"))
    assert run("run", THEN) == 1
    assert 'after hearing "It\'s 45 rupees.": confirm was called with minutes = 45' in capsys.readouterr().out


def test_without_a_recogniser_they_cannot_run_and_the_others_still_do(project, capsys):
    then_project(project, capsys, recogniser=False)
    assert run("approve", THEN, "--by", "Saif", "--listened") == 0
    capsys.readouterr()
    assert run("run") == 2
    out = capsys.readouterr().out
    assert "PASS  call-1-6-argument-said-minutes" in out
    assert "recogniser:" in out.split("audio_then_agent tests")[1]


def test_then_needs_a_problem_in_the_agents_reply_to_the_line(project, capsys):
    audio_project(project, capsys)
    base = ["draft-audio", "call-1", "4", "--said", "Let me see.", "--audio", "call.wav", "--then"]
    assert run(*base) == 2
    assert "went on" in capsys.readouterr().err
    assert run("draft-audio", "call-1", "8", "--said", "40 minutes.", "--audio", "call.wav", "--then") == 2
    assert "no rule finds a problem" in capsys.readouterr().err
    assert not list((project / "voice-tests").glob("*then*"))


def test_then_finds_an_agent_that_did_what_it_misheard(project, capsys):
    """On the call the agent confirmed the 1750 it heard; with the line as said, the rules find it."""
    config = project / "voiceregress.yaml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "rules:\n", "rules:\n  - {rule: argument_said, name: total_said, tool: confirm, argument: total}\n"
        ),
        encoding="utf-8",
    )
    then_project(project, capsys)
    text = (project / THEN).read_text(encoding="utf-8")
    assert "argument: total" in text and "argument: minutes" in text


def test_a_then_draft_that_does_not_detect_a_wrong_decision_says_so(project, capsys):
    audio_project(project, capsys)
    argv = ["draft-audio", "call-1", "5", "--said", "It's 1,750 rupees, in 45 minutes.", "--number", "1450"]
    assert run(*argv, "--then", "--audio", "call.wav") == 2
    assert "no rule finds a problem" in capsys.readouterr().err


def test_the_recogniser_hears_and_the_agent_answers(project, monkeypatch, capsys):
    """Each side gets its own target: the fakes above ignore theirs, so a swap would pass unseen."""
    then_project(project, capsys)
    assert run("approve", THEN, "--by", "Saif", "--listened") == 0
    module = next(project.glob("agent_*.py"))
    module.write_text(module.read_text(encoding="utf-8") + "def hear(inputs, started_at):\n    return 'stt'\n", "utf-8")
    config = project / "voiceregress.yaml"
    text = config.read_text(encoding="utf-8")
    config.write_text(text.replace(f"recogniser: {module.stem}:build", f"recogniser: {module.stem}:hear"), "utf-8")
    built: list[tuple[str, object]] = []

    async def heard(self, case, target):
        built.append(("recogniser", target(case.agent_inputs, case.started_at)))
        return FakeAudio.heard

    async def answered(self, case, target):
        built.append(("agent", target(case.agent_inputs, case.started_at)))
        return FakeDriver.said

    monkeypatch.setattr(FakeAudio, "run", heard)
    monkeypatch.setattr(FakeDriver, "run", answered)
    capsys.readouterr()
    assert run("run", THEN) == 0
    assert built == [("recogniser", "stt"), ("agent", None)]


# Milestone 25: show a call with its timing.
def timed_call(project, call_data):
    events = call_data["events"]
    events[0].update(spoke_from_ms=0, spoke_to_ms=1000, interrupted=True)  # the agent's first line, cut off
    events[3].update(spoke_from_ms=500, spoke_to_ms=900)  # the caller cut in 0.5 s into it
    events[7].update(spoke_from_ms=1900, spoke_to_ms=2000)
    events.append(
        {
            "type": "turn",
            "seq": 10,
            "offset_ms": 2600,
            "speaker": "agent",
            "text": "Okay.",
            "spoke_from_ms": 2600,
            "spoke_to_ms": 3000,
        }
    )
    (project / "timed.json").write_text(json.dumps({**call_data, "call_id": "call-t"}), encoding="utf-8")
    assert run("import", "timed.json") == 0


def test_show_lists_every_event_with_its_timing(project, call_data, capsys):
    timed_call(project, call_data)
    capsys.readouterr()
    assert run("show", "call-t") == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0] == "call-t: 10 events"
    assert "   1  0.0-1.0 s  agent: What is the total and the time?  [cut off: the caller began 0.5 s in]" in lines
    assert "   2  0.0 s      tool call: look_up" in lines  # padded to "0.0-1.0 s", the widest time
    assert "  10  2.6-3.0 s  agent: Okay.  [replied 0.6 s after the caller stopped]" in lines


def test_show_says_when_the_agent_began_before_the_caller_stopped(project, call_data, capsys):
    call_data["events"][7].update(spoke_from_ms=1900, spoke_to_ms=2800)
    call_data["events"].append(
        {
            "type": "turn",
            "seq": 10,
            "offset_ms": 2600,
            "speaker": "agent",
            "text": "Okay.",
            "spoke_from_ms": 2600,
            "spoke_to_ms": 3000,
        }
    )
    (project / "over.json").write_text(json.dumps({**call_data, "call_id": "call-o"}), encoding="utf-8")
    assert run("import", "over.json") == 0
    capsys.readouterr()
    assert run("show", "call-o") == 0
    assert "agent: Okay.  [began 0.2 s before the caller stopped]" in capsys.readouterr().out


def test_check_sums_up_the_timing(project, call_data, capsys):
    timed_call(project, call_data)
    capsys.readouterr()
    assert run("check", "call-t") == 0
    out = capsys.readouterr().out
    assert "  timing: 1 reply measured, slowest 0.6 s (event 10); the agent was cut off at event 1" in out.splitlines()


def test_a_call_without_times_shows_no_timing(project, capsys):
    assert run("import", "call.json") == 0
    capsys.readouterr()
    assert run("show", "call-1") == 0
    out = capsys.readouterr().out
    assert "  10" not in out and "[" not in out and "   5  0.99 s" not in out
    # Changed test (reason): the time column fits the widest time of the call (review: rows out of line)
    assert "   5  1.0 s  caller: It’s 1,750 rupees." in out.splitlines()
    assert run("check", "call-1") == 0
    assert "timing" not in capsys.readouterr().out


def test_check_names_the_slowest_of_several_replies(project, call_data, capsys):
    call_data["events"] = [
        {
            "type": "turn",
            "seq": 1,
            "offset_ms": 1000,
            "speaker": "caller",
            "text": "Hi",
            "spoke_from_ms": 0,
            "spoke_to_ms": 1000,
        },
        {
            "type": "turn",
            "seq": 2,
            "offset_ms": 1500,
            "speaker": "agent",
            "text": "Hello",
            "spoke_from_ms": 1500,
            "spoke_to_ms": 2000,
        },
        {
            "type": "turn",
            "seq": 3,
            "offset_ms": 4000,
            "speaker": "caller",
            "text": "Price?",
            "spoke_from_ms": 3000,
            "spoke_to_ms": 4000,
        },
        {
            "type": "turn",
            "seq": 4,
            "offset_ms": 6000,
            "speaker": "agent",
            "text": "600.",
            "spoke_from_ms": 6000,
            "spoke_to_ms": 7000,
        },
    ]
    (project / "two.json").write_text(json.dumps({**call_data, "call_id": "call-2"}), encoding="utf-8")
    assert run("import", "two.json") == 0
    capsys.readouterr()
    assert run("check", "call-2") == 0
    assert "  timing: 2 replies measured, slowest 2.0 s (event 4)" in capsys.readouterr().out.splitlines()


def test_a_cut_off_without_times_gives_no_timing_line(project, call_data, capsys):
    call_data["events"][0]["interrupted"] = True
    (project / "flag.json").write_text(json.dumps({**call_data, "call_id": "call-f"}), encoding="utf-8")
    assert run("import", "flag.json") == 0
    capsys.readouterr()
    assert run("check", "call-f") == 0
    assert "timing" not in capsys.readouterr().out
    assert run("show", "call-f") == 0
    assert "[cut off]" in capsys.readouterr().out


def test_show_keeps_its_columns_in_line_and_each_event_on_one_line(project, call_data, capsys):
    call_data["events"][5]["arguments"] = {"note": "two\nlines"}
    call_data["events"][6]["content"] = "refused\nfor now"
    call_data["events"][3].update(spoke_from_ms=123400, spoke_to_ms=130000)
    call_data["events"][4]["spoke_from_ms"] = 131000  # a start without an end
    (project / "cols.json").write_text(json.dumps({**call_data, "call_id": "call-c"}), encoding="utf-8")
    assert run("import", "cols.json") == 0
    capsys.readouterr()
    assert run("show", "call-c") == 0
    lines = capsys.readouterr().out.splitlines()[1:]
    assert len(lines) == len(call_data["events"])
    kinds = ("agent:", "caller:", "tool call:", "tool result:", "note")
    col = next(i for i in range(len(lines[0])) if lines[0][i:].startswith(kinds))
    assert all(line[col:].startswith(kinds) for line in lines)  # the text column starts at one place on every line
    assert any("123.4-130.0 s" in line for line in lines) and any("from 131.0 s" in line for line in lines)
    assert any("tool result: refused for now" in line for line in lines)


def test_check_says_when_nothing_could_be_measured_and_reads_small_and_early_replies(project, call_data, capsys):
    call_data["events"] = [
        {
            "type": "turn",
            "seq": 1,
            "offset_ms": 0,
            "speaker": "agent",
            "text": "Hi",
            "spoke_from_ms": 0,
            "spoke_to_ms": 500,
        },
    ]
    (project / "none.json").write_text(json.dumps({**call_data, "call_id": "call-n"}), encoding="utf-8")
    assert run("import", "none.json") == 0
    capsys.readouterr()
    assert run("check", "call-n") == 0
    assert "  timing: no reply could be measured" in capsys.readouterr().out.splitlines()
    call_data["events"] = [
        {
            "type": "turn",
            "seq": 1,
            "offset_ms": 0,
            "speaker": "caller",
            "text": "Hi",
            "spoke_from_ms": 0,
            "spoke_to_ms": 1000,
        },
        {
            "type": "turn",
            "seq": 2,
            "offset_ms": 0,
            "speaker": "agent",
            "text": "Hello",
            "spoke_from_ms": 600,
            "spoke_to_ms": 1500,
        },
        {
            "type": "turn",
            "seq": 3,
            "offset_ms": 0,
            "speaker": "caller",
            "text": "Ok",
            "spoke_from_ms": 2000,
            "spoke_to_ms": 2500,
        },
        {
            "type": "turn",
            "seq": 4,
            "offset_ms": 0,
            "speaker": "agent",
            "text": "Yes",
            "spoke_from_ms": 2530,
            "spoke_to_ms": 3000,
        },
    ]
    (project / "early.json").write_text(json.dumps({**call_data, "call_id": "call-e"}), encoding="utf-8")
    assert run("import", "early.json") == 0
    capsys.readouterr()
    assert run("check", "call-e") == 0
    assert "  timing: 2 replies measured, slowest 0.03 s (event 4)" in capsys.readouterr().out.splitlines()
    assert run("show", "call-e") == 0
    out = capsys.readouterr().out
    assert "[began 0.4 s before the caller stopped]" in out and "[replied 0.03 s after the caller stopped]" in out


# Milestone 26: barge-in tests.
class FakeSession:
    mode = "barge_in"
    heard = Observation(heard="It's 1,450 rupees.", model="fake-session")

    def blockers(self, case, target):
        return []

    async def run(self, case, target):
        return self.heard


def barge_project(project, call_data, monkeypatch, session=True):
    call_data["events"][0].update(spoke_from_ms=0, spoke_to_ms=1000)
    call_data["events"][4].update(spoke_from_ms=800, spoke_to_ms=1500)
    (project / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    ramp_wav(project / "call.wav")
    config = project / "voiceregress.yaml"
    module = next(project.glob("agent_*.py")).stem
    if session:
        config.write_text(config.read_text(encoding="utf-8") + f"session: {module}:build\n", encoding="utf-8")
    drivers = {"transcript": FakeDriver, "audio": FakeAudio, "barge_in": FakeSession}
    monkeypatch.setattr(cli, "build_driver", lambda config, mode, folders: drivers[mode]())
    assert run("import", "call.json") == 0


BARGE = "voice-tests/call-1-5-over-agent.yaml"
OVER = ["draft-audio", "call-1", "5", "--said", "It's 1,450 rupees.", "--number", "1450", "--audio", "call.wav"]


def test_a_line_said_over_the_agent_becomes_an_approved_barge_in_test(project, call_data, monkeypatch, capsys):
    barge_project(project, call_data, monkeypatch)
    capsys.readouterr()
    assert run(*OVER, "--over-agent") == 0
    out = capsys.readouterr().out
    text = (project / BARGE).read_text(encoding="utf-8")
    assert "mode: barge_in" in text and "agent_speech" in text
    assert "(0 to 2000 ms of the call)" in out and "fails on the original call" in out
    assert run("approve", BARGE, "--by", "Saif") == 2
    assert run("approve", BARGE, "--by", "Saif", "--listened") == 0
    capsys.readouterr()
    assert run("run", BARGE) == 0
    out = capsys.readouterr().out
    assert "barge_in tests" in out and "call-1-5-over-agent  1/1 passed  [fake-session]" in out


def test_a_barge_in_test_without_a_session_cannot_run(project, call_data, monkeypatch, capsys):
    barge_project(project, call_data, monkeypatch, session=False)
    assert run(*OVER, "--over-agent") == 0
    assert run("approve", BARGE, "--by", "Saif", "--listened") == 0
    capsys.readouterr()
    assert run("run", BARGE) == 2
    assert "session:" in capsys.readouterr().out


def test_over_agent_needs_speaking_times_and_sets_its_own_clip(project, capsys):
    ramp_wav(project / "call.wav")
    assert run("import", "call.json") == 0
    capsys.readouterr()
    assert run(*OVER, "--over-agent") == 2
    assert "speaking times" in capsys.readouterr().err
    assert run(*OVER, "--over-agent", "--from-ms", "100") == 2
    assert "--over-agent" in capsys.readouterr().err
    assert run(*OVER, "--over-agent", "--then") == 2
    assert "--over-agent" in capsys.readouterr().err


def test_barge_in_replay_is_livekit_only_for_now(tmp_path):
    from voiceregress.cli.config import ConfigError, load_config

    (tmp_path / "voiceregress.yaml").write_text(
        "version: 1\ndriver: pipecat\ntarget: a:b\nsession: a:c\nrules: []\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="LiveKit"):
        REAL_DRIVER(load_config(tmp_path / "voiceregress.yaml"), "barge_in", {})


def test_over_agent_with_then_is_refused_before_any_rule_runs(project, call_data, monkeypatch, capsys):
    barge_project(project, call_data, monkeypatch)
    monkeypatch.setattr(cli, "follow_findings", lambda *a, **k: (_ for _ in ()).throw(AssertionError("rules ran")))
    capsys.readouterr()
    assert run(*OVER, "--over-agent", "--then") == 2
    assert "--over-agent" in capsys.readouterr().err


def test_a_barge_in_window_outside_the_audio_says_so(project, call_data, monkeypatch, capsys):
    barge_project(project, call_data, monkeypatch)  # the audio is 2 s long
    call_data["events"][4].update(spoke_from_ms=800, spoke_to_ms=9000)
    (project / "long.json").write_text(json.dumps({**call_data, "call_id": "call-w"}), encoding="utf-8")
    assert run("import", "long.json") == 0
    capsys.readouterr()
    assert run("draft-audio", "call-w", *OVER[2:], "--over-agent") == 2
    err = capsys.readouterr().err
    assert "needs the caller's audio for all of it" in err and "--from-ms" not in err
