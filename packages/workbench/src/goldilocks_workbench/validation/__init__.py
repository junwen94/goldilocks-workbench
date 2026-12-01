"""What the tool contract checks on its way in and on its way out (plan, M1; D10): a call's arguments
(``validation.arguments``) and the size of what the model gets back (``validation.caps``). The registry checks a tool's
examples and cap with them when the tool is registered, and the dispatch path checks every call with them; both sit
above this subpackage (``changes/2026-11-30-layering/plan.md``, decision 1)."""

from goldilocks_workbench.validation.arguments import (
    NAME_CUTOFF,
    ArgumentsRefused,
    check_arguments,
    hint_problems,
    refusal,
)
from goldilocks_workbench.validation.caps import (
    MINIMUM_CAP,
    Capped,
    cap_error,
    cap_result,
    envelope_content,
    result_content,
)

__all__ = [
    "MINIMUM_CAP",
    "NAME_CUTOFF",
    "ArgumentsRefused",
    "Capped",
    "cap_error",
    "cap_result",
    "check_arguments",
    "envelope_content",
    "hint_problems",
    "refusal",
    "result_content",
]
