"""Side-effect classes: what a tool may change, which decides what a restart does and what needs approval (D10).

D10: "Each tool also declares its side-effect class: run it again, skip it if done, reconcile before resubmitting,
or wait for the user. The catch-up of D17 and D33 acts on that class." And: "The side-effect class decides
approval: read-only tools and computation inside the sandbox need none; HPC submission goes through D25's plan
approval; destructive actions, such as deleting data or cancelling jobs, need the user's approval each time; a tool
with no declared class needs approval." Ada has no plans, so each submission is approved on its card (ada D5.6).
Owner's decision 7: "Local MLIP calculations through aiida-mlip need no approval of their own; they count against
the plan card's caps (jobs, wall time), and going beyond a cap asks, as D25 does for HPC jobs."

D10 names classes both by catch-up and by approval. Claude's design: a tool declares one of the seven classes
below, and ``POLICIES`` maps each to both. Owner's decision 15 (plan): ``writes_local`` needs no approval and covers
only a draft or a file in the task's folder, and a DFT job on the user's own machine (D47) declares
``submits_to_cluster``, so it goes through D25's plan approval.

Design references, re-implemented: MatOS's side-effect classes and replay strategies
(``src/matos/workflows/nodeLifecycle.ts:695-815`` @a50fd76, design only); aiida-agents' declared write access,
whose default lets an undeclared writer through ungated (``src/aiida_agents/plugins/spec.py:67-89`` @28314e7). Here
a tool that declares no class is meant to get the strictest, ``UNDECLARED``. This module only defines the classes;
the registry entry that holds a tool's class applies that default.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final


class SideEffect(StrEnum):
    """What calling a tool may change."""

    READ_ONLY = "read_only"
    """Reads or computes and changes nothing, outside services included (D50)."""
    WRITES_LOCAL = "writes_local"
    """Writes a draft or a file in the task's folder, and nothing else (owner's decision 15). Installing a skill or
    adding a skill source (D5), keeping a skill draft as a custom skill or submitting it (D44), and changing the
    user's memory or settings (D51) are the user's actions, never this class."""
    SANDBOX = "sandbox"
    """Runs code inside the sandbox (D29, D35). The light forms offer none (D35, ada D10)."""
    SUBMITS_LOCAL_MLIP_JOB = "submits_local_mlip_job"
    """Submits an MLIP calculation through aiida-mlip to this machine (owner's decision 7; D43)."""
    SUBMITS_TO_CLUSTER = "submits_to_cluster"
    """Submits a job to a cluster (D25; ada D5). A DFT job on the user's own machine (D47) declares this class
    too (owner's decision 15)."""
    DESTRUCTIVE = "destructive"
    """Deletes data or cancels jobs."""
    UNDECLARED = "undeclared"
    """No class declared; treated as the strictest (D10)."""


class CatchUp(StrEnum):
    """What a restart does with a call that had not finished (D10; D17, D33)."""

    RUN_AGAIN = "run_again"
    SKIP_IF_DONE = "skip_if_done"
    RECONCILE_BEFORE_RESUBMITTING = "reconcile_before_resubmitting"
    WAIT_FOR_USER = "wait_for_user"


class Confirmation(StrEnum):
    """When the user approves a call (D10, D25; ada D5.6)."""

    NONE = "none"
    PLAN_OR_EACH_CALL = "plan_or_each_call"
    """Covered by an approved plan where the form has plans (D25), otherwise approved each call (ada D5.6)."""
    EACH_CALL = "each_call"


@dataclass(frozen=True, slots=True)
class Policy:
    catch_up: CatchUp
    confirmation: Confirmation


POLICIES: Final[Mapping[SideEffect, Policy]] = MappingProxyType(
    {
        SideEffect.READ_ONLY: Policy(CatchUp.RUN_AGAIN, Confirmation.NONE),
        SideEffect.WRITES_LOCAL: Policy(CatchUp.SKIP_IF_DONE, Confirmation.NONE),
        SideEffect.SANDBOX: Policy(CatchUp.SKIP_IF_DONE, Confirmation.NONE),
        SideEffect.SUBMITS_LOCAL_MLIP_JOB: Policy(CatchUp.RECONCILE_BEFORE_RESUBMITTING, Confirmation.NONE),
        SideEffect.SUBMITS_TO_CLUSTER: Policy(CatchUp.RECONCILE_BEFORE_RESUBMITTING, Confirmation.PLAN_OR_EACH_CALL),
        SideEffect.DESTRUCTIVE: Policy(CatchUp.WAIT_FOR_USER, Confirmation.EACH_CALL),
        SideEffect.UNDECLARED: Policy(CatchUp.WAIT_FOR_USER, Confirmation.EACH_CALL),
    }
)


def needs_confirmation(side_effect: SideEffect, *, covered_by_approved_plan: bool = False) -> bool:
    """Whether the class's own rule asks the user to approve this call. ``covered_by_approved_plan``: an approved
    plan covers this step. The caps are checked apart from this, before every submission (D25.3; owner's decision
    7), and a job beyond a cap pauses whatever its class."""
    confirmation = POLICIES[side_effect].confirmation
    if confirmation is Confirmation.PLAN_OR_EACH_CALL:
        return not covered_by_approved_plan
    return confirmation is Confirmation.EACH_CALL
