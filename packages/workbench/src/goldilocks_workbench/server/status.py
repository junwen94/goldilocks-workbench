"""The one status, for the status command, the GUI and the self-check (plan, M2: "notifier and one status"; hook 18:
"one status for the status command, GUI and self-check"; hook 5: "model counters").

``Status`` is what the server answers at ``GET /api/status``; the forms' ``status`` commands (with their ``serve``
commands, A2, M7, M18) print it with ``render``, and the doctor (M5) reads the same object. It holds each role's model,
whether it answers, and its counters since the server started, the store's schema version, and the threads waiting
for a model. Later milestones add their parts (AiiDA's daemon and profile, M5; runs, M7).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from goldilocks_workbench.models.layer import ModelLayer
from goldilocks_workbench.models.settings import Role
from goldilocks_workbench.models.usage import RoleUsage

_STATUS = ConfigDict(extra="forbid", frozen=True)


class RoleStatus(BaseModel):
    model_config = _STATUS
    model: str
    health: Literal["up", "down"]
    since: datetime | None = None
    reason: str | None = None
    usage: RoleUsage


class Status(BaseModel):
    model_config = _STATUS
    form: str
    version: str
    models: dict[str, RoleStatus]
    store_schema_version: int
    waiting_for_model: tuple[str, ...] = ()
    """The threads whose runs wait for a model to come back (D33.4)."""


def collect(form: str, version: str, layer: ModelLayer, store_schema_version: int, waiting: tuple[str, ...]) -> Status:
    down = layer.health.down()
    usage = layer.meter.snapshot()
    models = {}
    for role in Role:
        change = down.get(role.value)
        models[role.value] = RoleStatus(
            model=layer.settings.for_role(role).model,
            health="down" if change else "up",
            since=change.since if change else None,
            reason=change.reason if change else None,
            usage=usage.get(role.value, RoleUsage()),
        )
    return Status(
        form=form,
        version=version,
        models=models,
        store_schema_version=store_schema_version,
        waiting_for_model=tuple(sorted(waiting)),
    )


def render(status: Status) -> str:
    """The status as the status command prints it."""
    lines = [f"{status.form} {status.version}", f"store schema version {status.store_schema_version}"]
    for role, item in status.models.items():
        state = (
            "answering" if item.health == "up" else f"NOT ANSWERING since {item.since:%Y-%m-%d %H:%M} ({item.reason})"
        )
        usage = item.usage
        lines.append(
            f"{role}: {item.model}, {state}; {usage.calls} calls ({usage.retries} retries, {usage.failures} failed), "
            f"{usage.input_tokens} tokens in, {usage.output_tokens} out"
            + (f", {usage.unknown_usage} with no count" if usage.unknown_usage else "")
        )
    if status.waiting_for_model:
        lines.append(f"{len(status.waiting_for_model)} conversation(s) wait for a model")
    return "\n".join(lines)
