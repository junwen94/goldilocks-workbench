"""Arguments checked before a tool runs: a test per validation rule (plan, M1; D10), on spike S1a's broken calls."""

import copy
import pickle
from enum import StrEnum
from typing import Annotated, Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from goldilocks_workbench.contracts import DIMENSIONLESS, Unit
from goldilocks_workbench.contracts.hints import NameHints, ValueHints
from goldilocks_workbench.dispatch import ArgumentsRefused, check_arguments, refusal
from goldilocks_workbench.dispatch.arguments import hint_problems

FORBID = ConfigDict(extra="forbid")
COLD = (
    "'cold' is not one of gaussian, methfessel-paxton, marzari-vanderbilt, fermi-dirac; "
    "did you mean marzari-vanderbilt?"
)


class SetKpoints(BaseModel):
    model_config = FORBID
    grid: Annotated[list[int], Unit(DIMENSIONLESS), Field(min_length=3, max_length=3)]


class SetCutoff(BaseModel):
    model_config = FORBID
    ecutwfc_ry: Annotated[float, Unit("Ry")]


class Kind(StrEnum):
    GAUSSIAN = "gaussian"
    METHFESSEL_PAXTON = "methfessel-paxton"
    MARZARI_VANDERBILT = "marzari-vanderbilt"
    FERMI_DIRAC = "fermi-dirac"


COLD_HINT = ValueHints({"cold": "marzari-vanderbilt"})


class SetSmearing(BaseModel):
    model_config = FORBID
    kind: Annotated[Kind, COLD_HINT]
    degauss_ry: Annotated[float, Unit("Ry")]


class SearchStructures(BaseModel):
    model_config = FORBID
    formula: Annotated[str, NameHints("query")]


def problems(model: type[BaseModel], arguments: object) -> list[tuple[str, str]]:
    with pytest.raises(ArgumentsRefused) as refused:
        check_arguments(model, arguments)
    return [(p.field, p.problem) for p in refused.value.problems]


# Spike S1a's ten broken calls (spikes/S1/s1_mechanics.py, REWRITE_CASES): S1a's words, in S1a's order

S1A_CASES = [
    ("r01", SetKpoints, {"grid": "6x6x6"}, [("grid", "expected an array of 3 integers, got a string")]),
    (
        "r02",
        SetKpoints,
        {"kgrid": [6, 6, 6]},
        [("kgrid", "unknown argument; did you mean grid?"), ("grid", "required argument missing")],
    ),
    (
        "r03",
        SetCutoff,
        {"ecutwfc": 60},
        [("ecutwfc", "unknown argument; did you mean ecutwfc_ry?"), ("ecutwfc_ry", "required argument missing")],
    ),
    ("r04", SetCutoff, {"ecutwfc_ry": "60 Ry"}, [("ecutwfc_ry", "expected a number in Ry, got a string")]),
    ("r05", SetSmearing, {"kind": "cold", "degauss_ry": 0.02}, [("kind", COLD)]),
    ("r06", SetSmearing, {"kind": "gaussian"}, [("degauss_ry", "required argument missing")]),
    ("r07", SearchStructures, {"formula": ["GaAs"]}, [("formula", "expected a string, got an array")]),
    (
        "r08",
        SearchStructures,
        {"query": "GaAs"},
        [("query", "unknown argument; did you mean formula?"), ("formula", "required argument missing")],
    ),
    ("r09", SetKpoints, {"grid": [4, 4]}, [("grid", "expected 3 integers, got 2")]),
    ("r10", SetCutoff, {"ecutwfc_ry": 45, "units": "Ry"}, [("units", "unknown argument")]),
]


@pytest.mark.parametrize(("case", "model", "arguments", "expected"), S1A_CASES, ids=[c[0] for c in S1A_CASES])
def test_s1a_broken_calls_are_refused_in_s1a_s_words_and_order(
    case: str, model: type[BaseModel], arguments: dict[str, Any], expected: list[tuple[str, str]]
) -> None:
    assert problems(model, arguments) == expected


