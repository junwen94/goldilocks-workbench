"""Tests of tools/checks/budgets.py, offline: a stand-in tokenizer and fetcher, never the network."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace

from goldilocks_workbench.budgets import estimate_tokens

SCRIPT = Path(__file__).resolve().parents[1] / "budgets.py"
REPO = Path(__file__).resolve().parents[3]
BUDGETS = (REPO / "packages/workbench/src/goldilocks_workbench/budgets.toml").read_text()


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("budgets_check", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


CHECK = load()


def test_a_missing_tokenizer_is_fetched_once_and_checked(tmp_path: Path) -> None:
    data = b'{"stand-in": true}'
    target = tmp_path / "cache" / "tokenizer.json"
    fetched: list[str] = []

    def opener(url: str) -> bytes:
        fetched.append(url)
        return data

    sha = hashlib.sha256(data).hexdigest()
    for _ in range(2):
        assert CHECK.fetch(target, url="https://example.org/t.json", sha256=sha, opener=opener) == target
    assert fetched == ["https://example.org/t.json"] and target.read_bytes() == data
    assert sorted(p.name for p in target.parent.iterdir()) == ["tokenizer.json"]


def test_downloaded_bytes_with_another_checksum_are_never_written(tmp_path: Path) -> None:
    target = tmp_path / "cache" / "tokenizer.json"
    with pytest.raises(ValueError, match="gave 5 bytes with sha256"):
        CHECK.fetch(target, sha256="0" * 64, opener=lambda url: b"proxy")
    assert not target.parent.exists()


def test_a_cached_tokenizer_with_another_checksum_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "tokenizer.json"
    target.write_bytes(b"something else")
    with pytest.raises(ValueError, match="delete it to fetch"):
        CHECK.fetch(target, sha256="0" * 64, opener=lambda url: b"")


def test_a_failed_download_is_an_error_not_a_skip(tmp_path: Path) -> None:
    def opener(url: str) -> bytes:
        raise OSError("no network")

    with pytest.raises(OSError, match="no network"):
        CHECK.fetch(tmp_path / "tokenizer.json", opener=opener)


def test_main_fails_when_the_tokenizer_cannot_be_had(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GOLDILOCKS_CACHE", str(tmp_path))
    cached = CHECK.cache_path()
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"not the tokenizer")
    assert CHECK.main(["budgets.py", str(REPO)]) == 1
    out = capsys.readouterr().out
    assert "could not be fetched" in out and out.rstrip().endswith("budgets: FAILED")


def test_main_fails_and_says_why_when_the_estimate_undercounts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(CHECK, "fetch", lambda target: tmp_path / "t.json")
    monkeypatch.setattr(CHECK, "tokenizer_count", lambda path: lambda text: estimate_tokens(text) + 1)
    assert CHECK.main(["budgets.py", str(REPO)]) == 1
    out = capsys.readouterr().out
    assert "budgets: text 0 (" in out and "FAILED (" in out


def test_main_passes_when_the_estimate_is_never_below() -> None:
    problems, size = CHECK.check(REPO, count=lambda text: estimate_tokens(text) // 2 + 1, estimate=estimate_tokens)
    assert size > CHECK.CORPUS_SIZE
    assert all(p.startswith("the corpus no longer") for p in problems)


def test_the_corpus_must_catch_an_estimate_that_counts_letters_at_half_the_rate() -> None:
    problems, _ = CHECK.check(REPO, count=CHECK.weakened, estimate=estimate_tokens)
    assert "the corpus no longer catches an estimate that counts letters at half the rate" in problems
    assert CHECK.weakened("abcdef") < estimate_tokens("abcdef") and CHECK.weakened("123") == estimate_tokens("123")


def test_an_undercount_is_reported_and_an_overcount_is_not() -> None:
    assert CHECK.undercounts(["abc", "de"], count=len, estimate=lambda text: len(text) - 1)[0].startswith("text 0")
    assert CHECK.undercounts(["abc"], count=len, estimate=lambda text: len(text) + 5) == []


def test_a_prompt_budget_must_fit_in_the_context_less_the_reply_reserve() -> None:
    assert CHECK.budget_problems(BUDGETS) == []
    assert "does not fit" in CHECK.budget_problems(BUDGETS.replace("step_two = 4000", "step_two = 30000"))[0]
    assert "does not load" in CHECK.budget_problems(BUDGETS.replace("router = 3000", "router = -1"))[0]


def words(text: str) -> int:
    return len(text.split())


def module_with(name: str, package: str) -> object:
    """A module with one tool, ``<name>:look``, offered by every form its package allows."""
    from typing import Annotated

    from pydantic import BaseModel, ConfigDict

    from goldilocks_workbench.contracts import DIMENSIONLESS, Unit
    from goldilocks_workbench.registry import Example, Form, SideEffect, ToolModule, ToolSpec

    class Query(BaseModel):
        model_config = ConfigDict(extra="forbid")
        formula: str

    class Found(BaseModel):
        count: Annotated[int, Unit(DIMENSIONLESS)]

    tool = ToolSpec(
        id=f"{name}:look",
        version="1.0.0",
        summary="A tool for the tests.",
        input_model=Query,
        return_model=Found,
        run=lambda args, context: Found(count=1),
        examples=(Example(args={"formula": "Si"}, shows="a formula"),),
        side_effect=SideEffect.READ_ONLY,
    )
    forms = frozenset(Form) if package == "goldilocks-workbench" else frozenset({Form.ADA})
    return ToolModule(name, name.title(), package, forms, (tool,))


def texts(**entries: str) -> list[object]:
    return [CHECK.Text(budget.replace("__", "."), budget.replace("__", "."), text) for budget, text in entries.items()]


def test_an_over_budget_prompt_or_skill_fails_and_one_at_its_budget_passes() -> None:
    at_budget = texts(prompts__system="w " * 1500, skills__description="w " * 60)
    assert CHECK.text_problems(at_budget, BUDGETS, words) == []
    over = texts(prompts__system="w " * 1501, skills__official_body="w " * 2001, prompts__nothing="w")
    assert CHECK.text_problems(over, BUDGETS, words) == [
        "prompts.system (prompts.system): 1501 tokens, over its budget of 1500",
        "skills.official_body (skills.official_body): 2001 tokens, over its budget of 2000",
        "prompts.nothing (prompts.nothing): no budget has this name",
    ]


def test_a_catalogue_line_over_its_budget_fails() -> None:
    catalogue = "search: " + "w " * 10 + "\nrelax: " + "w " * 45
    entry = CHECK.Text("prompts.catalogue", "the chat catalogue", catalogue)
    assert CHECK.text_problems([entry], BUDGETS, words) == [
        "the chat catalogue (prompts.catalogue): line 2 has 46 tokens, over its budget of 40"
    ]


def test_registered_texts_are_checked_by_check() -> None:
    entry = CHECK.Text("prompts.router", "a router prompt", "w " * 4000)
    problems, _ = CHECK.check(REPO, count=estimate_tokens, estimate=estimate_tokens, texts=[entry])
    assert "a router prompt (prompts.router): 8000 tokens, over its budget of 3000" in problems


def test_every_form_s_catalogue_and_every_tool_s_interface_are_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    import goldilocks_ada.modules
    import goldilocks_workbench.modules

    shared, own = module_with("finder", "goldilocks-workbench"), module_with("queue", "goldilocks-ada")
    monkeypatch.setattr(goldilocks_workbench.modules, "MODULES", (shared,))
    monkeypatch.setattr(goldilocks_ada.modules, "MODULES", (own,))
    monkeypatch.setattr("goldilocks_agent.modules.MODULES", ())
    for module in ("goldilocks_chat.modules", "goldilocks_agent.modules", "goldilocks_ada.modules"):
        monkeypatch.setattr(f"{module}.SHARED", (shared,))
    registered = CHECK.registered_texts()
    labels = [(entry.budget, entry.label) for entry in registered]
    assert labels == [
        ("prompts.catalogue", "the chat catalogue"),
        ("prompts.catalogue", "the agent catalogue"),
        ("prompts.catalogue", "the ada catalogue"),
        ("prompts.step_two", "finder:look's interface"),
        ("prompts.step_two", "queue:look's interface"),
    ]
    assert registered[2].text == "finder_look: A tool for the tests.\nqueue_look: A tool for the tests."


def test_the_corpus_is_the_same_on_every_run_and_holds_every_kind_of_text() -> None:
    first, second = CHECK.corpus(REPO), CHECK.corpus(REPO)
    fixtures = sorted((REPO / "spikes/S1/predecessor/fixtures").glob("*.json"))
    assert first == second and fixtures
    assert len(first) == CHECK.CORPUS_SIZE + 2 * (CHECK.CORPUS_SIZE // 10) + len(fixtures)
    joined = "".join(first)
    assert '{"result":' in joined and '{"error":' in joined
    assert "Å" in joined and "\u80fd" in joined and "\t" in joined and "\r\n" in joined


def test_a_stand_in_tokenizer_file_counts_through_the_tokenizers_library(tmp_path: Path) -> None:
    tokenizer = Tokenizer(WordLevel({"[UNK]": 0, "band": 1, "gap": 2}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = Whitespace()
    path = tmp_path / "tokenizer.json"
    tokenizer.save(str(path))
    assert CHECK.tokenizer_count(path)("band gap band") == 3
    assert json.loads(path.read_text())["model"]["type"] == "WordLevel"
