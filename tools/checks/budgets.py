"""Checks the size budgets against qwen3.8 27B's tokenizer (plan, M1; D10, D11; owner's decision 15).

The tokenizer is Qwen/Qwen3.8-27B's tokenizer.json at a pinned revision, fetched once into a cache outside the
repository (``GOLDILOCKS_CACHE``, by default ``~/.cache/goldilocks``) and checked against its sha256, before it is
written and on every run; it is never committed (AGENTS.md, rule 1; Apache-2.0). It has the same vocabulary and merges
as the tokenizer of Ollama's qwen3.8:27b, which spike S1b counted with, and gives the same counts on raw text
(research for M1e, 2026-11-29). If it cannot be fetched or its checksum differs, the check fails; it does not skip.

What it checks:
- budgets.toml, inside the shared package, loads, and every prompt budget fits in num_ctx less the reply reserve;
- every text that ships is within the budget that holds it, and a catalogue's lines within theirs ("an over-budget
  prompt fails", plan, M1): each form's catalogue, generated from the registry as its profile builds it, and each
  tool's step-two interface, which must fit step two's budget even alone (``registered_texts``); prompts and skills
  join as their milestones write them;
- the run-time estimate (``goldilocks_workbench.budgets.estimate_tokens``) never counts fewer tokens than the
  tokenizer on the corpus: documents serialised as the dispatch path serialises results and errors, raw text, and
  the predecessor's recorded tool results (``spikes/S1/predecessor/fixtures``);
- the corpus is strong enough to catch an estimate that counts letters at half the rate: if such an estimate never
  undercounts, the corpus has lost the texts that test it.

Usage: python tools/checks/budgets.py ROOT   (prints "budgets: ok (...)", or each problem and exits 1)
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sys
import tempfile
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPOSITORY = "Qwen/Qwen3.8-27B"
REVISION = "37561816e66b5b9153b1b64c10968c18c1e6f4a0"
URL = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/tokenizer.json"
SHA256 = "0997f410c57a1f4e53b09e4be8f4a172d90edd9564368fb0847030937229b9f3"
CORPUS_SEED = 2026
CORPUS_SIZE = 400

Count = Callable[[str], int]


@dataclass(frozen=True)
class Text:
    """A text that ships, the budget that holds it ("prompts.catalogue", ...) and what it is, for the report."""

    budget: str
    label: str
    text: str


def registered_texts() -> list[Text]:
    """Every form's catalogue, as its profile generates it from the registry, and every offered tool's step-two
    interface (D27). The forms' packages are importable here: the check runs in the environment of every package."""
    from goldilocks_ada.modules import profile as ada
    from goldilocks_agent.modules import profile as agent
    from goldilocks_chat.modules import profile as chat
    from goldilocks_workbench.registry import ToolSpec, interfaces_text

    texts: list[Text] = []
    tools: dict[str, ToolSpec] = {}
    for profile in (chat(), agent(), ada()):
        texts.append(Text("prompts.catalogue", f"the {profile.form} catalogue", profile.catalogue))
        tools |= {tool.id: tool for tool in profile.tools}
    texts += [
        Text("prompts.step_two", f"{tool_id}'s interface", interfaces_text([tool])) for tool_id, tool in tools.items()
    ]
    return texts


def cache_path() -> Path:
    root = Path(os.environ.get("GOLDILOCKS_CACHE", Path.home() / ".cache" / "goldilocks"))
    return root / "qwen-tokenizer" / REVISION[:7] / "tokenizer.json"


def fetch(target: Path, url: str = URL, sha256: str = SHA256, opener: Callable[[str], bytes] | None = None) -> Path:
    """The tokenizer file at ``target``, downloaded if missing. Bytes whose sha256 differs are never written, and a
    cached file whose sha256 differs is refused."""
    if not target.exists():
        data = (opener or _download)(url)
        found = hashlib.sha256(data).hexdigest()
        if found != sha256:
            raise ValueError(f"{url} gave {len(data)} bytes with sha256 {found}, not {sha256}")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".partial", delete=False) as partial:
            partial.write(data)
        os.replace(partial.name, target)
    found = hashlib.sha256(target.read_bytes()).hexdigest()
    if found != sha256:
        raise ValueError(f"{target} has sha256 {found}, not {sha256}; delete it to fetch {url} again")
    return target


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as response:
        data: bytes = response.read()
    return data