@pytest.mark.parametrize(
    ("model", "arguments"),
    [
        (SetKpoints, {"grid": [6, 6, 6]}),
        (SetCutoff, {"ecutwfc_ry": 60.0}),
        (SetSmearing, {"kind": "marzari-vanderbilt", "degauss_ry": 0.02}),
        (SearchStructures, {"formula": "GaAs"}),
    ],
)
def test_s1a_corrected_calls_pass(model: type[BaseModel], arguments: dict[str, Any]) -> None:
    assert check_arguments(model, arguments).model_dump(mode="json") == arguments


class OptionalFields(BaseModel):
    model_config = FORBID
    kind: Annotated[Kind, COLD_HINT] | None = None
    other: Annotated[Kind | None, COLD_HINT] = None
    grid: Annotated[list[int], Unit(DIMENSIONLESS), Field(min_length=3, max_length=3)] | None = None


def test_s1a_s_words_hold_for_optional_fields() -> None:
    assert problems(OptionalFields, {"kind": "cold", "other": "cold", "grid": [4, 4]}) == [
        ("kind", COLD),
        ("other", COLD),
        ("grid", "expected 3 integers, got 2"),
    ]


# JSON-type conversion only (plan, M1; D10)


class Mixed(BaseModel):
    model_config = FORBID
    energy: Annotated[float, Unit("eV")] = 0.0
    steps: Annotated[int, Unit(DIMENSIONLESS)] = 1
    relax: bool = False
    label: str = ""
    maybe: Annotated[float, Unit("eV")] | None = None
    either: Annotated[int, Unit(DIMENSIONLESS)] | str = 0
    series: list[Annotated[float, Unit("eV")]] | str = ""
    anything: JsonValue = None


@pytest.mark.parametrize(
    ("arguments", "field", "expected"),
    [
        ({"energy": "1.5"}, "energy", 1.5),
        ({"energy": "-2e-3"}, "energy", -0.002),
        ({"energy": 2}, "energy", 2.0),
        ({"steps": "6"}, "steps", 6),
        ({"steps": 6.0}, "steps", 6),
        ({"relax": "true"}, "relax", True),
        ({"relax": "False"}, "relax", False),
        ({"either": "366"}, "either", "366"),
        ({"maybe": "1.5"}, "maybe", 1.5),
        ({"maybe": None}, "maybe", None),
    ],
)
def test_only_json_types_are_converted(arguments: dict[str, Any], field: str, expected: object) -> None:
    assert getattr(check_arguments(Mixed, arguments), field) == expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"energy": "1.5 eV"}, ("energy", "expected a number in eV, got a string")),
        ({"energy": " 1.5"}, ("energy", "expected a number in eV, got a string")),
        ({"energy": "60.\uff15"}, ("energy", "expected a number in eV, got a string")),
        ({"energy": "9" * 5000}, ("energy", "expected a number in eV, got a string")),
        ({"energy": True}, ("energy", "expected a number in eV, got true or false")),
        ({"steps": 6.5}, ("steps", "expected an integer, got a number")),
        ({"relax": "yes"}, ("relax", "expected true or false, got a string")),
        ({"relax": 1}, ("relax", "expected true or false, got a number")),
        ({"label": 5}, ("label", "expected a string, got a number")),
        ({"label": None}, ("label", "expected a string, got null")),
        ({"maybe": "1.5 eV"}, ("maybe", "expected a number in eV or null, got a string")),
        ({"either": [1]}, ("either", "expected an integer or a string, got an array")),
    ],
)
def test_units_words_formats_unions_and_nulls_are_not_converted(
    arguments: dict[str, Any], expected: tuple[str, str]
) -> None:
    assert problems(Mixed, arguments) == [expected]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"energy": "1e400"}, ("energy", "expected a finite number in eV, got one that is not")),
        ({"energy": float("nan")}, ("energy", "expected a finite number, got one that is not")),
        ({"energy": int("9" * 400)}, ("energy", "expected a finite number in eV, got one too large")),
        ({"either": float("inf")}, ("either", "expected a finite number, got one that is not")),
        ({"series": [1.0, float("nan")]}, ("series[1]", "expected a finite number, got one that is not")),
        ({"anything": {"a": [float("-inf")]}}, ("anything.a[0]", "expected a finite number, got one that is not")),
    ],
)
def test_a_number_that_is_not_finite_is_refused_by_name_with_the_other_problems(
    arguments: dict[str, Any], expected: tuple[str, str]
) -> None:
    assert problems(Mixed, arguments | {"labl": "x"}) == [("labl", "unknown argument; did you mean label?"), expected]


