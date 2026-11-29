"""Values with their unit and evidence (plan, M1; hook 7), and the marker that declares a field's unit (D10).

Every number a tool returns carries its unit (D10). In a result, a number whose unit is not ``DIMENSIONLESS`` is a
``Value`` with its evidence (plan, owner's decision 15). Plain numbers are left to counts, indices and ratios, whose
unit is ``DIMENSIONLESS``, to operational quantities such as a job's wall time, whose ``Unit`` says so (owner's
decision 16), and to a tool's arguments. A field declares its unit with ``Unit``, which puts it in the
JSON schema that the model and the plan checks read. A field that holds ``Value`` or ``Uncertainty`` records, alone
or in a list, tuple, set or dict, declares the unit they must be in, and a record in any other unit is refused:
nothing converts between units (D10). Units are compared as exact strings. A symbol is 1 to 32 printable ASCII
characters with no spaces; nothing else about its spelling is checked, so ``eV`` and ``ev`` are two units, and a
value in one is refused where the other is declared.

A missing value is a ``Value`` whose evidence is ``missing`` and whose number is None, never zero (plan, M1).

The docstrings of the models and of the enum below become descriptions in the schemas the model reads, so they
name no records; the records are cited in comments.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Final

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    GetCoreSchemaHandler,
    GetJsonSchemaHandler,
    model_validator,
)
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import core_schema

DIMENSIONLESS: Final = "1"
UNIT_KEY: Final = "x-unit"
"""The JSON-schema key that holds a field's unit."""
CARRIES_UNIT_KEY: Final = "x-carries-unit"
"""The JSON-schema key that marks a record holding its own unit, such as ``Value``."""
OPERATIONAL_KEY: Final = "x-operational"
"""The JSON-schema key that marks a quantity about running the work, not about the material (``Unit``)."""
UNIT_PATTERN: Final = r"[!-~]{1,32}"
"""A unit symbol: 1 to 32 printable ASCII characters, no spaces."""

UnitSymbol = Annotated[str, Field(pattern=f"^{UNIT_PATTERN}$")]


# Hook 7: DFT with or without convergence-tested settings, MLIP, database, measured, literature or missing.
class EvidenceKind(StrEnum):
    """Where a value comes from."""

    DFT_TESTED_SETTINGS = "dft_tested_settings"
    DFT_UNTESTED_SETTINGS = "dft_untested_settings"
    MLIP = "mlip"
    DATABASE = "database"
    MEASURED = "measured"
    LITERATURE = "literature"
    MISSING = "missing"


# Hook 7: "an optional uncertainty that says what it covers", left empty in the first version.
class Uncertainty(BaseModel):
    """How uncertain a value is, in the value's unit, and what that covers."""

    model_config = ConfigDict(extra="forbid", frozen=True, json_schema_extra={CARRIES_UNIT_KEY: True})

    number: FiniteFloat = Field(ge=0)
    unit: UnitSymbol
    covers: str = Field(min_length=1, description="What the uncertainty covers.")


# Hook 7: one value record with an evidence kind, an empty uncertainty and goldilocks-dft's accuracy target.
class Value(BaseModel):
    """A number with its unit and where it comes from. A missing value has no number, never zero."""

    model_config = ConfigDict(extra="forbid", frozen=True, json_schema_extra={CARRIES_UNIT_KEY: True})

    number: FiniteFloat | None = Field(description="None only when the evidence is 'missing'.")
    unit: UnitSymbol
    evidence: EvidenceKind
    uncertainty: Uncertainty | None = None
    accuracy_target: str | None = Field(
        default=None,
        min_length=1,
        description="The name of goldilocks-dft's accuracy target the value was computed for, when it has one.",
    )

    @model_validator(mode="after")
    def _missing_has_no_number(self) -> Value:
        if (self.number is None) != (self.evidence is EvidenceKind.MISSING):
            raise ValueError("a value has a number unless its evidence is 'missing', and a missing value has none")
        if self.uncertainty is not None:
            if self.number is None:
                raise ValueError("a missing value has no uncertainty")
            if self.uncertainty.unit != self.unit:
                raise ValueError(
                    f"the uncertainty is in {self.uncertainty.unit} and the value in {self.unit}; "
                    "units are never converted"
                )
        return self

    @classmethod
    def missing(cls, unit: str) -> Value:
        """A value that is not there, in the unit it would have."""
        return cls(number=None, unit=unit, evidence=EvidenceKind.MISSING)


def _units_of(item: object) -> list[str]:
    """The units of the records that hold their own unit (``Value``, ``Uncertainty``) in an item: the item itself, or
    those in a list, tuple, set or dict of them. A Value's uncertainty is already in the Value's unit."""
    if isinstance(item, Value | Uncertainty):
        return [item.unit]
    if isinstance(item, list | tuple | set | frozenset):
        return [unit for element in item for unit in _units_of(element)]
    if isinstance(item, Mapping):
        return [unit for element in item.values() for unit in _units_of(element)]
    return []


@dataclass(frozen=True, slots=True)
class Unit:
    """Declares a field's unit: ``Annotated[Value, Unit("eV")]`` in a result, ``Annotated[float, Unit("Ry")]`` in a
    tool's arguments, ``Annotated[int, Unit(DIMENSIONLESS)]`` for a count, an index or a ratio anywhere.

    ``operational=True`` marks a quantity about running the work rather than about the material, such as a job's wall
    time, core-hours or memory: a result may hold it as a plain number with its unit, since no evidence kind fits it
    (plan, owner's decision 16, on Claude's reason)."""

    symbol: str
    operational: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.symbol, str) or not re.fullmatch(UNIT_PATTERN, self.symbol):
            raise ValueError(f"a unit is 1 to 32 printable ASCII characters with no spaces, got {self.symbol!r}")

    def __get_pydantic_core_schema__(self, source: Any, handler: GetCoreSchemaHandler) -> core_schema.CoreSchema:
        symbol = self.symbol

        def same_unit(item: object) -> object:
            others = sorted({unit for unit in _units_of(item) if unit != symbol})
            if others:
                raise ValueError(f"expected values in {symbol}, got one in {', '.join(others)}")
            return item

        return core_schema.no_info_after_validator_function(same_unit, handler(source))

    def __get_pydantic_json_schema__(
        self, schema: core_schema.CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        marks: dict[str, Any] = {UNIT_KEY: self.symbol}
        if self.operational:
            marks[OPERATIONAL_KEY] = True
        return {**handler(schema), **marks}