def tokenizer_count(path: Path) -> Count:
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(path))
    return lambda text: len(tokenizer.encode(text, add_special_tokens=False).ids)


# The corpus

WORDS = [
    "energy",
    "band",
    "gap",
    "structure",
    "relax",
    "converged",
    "phonon",
    "magnetic",
    "ordering",
    "site",
    "k-point",
]
FORMULAS = ["Fe2O3", "GaAs", "Si", "LiFePO4", "SrTiO3", "MnBi2Te4", "CsPbI3", "Al2O3", "NbSeTe", "BaTiO3"]
UNITS = ["eV", "eV/atom", "Ry", "1", "Å", "Å^3", "µB", "°C", "cm⁻¹", "GPa", "s"]
WORDS_ZH = ["\u80fd\u91cf", "\u5e26\u9699", "\u7ed3\u6784", "\u6536\u655b", "\u78c1\u6027", "\u58f0\u5b50"]
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def corpus(root: Path, seed: int = CORPUS_SEED, size: int = CORPUS_SIZE) -> list[str]:
    """Results and errors as the dispatch path serialises them, raw text, and the predecessor's recorded results."""
    from goldilocks_workbench.contracts import ErrorEnvelope, Problem
    from goldilocks_workbench.dispatch.call import envelope_content, result_content

    rng = random.Random(seed)
    texts = [result_content(_document(rng, depth=0)) for _ in range(size)]
    for index in range(size // 10):
        envelope = ErrorEnvelope(
            kind="invalid_arguments",
            retriable=True,
            problems=tuple(Problem(field=_identifier(rng), problem=_phrase(rng)) for _ in range(index % 6 + 1)),
            next_steps=f"Call {_identifier(rng)} again with corrected arguments.",
            message=_phrase(rng) if index % 2 else None,
        )
        texts.append(envelope_content(envelope))
    texts += [_raw_text(rng) for _ in range(size // 10)]
    fixtures = root / "spikes" / "S1" / "predecessor" / "fixtures"
    texts += [result_content(json.loads(path.read_text())) for path in sorted(fixtures.glob("*.json"))]
    return texts


def _document(rng: random.Random, depth: int) -> Any:
    kind = rng.choice(["object", "object", "array"] if depth < 3 else ["scalar"])
    if kind == "object":
        keys = [_identifier(rng) if rng.random() < 0.3 else rng.choice(WORDS) for _ in range(rng.randint(1, 6))]
        return {key: _document(rng, depth + 1) for key in keys}
    if kind == "array":
        return [_scalar(rng) for _ in range(rng.randint(0, 30))]
    return _scalar(rng)


def _scalar(rng: random.Random) -> Any:
    pick = rng.randrange(13)
    if pick == 0:
        return rng.randint(-(10**6), 10**6)
    if pick == 1:
        return round(rng.uniform(-100, 100), rng.randint(0, 8))
    if pick == 2:
        return float(f"{rng.uniform(1, 10):.4f}e{rng.randint(-12, 12)}")
    if pick == 3:
        return rng.choice(FORMULAS) + rng.choice(["", "-mp-149", " (P4/mmm)"])
    if pick == 4:
        return _phrase(rng)
    if pick == 5:
        return rng.choice([True, False, None])
    if pick == 6:
        return {"number": round(rng.uniform(-10, 10), 4), "unit": rng.choice(UNITS), "evidence": "mlip"}
    if pick == 7:
        return "".join(rng.choice(ALPHABET) for _ in range(rng.randint(8, 40)))
    if pick == 8:
        return "".join(rng.choice("0123456789abcdef") for _ in range(rng.choice([8, 32, 40, 64])))
    if pick == 9:
        digits = "".join(rng.choice("0123456789abcdef") for _ in range(32))
        return f"{digits[:8]}-{digits[8:12]}-{digits[12:16]}-{digits[16:20]}-{digits[20:]}"
    if pick == 10:
        return "/".join(["", "home", "user", *(_identifier(rng) for _ in range(rng.randint(1, 4)))]) + ".json"
    if pick == 11:
        return "".join(rng.choice(WORDS_ZH) for _ in range(rng.randint(1, 8)))
    return "".join(w.capitalize() for w in rng.sample(WORDS, rng.randint(2, 4))) + rng.choice(["Error", "Result", ""])


def _identifier(rng: random.Random) -> str:
    parts = ["demo", "dft", "set", "kpoints", "smearing", "grid", "cutoff", "search"]
    return "_".join(rng.sample(parts, rng.randint(1, 3)))


def _phrase(rng: random.Random) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 12)))


