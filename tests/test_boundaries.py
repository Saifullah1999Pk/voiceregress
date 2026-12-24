"""The core knows no framework and no agent under test (constitution II)."""

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent / "src" / "voiceregress"
STDLIB_AND_OWN = {
    "schema": {"schema"},
    "store": {"schema", "store"},
    "evaluation": {"schema", "evaluation"},
    "regression": {"schema", "evaluation", "regression"},
}
THIRD_PARTY = {"schema": {"pydantic"}, "store": {"yaml", "pydantic"}, "evaluation": {"pydantic"}, "regression": set()}


def imports(source: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "use absolute imports"
            found.add(node.module or "")
    return found


def violations(package: str, source: str) -> list[str]:
    import sys

    bad = []
    for name in imports(source):
        top, *rest = name.split(".")
        if top == "voiceregress":
            if not rest or rest[0] not in STDLIB_AND_OWN[package]:
                bad.append(name)
        elif top not in sys.stdlib_module_names and top not in THIRD_PARTY[package]:
            bad.append(name)
    return bad


@pytest.mark.parametrize("package", sorted(STDLIB_AND_OWN))
def test_core_packages_import_only_what_they_may(package):
    files = list((ROOT / package).rglob("*.py"))
    assert files
    assert {str(f): v for f in files if (v := violations(package, f.read_text(encoding="utf-8")))} == {}


@pytest.mark.parametrize(
    "line", ["import livekit.agents", "from order_agent import x", "from voiceregress.cli import main"]
)
def test_the_check_itself_catches_a_forbidden_import(line):
    assert violations("regression", line)


# Words of the agents voiceregress was proven on: none may appear in the core's code (Constitution II, FR-004).
DOMAIN_WORDS = re.compile(
    r"\b(restaurants?|rupees?|karahi|tikka|menu|confirm_order|delivery|clinic|appointment|dental)\b", re.I
)


def test_the_core_holds_no_words_of_any_agents_domain():
    found = []
    for package in ("schema", "store", "evaluation", "regression"):
        for path in sorted((ROOT / package).rglob("*.py")):
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if DOMAIN_WORDS.search(line):
                    found.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()}")
    assert found == []