# Nested arguments, unions, hints, and what is not an argument object


class Smearing(BaseModel):
    model_config = FORBID
    kind: Annotated[Kind, COLD_HINT] = Kind.GAUSSIAN
    degauss_ry: Annotated[float, Unit("Ry")] = 0.01


class Settings(BaseModel):
    model_config = FORBID
    smearing: Smearing
    kpoints: Annotated[list[list[int]], Unit(DIMENSIONLESS)] = []
    fallback: Smearing | None = None


def test_nested_arguments_are_named_by_their_path_and_converted_too() -> None:
    settings = check_arguments(Settings, {"smearing": {"degauss_ry": "0.02"}, "fallback": {"degauss_ry": "0.03"}})
    assert isinstance(settings, Settings) and settings.smearing.degauss_ry == 0.02
    assert settings.fallback is not None and settings.fallback.degauss_ry == 0.03
    found = problems(Settings, {"smearing": {"knd": "cold", "kind": "cold"}, "kpoints": [[1, 2], ["x"]]})
    assert found == [
        ("smearing.knd", "unknown argument; did you mean kind?"),
        ("smearing.kind", COLD),
        ("kpoints[1][0]", "expected an integer, got a string"),
    ]
    assert problems(Settings, {"smearing": "cold"}) == [("smearing", "expected an object, got a string")]


class Cat(BaseModel):
    model_config = FORBID
    kind: Literal["cat"]
    weight: Annotated[float, Unit("kg")]


class Dog(BaseModel):
    model_config = FORBID
    kind: Literal["dog"]
    bark: bool = True


class Pets(BaseModel):
    model_config = FORBID
    pet: Annotated[Cat | Dog, Field(discriminator="kind")]
    either: Cat | Dog | None = None


def test_a_union_is_named_by_the_argument_path_never_by_pydantic_s_branch_tags() -> None:
    assert problems(Pets, {"pet": {"kind": "cat", "weight": "4 kg"}}) == [
        ("pet.weight", "expected a number in kg, got a string")
    ]
    assert problems(Pets, {"pet": {"kind": "cat", "weight": 4}, "either": {"kind": "fox"}}) == [
        ("either", "expected an object or null, got an object")
    ]


# Labelled unions (owner's decision 18): the label names the branch, which is then checked and converted as any object


class Supercell(BaseModel):
    model_config = FORBID
    op: Annotated[Literal["supercell"], ValueHints({"repeat": "supercell"})]
    repeat: Annotated[list[int], Unit(DIMENSIONLESS), Field(min_length=3, max_length=3)]
    kind: Annotated[Kind, COLD_HINT] = Kind.GAUSSIAN
    label: Annotated[str, NameHints("title")] = ""


class Strain(BaseModel):
    model_config = FORBID
    op: Literal["strain"]
    percent: Annotated[float, Unit("%")]


Operation = Annotated[Supercell | Strain, Field(discriminator="op")]
STRAIN = {"op": "strain", "percent": 1.0}


class Build(BaseModel):
    model_config = FORBID
    operation: Operation
    steps: list[Operation] = []
    then: Operation | None = None


def test_names_and_hints_inside_a_labelled_branch_get_did_you_mean() -> None:
    assert problems(Build, {"operation": {"op": "supercell", "Repeat": [2, 2, 2]}}) == [
        ("operation.Repeat", "unknown argument; did you mean repeat?"),
        ("operation.repeat", "required argument missing"),
    ]
    assert problems(Build, {"operation": {"op": "supercell", "repeat": [2, 2, 2], "title": "x", "kind": "cold"}}) == [
        ("operation.title", "unknown argument; did you mean label?"),
        ("operation.kind", COLD),
    ]
    assert problems(Build, {"operation": STRAIN, "steps": [STRAIN, {"op": "supercell", "repat": [1, 1, 1]}]}) == [
        ("steps[1].repat", "unknown argument; did you mean repeat?"),
        ("steps[1].repeat", "required argument missing"),
    ]