def _raw_text(rng: random.Random) -> str:
    """Text as a prompt or a log holds it: indented JSON, tabs, blank lines, Windows line ends, sentences."""
    body = json.dumps(_document(rng, depth=1), ensure_ascii=False, indent=rng.choice([2, 4]))
    sentence = _phrase(rng).capitalize() + "."
    joiner = rng.choice(["\n", "\r\n", "\n\n\n", "\t", "\t\t\t", " " * rng.randint(1, 80)])
    return joiner.join([sentence, body, sentence])


# The checks


def undercounts(texts: Iterable[str], count: Count, estimate: Count) -> list[str]:
    problems = []
    for index, text in enumerate(texts):
        real, guess = count(text), estimate(text)
        if guess < real:
            problems.append(f"text {index} ({text[:40]!r}...): estimate {guess} is below the tokenizer's {real}")
    return problems


def weakened(text: str) -> int:
    """The estimate with letters counted at half its rate, one per 3; the corpus must catch it."""
    from goldilocks_workbench.budgets import estimate_tokens

    runs = re.findall(r"[A-Za-z]+", text)
    return estimate_tokens(text) - sum(-(-len(run) * 2 // 3) - -(-len(run) // 3) for run in runs)


def budget_problems(text: str) -> list[str]:
    from goldilocks_workbench.budgets import parse_budgets

    try:
        budgets = parse_budgets(text)
    except Exception as error:
        return [f"budgets.toml does not load: {error}"]
    room = budgets.context.num_ctx - budgets.context.reply_reserve
    return [
        f"the {name} budget, {value}, does not fit in num_ctx less the reply reserve, {room}"
        for name, value in budgets.prompts.model_dump().items()
        if value > room
    ]


def text_problems(texts: Iterable[Text], budgets_text: str, count: Count) -> list[str]:
    """Each text within the budget that holds it; a catalogue's lines within theirs."""
    from goldilocks_workbench.budgets import parse_budgets

    limits = parse_budgets(budgets_text).model_dump()
    problems = []
    for entry in texts:
        where = f"{entry.label} ({entry.budget})"
        table, _, name = entry.budget.partition(".")
        limit = limits.get(table, {}).get(name)
        if not isinstance(limit, int):
            problems.append(f"{where}: no budget has this name")
            continue
        tokens = count(entry.text)
        if tokens > limit:
            problems.append(f"{where}: {tokens} tokens, over its budget of {limit}")
        if entry.budget == "prompts.catalogue":
            line_limit = limits["prompts"]["catalogue_line"]
            problems += [
                f"{where}: line {number} has {count(line)} tokens, over its budget of {line_limit}"
                for number, line in enumerate(entry.text.splitlines(), start=1)
                if count(line) > line_limit
            ]
    return problems


def check(root: Path, count: Count, estimate: Count, texts: Iterable[Text] | None = None) -> tuple[list[str], int]:
    budgets_path = root / "packages" / "workbench" / "src" / "goldilocks_workbench" / "budgets.toml"
    budgets_text = budgets_path.read_text(encoding="utf-8")
    documents = corpus(root)
    problems = budget_problems(budgets_text)
    if not problems:
        problems += text_problems(registered_texts() if texts is None else texts, budgets_text, count)
    problems += undercounts(documents, count, estimate)
    if not undercounts(documents, count, weakened):
        problems.append("the corpus no longer catches an estimate that counts letters at half the rate")
    return problems, len(documents)


def main(argv: list[str]) -> int:
    from goldilocks_workbench.budgets import estimate_tokens

    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[2]
    try:
        path = fetch(cache_path())
    except Exception as error:
        print(f"budgets: the tokenizer could not be fetched from {URL} into {cache_path()}: {error}")
        print("budgets: FAILED")
        return 1
    problems, size = check(root, tokenizer_count(path), estimate_tokens)
    for problem in problems:
        print(f"budgets: {problem}")
    if problems:
        print(f"budgets: FAILED ({len(problems)} problems)")
        return 1
    print(f"budgets: ok (estimate at or above the tokenizer on {size} texts; {REPOSITORY}@{REVISION[:7]})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
