"""Tests of tools/checks/budgets.py, offline: a stand-in tokenizer and fetcher, never the network."""

import hashlib
import importlib.util
import json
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


def test_an_over_budget_prompt_or_skill_fails_and_one_at_its_budget_passes() -> None:
    at_budget = {"prompts.system": "w " * 1500, "skills.description": "w " * 60}
    assert CHECK.text_problems(at_budget, BUDGETS, words) == []
    over = {"prompts.system": "w " * 1501, "skills.official_body": "w " * 2001, "prompts.nothing": "w"}
    assert CHECK.text_problems(over, BUDGETS, words) == [
        "prompts.system: 1501 tokens, over its budget of 1500",
        "skills.official_body: 2001 tokens, over its budget of 2000",
        "prompts.nothing: no budget has this name",
    ]


def test_a_catalogue_line_over_its_budget_fails() -> None:
    catalogue = "search: " + "w " * 10 + "\nrelax: " + "w " * 45
    assert CHECK.text_problems({"prompts.catalogue": catalogue}, BUDGETS, words) == [
        "prompts.catalogue: line 2 has 46 tokens, over its budget of 40"
    ]


def test_registered_texts_are_checked_by_check() -> None:
    problems, _ = CHECK.check(
        REPO, count=estimate_tokens, estimate=estimate_tokens, texts={"prompts.router": "w " * 4000}
    )
    assert "prompts.router: 8000 tokens, over its budget of 3000" in problems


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
