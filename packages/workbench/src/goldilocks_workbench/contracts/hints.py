"""Words a model may use for an argument or an allowed value, kept to suggest the right one in a refusal (D10).

Spike S1a (``changes/2026-11-25-workbench/spikes/S1a-qwen-mechanics.md``): under a schema that allowed four smearing
values, with no hint in the prompt, the model mapped "cold smearing" to a valid but wrong value in 12 of 12 calls,
which no argument check can catch; a hand-written call with 'cold' (case r05), refused with "did you mean
marzari-vanderbilt?", was fixed by one rewrite; and a value named in a prompt's hint leaked into answers where the
user named none. So these hints are data that only a refusal reads: they are not in the schema the model sees, and a
call that uses one is refused, never mapped (plan, "Conflicts, resolved": "reject with a reason and a 'did you mean'
(D10) ... no aliasing of names, paths or IDs"). The allowed values themselves stay the field's type, the one source
for the schema and the check (ChatMOF's "one source for allowed values and the check", a design the plan's code
review uses). A hint on a list or dict field covers its items.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType


class NameHints:
    """Other names a model may use for this argument, matched in any case: ``Annotated[str, NameHints("query")]``."""

    __slots__ = ("names",)

    def __init__(self, *names: str) -> None:
        if not names or not all(isinstance(name, str) and name for name in names):
            raise ValueError("name hints are one or more non-empty names")
        self.names: tuple[str, ...] = tuple(dict.fromkeys(name.casefold() for name in names))


class ValueHints:
    """Words a model may use for allowed values, each with the value it most likely means:
    ``Annotated[Smearing, ValueHints({"cold": "marzari-vanderbilt"})]``."""

    __slots__ = ("hints",)

    def __init__(self, hints: Mapping[str, str]) -> None:
        if not hints or not all(isinstance(k, str) and k and isinstance(v, str) and v for k, v in hints.items()):
            raise ValueError("value hints map non-empty words to non-empty values")
        self.hints: Mapping[str, str] = MappingProxyType({key.casefold(): value for key, value in hints.items()})
