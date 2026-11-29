"""The Value record, the unit marker and the error envelope (plan, M1; hook 7; D10)."""

import copy
import json
import pickle
import re
from typing import Annotated

import pytest
from pydantic import BaseModel, ValidationError

from goldilocks_workbench.contracts import (
    OPERATIONAL_KEY,
    UNIT_KEY,
    ErrorEnvelope,
    EvidenceKind,
    Problem,
    ToolFailure,
    Uncertainty,
    Unit,
    Value,
)
from goldilocks_workbench.contracts.values import CARRIES_UNIT_KEY


def ev(number: float, unit: str = "eV") -> Value:
    return Value(number=number, unit=unit, evidence=EvidenceKind.MLIP)


def test_a_value_keeps_its_number_unit_and_evidence_through_json() -> None:
    value = Value(number=1.12, unit="eV", evidence=EvidenceKind.DFT_UNTESTED_SETTINGS)
    assert Value.model_validate_json(value.model_dump_json()) == value
    assert value.uncertainty is None and value.accuracy_target is None


def test_a_missing_value_has_no_number_and_zero_is_not_missing() -> None:
    missing = Value.missing("eV")
    assert missing.number is None and missing.evidence is EvidenceKind.MISSING
    with pytest.raises(ValidationError, match="a missing value has none"):
        Value(number=0.0, unit="eV", evidence=EvidenceKind.MISSING)
    with pytest.raises(ValidationError, match="has a number unless"):
        Value(number=None, unit="eV", evidence=EvidenceKind.MLIP)


@pytest.mark.parametrize("number", [float("nan"), float("inf"), float("-inf")])
def test_a_value_is_a_finite_number(number: float) -> None:
    with pytest.raises(ValidationError, match="finite"):
        ev(number)


@pytest.mark.parametrize("unit", ["", " eV", "e V", "e\nV", "Å", "x" * 33])
def test_a_unit_is_short_printable_ascii_without_spaces(unit: str) -> None:
    with pytest.raises(ValidationError, match="unit"):
        ev(1.0, unit)
    with pytest.raises(ValueError, match="printable ASCII"):
        Unit(unit)


def test_an_uncertainty_is_in_the_value_s_unit_and_a_missing_value_has_none() -> None:
    meV = Uncertainty(number=5, unit="meV", covers="fit")
    with pytest.raises(ValidationError, match="never converted"):
        Value(number=1.0, unit="eV", evidence=EvidenceKind.MLIP, uncertainty=meV)
    eV = Uncertainty(number=0.1, unit="eV", covers="fit")
    with pytest.raises(ValidationError, match="no uncertainty"):
        Value(number=None, unit="eV", evidence=EvidenceKind.MISSING, uncertainty=eV)
    with pytest.raises(ValidationError, match="greater than or equal to 0"):
        Uncertainty(number=-0.1, unit="eV", covers="fit")


def test_a_value_refuses_unknown_fields_and_an_empty_accuracy_target() -> None:
    with pytest.raises(ValidationError, match="Extra inputs"):
        Value.model_validate({"number": 1.0, "unit": "eV", "evidence": "mlip", "units": "eV"})
    with pytest.raises(ValidationError, match="at least 1 character"):
        Value(number=1.0, unit="eV", evidence=EvidenceKind.MLIP, accuracy_target="")


def test_model_facing_descriptions_name_no_records() -> None:
    text = json.dumps(Value.model_json_schema())
    assert not re.search(r"hook|\bD\d+|plan\b", text)


class _Result(BaseModel):
    # ``cutoff`` stands for a plain number as a tool's argument would hold it; in a tool's result a number in Ry is a
    # Value (owner's decision 15).
    gap: Annotated[Value, Unit("eV")]
    cutoff: Annotated[float, Unit("Ry")]
    previous_gap: Annotated[Value, Unit("eV")] | None = None
    gaps: Annotated[list[Value], Unit("eV")] = []
    pair: Annotated[tuple[Value, Value] | None, Unit("eV")] = None
    by_site: Annotated[dict[str, list[Value]], Unit("eV")] = {}


def test_the_unit_marker_puts_the_unit_in_the_schema() -> None:
    properties = _Result.model_json_schema()["properties"]
    assert properties["cutoff"][UNIT_KEY] == "Ry"
    assert properties["gap"] == {"$ref": "#/$defs/Value", UNIT_KEY: "eV"}
    assert properties["previous_gap"]["anyOf"][0][UNIT_KEY] == "eV"
    assert properties["gaps"][UNIT_KEY] == "eV"


