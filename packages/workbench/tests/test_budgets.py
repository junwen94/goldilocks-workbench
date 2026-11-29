"""The budgets read from the package's budgets.toml, and the run-time token estimate (plan, M1; owner's decision 15)."""

from importlib import resources

import pytest
from pydantic import ValidationError

from goldilocks_workbench.budgets import estimate_tokens, load_budgets, parse_budgets

TEXT = resources.files("goldilocks_workbench").joinpath("budgets.toml").read_text(encoding="utf-8")


def test_the_budgets_ship_inside_the_package_and_hold_the_plan_s_values() -> None:
    assert load_budgets().model_dump() == {
        "context": {"num_ctx": 32768, "reply_reserve": 4096},
        "prompts": {
            "system": 1500,
            "catalogue": 1200,
            "catalogue_line": 40,
            "step_two": 4000,
            "router": 3000,
            "verbatim_history": 12000,
        },
        "skills": {
            "descriptions_total": 1500,
            "description": 60,
            "official_body": 2000,
            "third_party_body_refused_over": 4000,
        },
        "tool_results": {"output_cap": 1200},
        "checkpoint": {"bytes_per_step": 16384},
        "light_agent": {"tool_calls_per_turn": 6},
    }


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (("output_cap = 1200", "output_cap = 0"), "greater than 0"),
        (("output_cap = 1200", "output_cap = 1200\nspare = 1"), "Extra inputs"),
        (("tool_calls_per_turn = 6", ""), "Field required"),
    ],
)
def test_a_missing_unknown_or_non_positive_budget_is_refused(change: tuple[str, str], expected: str) -> None:
    assert change[0] in TEXT
    with pytest.raises(ValidationError, match=expected):
        parse_budgets(TEXT.replace(change[0], change[1], 1))


@pytest.mark.parametrize(
    ("text", "tokens"),
    [
        ("", 0),
        ("12345", 5),
        ("hello", 4),
        ("ab", 2),
        ('{"a":1}', 7),
        (" ", 1),
        ("  ", 2),
        (" " * 128, 4),
        ("\t" * 16, 3),
        ("\n" * 32, 3),
        ("\r\n" * 4, 8),
        (" \t", 2),
        ("é", 2),
        ("\u80fd\u91cf", 6),
        ("\ud800", 3),
        ("\U0001d160", 12),
    ],
)
def test_the_estimate_counts_by_kind_of_character(text: str, tokens: int) -> None:
    assert estimate_tokens(text) == tokens


def test_the_estimate_grows_with_the_text() -> None:
    for text in ['{"energy":-12.345,"unit":"eV"}', "Fe2O3 relaxed in 12 steps.", "a\tb\r\nc", "Å µB"]:
        assert estimate_tokens(text + text) >= estimate_tokens(text)