def test_a_labelled_branch_is_converted_as_the_branch_its_label_names() -> None:
    built = check_arguments(Build, {"operation": {"op": "strain", "percent": "1.5"}, "then": STRAIN | {"percent": 2}})
    assert built.model_dump(mode="json")["operation"] == {"op": "strain", "percent": 1.5}
    steps = check_arguments(Build, {"operation": STRAIN, "steps": [{"op": "supercell", "repeat": ["2", 2.0, 2]}]})
    assert steps.model_dump(mode="json")["steps"][0]["repeat"] == [2, 2, 2]
    assert problems(Build, {"operation": {"op": "strain", "percent": "1.5 %"}}) == [
        ("operation.percent", "expected a number in %, got a string")
    ]


def test_a_wrong_or_missing_label_is_named_with_the_labels_allowed() -> None:
    assert problems(Build, {"operation": {"op": "supercel", "repeat": ["2", 2, 2]}}) == [
        ("operation.op", "'supercel' is not one of strain, supercell; did you mean supercell?")
    ]
    assert problems(Build, {"operation": {"op": "repeat"}}) == [
        ("operation.op", "'repeat' is not one of strain, supercell; did you mean supercell?")
    ]
    assert problems(Build, {"operation": {"percent": 1.5}}) == [("operation.op", "required argument missing")]
    assert problems(Build, {"operation": STRAIN, "then": {"op": "stain"}}) == [
        ("then.op", "'stain' is not one of strain, supercell; did you mean strain?")
    ]
    assert problems(Build, {"operation": {"op": 3}}) == [
        ("operation.op", "expected one of strain, supercell, got a number")
    ]
    assert problems(Build, {"operation": "strain"}) == [("operation", "expected an object, got a string")]


class Site(BaseModel):
    model_config = FORBID
    species: Annotated[str, NameHints("element")]
    kinds: Annotated[list[Kind], COLD_HINT] = []


class Structure(BaseModel):
    model_config = FORBID
    by_name: dict[str, Site] = {}
    sites: list[Site] = []
    listed: list[Annotated[Kind, COLD_HINT]] = []
    label: Annotated[str, NameHints("title")] | None = None


def test_hints_reach_listed_values_dict_entries_and_optional_fields() -> None:
    assert problems(Structure, {"by_name": {"Fe1": {"element": "Fe"}}}) == [
        ("by_name.Fe1.element", "unknown argument; did you mean species?"),
        ("by_name.Fe1.species", "required argument missing"),
    ]
    assert problems(Structure, {"listed": ["cold"], "sites": [{"species": "Fe", "kinds": ["cold"]}]}) == [
        ("sites[0].kinds[0]", COLD),
        ("listed[0]", COLD),
    ]
    assert problems(Structure, {"title": "x"}) == [("title", "unknown argument; did you mean label?")]


def test_hints_match_a_name_or_a_value_in_any_case() -> None:
    assert problems(SearchStructures, {"Query": "GaAs"})[0] == ("Query", "unknown argument; did you mean formula?")
    assert problems(SetSmearing, {"kind": "Cold", "degauss_ry": 0.02}) == [("kind", COLD.replace("'cold'", "'Cold'"))]


def test_a_name_differing_only_in_case_or_separators_is_suggested_never_used() -> None:
    assert problems(SetCutoff, {"ECUTWFC_RY": 60})[0] == ("ECUTWFC_RY", "unknown argument; did you mean ecutwfc_ry?")
    assert problems(SetCutoff, {"ecutwfcRy": 60})[0] == ("ecutwfcRy", "unknown argument; did you mean ecutwfc_ry?")


class Aliased(BaseModel):
    model_config = FORBID
    ecut: Annotated[float, Unit("Ry"), NameHints("cutoff")] = Field(alias="ecutwfc_ry")


def test_names_are_suggested_as_the_schema_shows_them_by_alias() -> None:
    assert problems(Aliased, {"ECUTWFC_RY": 60}) == [
        ("ECUTWFC_RY", "unknown argument; did you mean ecutwfc_ry?"),
        ("ecutwfc_ry", "required argument missing"),
    ]
    assert problems(Aliased, {"cutoff": 60})[0] == ("cutoff", "unknown argument; did you mean ecutwfc_ry?")
    assert problems(Aliased, {"ecut": 60})[0] == ("ecut", "unknown argument")
    assert check_arguments(Aliased, {"ecutwfc_ry": "60"}).model_dump() == {"ecut": 60.0}


