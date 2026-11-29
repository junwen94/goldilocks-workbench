"""Side-effect classes, their catch-up and their confirmation rule (D10; ada D5.6; owner's decision 7)."""

import pytest

from goldilocks_workbench.registry import POLICIES, CatchUp, Confirmation, Policy, SideEffect, needs_confirmation

TABLE = [
    (SideEffect.READ_ONLY, CatchUp.RUN_AGAIN, Confirmation.NONE),
    (SideEffect.WRITES_LOCAL, CatchUp.SKIP_IF_DONE, Confirmation.NONE),
    (SideEffect.SANDBOX, CatchUp.SKIP_IF_DONE, Confirmation.NONE),
    (SideEffect.SUBMITS_LOCAL_MLIP_JOB, CatchUp.RECONCILE_BEFORE_RESUBMITTING, Confirmation.NONE),
    (SideEffect.SUBMITS_TO_CLUSTER, CatchUp.RECONCILE_BEFORE_RESUBMITTING, Confirmation.PLAN_OR_EACH_CALL),
    (SideEffect.DESTRUCTIVE, CatchUp.WAIT_FOR_USER, Confirmation.EACH_CALL),
    (SideEffect.UNDECLARED, CatchUp.WAIT_FOR_USER, Confirmation.EACH_CALL),
]


@pytest.mark.parametrize(("side_effect", "catch_up", "confirmation"), TABLE)
def test_each_class_has_its_catch_up_and_confirmation(
    side_effect: SideEffect, catch_up: CatchUp, confirmation: Confirmation
) -> None:
    assert POLICIES[side_effect] == Policy(catch_up, confirmation)
    assert len(POLICIES) == len(TABLE) == len(SideEffect)


def test_an_undeclared_tool_is_treated_as_the_strictest() -> None:
    assert POLICIES[SideEffect.UNDECLARED] == POLICIES[SideEffect.DESTRUCTIVE]
    assert needs_confirmation(SideEffect.UNDECLARED, covered_by_approved_plan=True)


@pytest.mark.parametrize(
    "side_effect",
    [SideEffect.READ_ONLY, SideEffect.WRITES_LOCAL, SideEffect.SANDBOX, SideEffect.SUBMITS_LOCAL_MLIP_JOB],
)
def test_reading_local_changes_sandboxed_code_and_local_mlip_jobs_ask_for_no_approval(side_effect: SideEffect) -> None:
    assert not needs_confirmation(side_effect)


def test_a_cluster_submission_is_approved_by_a_plan_or_else_each_call() -> None:
    assert needs_confirmation(SideEffect.SUBMITS_TO_CLUSTER)
    assert not needs_confirmation(SideEffect.SUBMITS_TO_CLUSTER, covered_by_approved_plan=True)


def test_a_destructive_call_is_approved_each_time_even_inside_a_plan() -> None:
    assert needs_confirmation(SideEffect.DESTRUCTIVE, covered_by_approved_plan=True)
