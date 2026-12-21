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


@pytest.fixture
def project(tmp_path, monkeypatch, call_data):
    module = f"agent_{tmp_path.name.replace('-', '_')}"
    (tmp_path / f"{module}.py").write_text("def build(inputs, started_at):\n    return None\n", encoding="utf-8")
    (tmp_path / "voiceregress.yaml").write_text(CONFIG.format(module=module), encoding="utf-8")
    (tmp_path / "call.json").write_text(json.dumps(call_data), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(cli, "build_driver", lambda config: FakeDriver())
    return tmp_path


def run(*argv):
    return cli.main(list(argv))


TEST = "voice-tests/call-1-6-argument-said.yaml"


def test_the_whole_path_from_a_call_to_a_passing_test(project, capsys):
    assert run("import", "call.json") == 0
    assert "cut-off tool calls are not recorded" in capsys.readouterr().out
    assert run("check", "call-1") == 0
    out = capsys.readouterr().out
    assert "1 finding" in out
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
    assert "gone" in capsys.readouterr().err