def test_an_operational_unit_is_marked_in_the_schema() -> None:
    class Job(BaseModel):
        wall_time: Annotated[float, Unit("h", operational=True)]
        energy: Annotated[float, Unit("eV")]

    properties = Job.model_json_schema()["properties"]
    assert properties["wall_time"][UNIT_KEY] == "h" and properties["wall_time"][OPERATIONAL_KEY] is True
    assert OPERATIONAL_KEY not in properties["energy"]


def test_values_in_the_declared_unit_pass_alone_and_in_containers() -> None:
    result = _Result(
        gap=ev(1.1), cutoff=60, gaps=[ev(1.0), ev(1.2)], pair=(ev(1.0), ev(2.0)), by_site={"Fe1": [ev(0.1)]}
    )
    assert result.gap.number == 1.1 and len(result.gaps) == 2


@pytest.mark.parametrize(
    "field",
    [
        {"gap": ev(1100, "meV")},
        {"gaps": [ev(1.0), ev(1100, "meV")]},
        {"pair": (ev(1.0), ev(1100, "meV"))},
        {"by_site": {"Fe1": [ev(1100, "meV")]}},
    ],
)
def test_a_value_in_another_unit_is_refused_not_converted(field: dict[str, object]) -> None:
    fields: dict[str, object] = {"gap": ev(1.1), "cutoff": 60} | field
    with pytest.raises(ValidationError, match="expected values in eV, got one in meV"):
        _Result.model_validate(fields)


class _Sets(BaseModel):
    as_set: Annotated[set[Value], Unit("eV")] = set()
    as_frozenset: Annotated[frozenset[Value], Unit("eV")] = frozenset()
    spread: Annotated[Uncertainty | None, Unit("eV")] = None


@pytest.mark.parametrize("field", ["as_set", "as_frozenset"])
def test_a_set_of_values_is_held_to_the_declared_unit(field: str) -> None:
    assert len(getattr(_Sets.model_validate({field: {ev(1.0), ev(1.2)}}), field)) == 2
    with pytest.raises(ValidationError, match="expected values in eV, got one in meV"):
        _Sets.model_validate({field: {ev(1.0), ev(1100, "meV")}})


def test_an_uncertainty_alone_is_held_to_the_declared_unit_like_a_value() -> None:
    assert _Sets(spread=Uncertainty(number=0.1, unit="eV", covers="fit")).spread is not None
    with pytest.raises(ValidationError, match="expected values in eV, got one in meV"):
        _Sets(spread=Uncertainty(number=5, unit="meV", covers="fit"))


def test_records_that_hold_their_own_unit_are_marked_in_the_schema() -> None:
    assert Value.model_json_schema()[CARRIES_UNIT_KEY] is True
    assert Uncertainty.model_json_schema()[CARRIES_UNIT_KEY] is True
    assert CARRIES_UNIT_KEY not in Problem.model_json_schema()


def test_without_a_message_the_envelope_has_exactly_the_shape_s1a_measured() -> None:
    envelope = ErrorEnvelope(
        kind="invalid_arguments",
        retriable=True,
        problems=(Problem(field="kgrid", problem="unknown argument; did you mean grid?"),),
        next_steps="Call dft_set_kpoints again with corrected arguments.",
    )
    assert envelope.to_message() == {
        "error": {
            "kind": "invalid_arguments",
            "retriable": True,
            "problems": [{"field": "kgrid", "problem": "unknown argument; did you mean grid?"}],
            "next_steps": "Call dft_set_kpoints again with corrected arguments.",
        }
    }
    with_message = envelope.model_copy(update={"message": "goldilocks-dft did not answer."})
    assert with_message.to_message()["error"]["message"] == "goldilocks-dft did not answer."


def test_an_envelope_kind_is_an_identifier_and_its_texts_are_not_empty() -> None:
    with pytest.raises(ValidationError, match="should match pattern"):
        ErrorEnvelope(kind="Invalid Arguments", retriable=False, next_steps="n")
    with pytest.raises(ValidationError, match="at least 1 character"):
        ErrorEnvelope(kind="upstream_error", retriable=True, next_steps="")
    with pytest.raises(ValidationError, match="at least 1 character"):
        ErrorEnvelope(kind="upstream_error", retriable=True, next_steps="n", message="")
    with pytest.raises(ValidationError, match="at least 1 character"):
        Problem(field="grid", problem="")


def test_a_tool_failure_carries_its_envelope_and_survives_pickle_and_copy() -> None:
    envelope = ErrorEnvelope(kind="upstream_error", retriable=True, next_steps="Try again.", message="No answer.")
    failure = ToolFailure(envelope)
    assert failure.envelope is envelope and str(failure) == "No answer."
    assert str(ToolFailure(envelope.model_copy(update={"message": None}))) == "upstream_error"
    for clone in (pickle.loads(pickle.dumps(failure)), copy.copy(failure)):
        assert isinstance(clone, ToolFailure) and clone.envelope == envelope
