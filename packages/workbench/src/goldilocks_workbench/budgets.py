"""The size budgets, read from the package's budgets.toml, and the run-time estimate of a text's tokens (plan, M1;
D10, D11; owner's decisions 15 and 22).

``load_budgets`` reads ``budgets.toml`` through ``importlib.resources``, so the wheel, the container and the macOS app
all read the file that ships inside the package. ``estimate_tokens`` counts a text's tokens at run time without a
tokenizer, so that chat and Ada take no new run-time dependency (owner's decision 15). It is meant never to count
fewer tokens than qwen3.8 27B's tokenizer, and ``tools/checks/budgets.py`` holds it to that on a corpus with the
pinned tokenizer. On the NFC form of the text, as the tokenizer reads it: an ASCII digit counts 1, a run of ASCII
letters one per 1.5 letters, an ASCII punctuation mark 1, a run of spaces one per space up to 2 plus one per 64, a
run of tabs 1 plus one per 8, a run of line feeds 1 plus one per 16, any other character, a carriage return
included, one per byte of its UTF-8 form.

The property was measured on whole documents, as the dispatch path serialises a result (research for this PR,
2026-11-29: over 6,000 generated tool-result documents the estimate ran 1.37 times the tokenizer's count, exactly on
arrays of numbers). A short string standing alone can come out one token under, if its letters are in mixed case
(base64, identifiers, element symbols run together), so a caller estimates the serialised document, never one field
on its own, and tool results keep binary data behind a reference.
"""

from __future__ import annotations

import functools
import re
import tomllib
import unicodedata
from importlib import resources
from typing import Final

from pydantic import BaseModel, ConfigDict, PositiveInt

_PIECE: Final = re.compile(r"[0-9]|[A-Za-z]+| +|\t+|\n+|[!-/:-@\[-`{-~]|[\s\S]")
_FROZEN: Final = ConfigDict(extra="forbid", frozen=True)


class Context(BaseModel):
    model_config = _FROZEN
    num_ctx: PositiveInt
    reply_reserve: PositiveInt


class Prompts(BaseModel):
    model_config = _FROZEN
    system: PositiveInt
    catalogue: PositiveInt
    catalogue_line: PositiveInt
    step_two: PositiveInt
    router: PositiveInt
    verbatim_history: PositiveInt


class Skills(BaseModel):
    model_config = _FROZEN
    descriptions_total: PositiveInt
    description: PositiveInt
    official_body: PositiveInt
    third_party_body_refused_over: PositiveInt


class ToolResults(BaseModel):
    model_config = _FROZEN
    output_cap: PositiveInt


class Checkpoint(BaseModel):
    model_config = _FROZEN
    bytes_per_step: PositiveInt


class LightAgent(BaseModel):
    model_config = _FROZEN
    tool_calls_per_turn: PositiveInt


class Budgets(BaseModel):
    """The budgets, in tokens of qwen3.8 27B's tokenizer unless a name says otherwise."""

    model_config = _FROZEN
    context: Context
    prompts: Prompts
    skills: Skills
    tool_results: ToolResults
    checkpoint: Checkpoint
    light_agent: LightAgent


def parse_budgets(text: str) -> Budgets:
    """Budgets from the text of a budgets.toml; refuses a missing, unknown or non-positive value."""
    return Budgets.model_validate(tomllib.loads(text))


@functools.cache
def load_budgets() -> Budgets:
    """The budgets in the budgets.toml that ships inside this package."""
    return parse_budgets(resources.files("goldilocks_workbench").joinpath("budgets.toml").read_text(encoding="utf-8"))


def estimate_tokens(text: str) -> int:
    """A count of the text's tokens meant never to be below qwen3.8 27B's (see the module's docstring)."""
    total = 0
    for piece in _PIECE.findall(unicodedata.normalize("NFC", text)):
        first = piece[0]
        if first.isascii() and first.isalpha():
            total += -(-len(piece) * 2 // 3)
        elif first == " ":
            total += min(len(piece), 2) + len(piece) // 64
        elif first == "\t":
            total += 1 + len(piece) // 8
        elif first == "\n":
            total += 1 + len(piece) // 16
        else:
            total += len(piece.encode("utf-8", "surrogatepass"))
    return total