def test_a_name_below_the_cutoff_gets_no_suggestion() -> None:
    assert problems(SearchStructures, {"formal": "GaAs"})[0] == ("formal", "unknown argument")


def test_an_enum_given_something_else_says_what_it_got() -> None:
    assert problems(SetSmearing, {"kind": ["gaussian"], "degauss_ry": 0.01}) == [
        ("kind", "expected one of gaussian, methfessel-paxton, marzari-vanderbilt, fermi-dirac, got an array")
    ]


@pytest.mark.parametrize(("arguments", "kind"), [([1, 2], "an array"), ("grid=6", "a string"), (None, "null")])
def test_arguments_that_are_not_an_object_are_refused(arguments: object, kind: str) -> None:
    assert problems(SetKpoints, arguments) == [("", f"expected an object of arguments, got {kind}")]


class Codes(BaseModel):
    model_config = FORBID
    counts: dict[Annotated[str, StringConstraints(pattern=r"^\p{Lu}\p{Ll}?$")], Annotated[int, Unit(DIMENSIONLESS)]]


def test_a_key_pattern_is_never_run_in_python_and_the_values_under_it_are_converted() -> None:
    assert check_arguments(Codes, {"counts": {"Ga": "1"}}).model_dump() == {"counts": {"Ga": 1}}
    assert problems(Codes, {"counts": {"ga": 1}}) == [
        ("counts.ga", r"not a valid key: string should match pattern '^\p{Lu}\p{Ll}?$'")
    ]


class Tree(BaseModel):
    model_config = FORBID
    children: list["Tree"] = []


@pytest.mark.parametrize("depth", [200, 3000], ids=["past pydantic's parser", "past Python's recursion"])
def test_arguments_nested_too_deeply_are_refused_not_raised(depth: int) -> None:
    deep: dict[str, Any] = {}
    for _ in range(depth):
        deep = {"children": [deep]}
    assert problems(Tree, deep) == [("", "the arguments are nested too deeply")]


# The envelope, and what stays out of the model's view


def test_a_refusal_has_exactly_s1a_s_envelope() -> None:
    with pytest.raises(ArgumentsRefused) as refused:
        check_arguments(SetKpoints, {"kgrid": [6, 6, 6]})
    assert refusal("dft_set_kpoints", refused.value.problems).to_message() == {
        "error": {
            "kind": "invalid_arguments",
            "retriable": True,
            "problems": [
                {"field": "kgrid", "problem": "unknown argument; did you mean grid?"},
                {"field": "grid", "problem": "required argument missing"},
            ],
            "next_steps": "Call dft_set_kpoints again with corrected arguments.",
        }
    }


def test_a_refusal_survives_pickle_and_copy() -> None:
    with pytest.raises(ArgumentsRefused) as refused:
        check_arguments(SetKpoints, {})
    for clone in (pickle.loads(pickle.dumps(refused.value)), copy.copy(refused.value)):
        assert clone.problems == refused.value.problems


def test_hints_never_reach_the_schema_the_model_sees() -> None:
    text = str(SetSmearing.model_json_schema()) + str(SearchStructures.model_json_schema())
    assert "cold" not in text and "query" not in text


# The registry's check of hints


def test_a_hint_that_can_never_fire_is_found() -> None:
    class Bad(BaseModel):
        model_config = FORBID
        kind: Annotated[Kind, ValueHints({"cold": "marzari"})]
        label: Annotated[str, ValueHints({"x": "y"})] = ""
        formula: Annotated[str, NameHints("label")] = ""

    assert hint_problems(Bad) == [
        "kind: the value hint names 'marzari', which is not an allowed value here",
        "label: the value hint names 'y', which is not an allowed value here",
        "formula: the name hint 'label' is another field",
    ]
    assert hint_problems(Structure) == [] and hint_problems(SetSmearing) == [] and hint_problems(Build) == []


def test_a_name_hint_that_another_field_or_hint_takes_in_any_case_is_found() -> None:
    class Clash(BaseModel):
        model_config = FORBID
        formula: Annotated[str, NameHints("Query", "Label")] = ""
        label: str = ""
        search: Annotated[str, NameHints("QUERY")] = ""

    assert hint_problems(Clash) == [
        "formula: the name hint 'label' is another field",
        "search: the name hint 'query' is already a hint of another field",
    ]
