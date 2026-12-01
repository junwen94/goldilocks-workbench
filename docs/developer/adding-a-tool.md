# Adding a tool or a tool module

A tool is Python: a function with a Pydantic input model and a return model, registered as an entry in a tool
module (spec D10). A module is a group of tools such as Find in Databases. The registry is data: the catalogue the
model sees, each form's profile, the dispatch path and the checks are all generated from it (plan, M1).

## Start from the template

```
uv run python tools/new_module.py PACKAGE NAME "Title" [--forms chat,agent,ada]
```

`PACKAGE` is `workbench` (the shared package, which every form can offer), `agent` or `ada`. The command writes the
module folder with one read-only template tool, a test that runs the module's examples through the offline gate, and
one entry in the package's `MODULES` list, then runs the module's examples offline. Nothing else changes: no
dispatcher, no form, no test of the checks (D6, D10). It refuses a name of more than 28 characters or already used
where any package keeps its modules, and a title that is not one printable line of at most 60 characters.

| Package | The module goes in | Its list |
|---|---|---|
| `workbench` | `packages/workbench/src/goldilocks_workbench/modules/NAME/` | `goldilocks_workbench/modules/__init__.py` |
| `agent` | `packages/agent/src/goldilocks_agent/NAME/` | `goldilocks_agent/modules.py` |
| `ada` | `packages/ada/src/goldilocks_ada/NAME/` | `goldilocks_ada/modules.py` |

## What a tool must have

The registry refuses an entry that lacks any of these, and lists every problem at once (`registry/spec.py`):

- an ID `module:name` (hook 14), a version `MAJOR.MINOR.PATCH`, and a summary of one line: the summary is its line
  in the catalogue, held to 40 tokens (budgets.toml);
- an input model that refuses unknown keys (`extra="forbid"`), on every object inside it; a choice between objects is
  a discriminated union with a label field (owner's decision 18);
- a unit on every number, in the input and in the result: `Annotated[float, Unit("Ry")]`, and
  `Unit(DIMENSIONLESS)` for counts, indices and ratios. In a result, a number whose unit is not `1` is a `Value`,
  which carries its evidence kind (hook 7), unless it is about running the work, such as a wall time
  (`Unit("s", operational=True)`, owner's decision 16);
- a result that is a JSON object with declared fields, keeping no undeclared ones (no `extra="allow"`);
- at least one example that ends in a result, whose arguments pass the same check as a live call;
- a side-effect class (`SideEffect`). Without one, a tool is `undeclared`: the user approves each call, and the
  module needs stand-ins (below).

A tool never calls an LLM (D11, AGENTS.md rule 3). `tools/checks/registry_sync.py` fails a tool whose code imports
the model layer (litellm, LangChain chat models and agent builders, provider clients, `goldilocks_workbench.models`):
it reads every file in the tool's module folder and follows first-party imports to the end, with the `__init__.py` of
every package above each, which importing it runs; a third-party package is judged by its name only.

A tool module in the shared package lives under `modules/`, and of the shared package it may import only `contracts`,
`registry`, `pauses` (to ask the user at a card: `pause` with `CHOOSE`, or a kind of the module's own), `dft_client`
and `post_analysis`: the row of `modules` in the table of `tools/checks/import_boundary.py` (AGENTS.md, rule 11). A
tool module of another package takes only the names in a subpackage's `__all__`, such as
`from goldilocks_workbench.pauses import pause`. A new need is one more edge in that table, in the same PR.

## Examples, and the offline gate

`tools/checks/examples_offline.py` runs every example the way a model would call the tool, through the dispatch path
in a LangGraph tool node, on the synchronous and the asynchronous path (D10). Each run has a scratch folder of its own
as working directory, `HOME`, temporary folder and cache locations, with the module's stand-ins set up inside it; the
network (loopback included) and starting programs are blocked; a change to the repository's files fails the gate, on
a tree already changed too (it compares the content of every path `git status` lists); and a failure names what the
gate blocked. An example:

- ends in a result, unless it names the error kind it expects (`Example(error="over_limit")`), such as a form's limit
  refusing it, or `"invalid_arguments"` for arguments the check must refuse. The dispatch path's own failures
  (`tool_error`, `invalid_result`, `unavailable`, ...) mean the tool is broken, and no example may expect them;
- answers the tool's pauses, in order (`Example(answers=(...))`);
- runs under a form's limits when it names the form (`Example(form=Form.CHAT)`).

Run one module's examples with `uv run python tools/checks/examples_offline.py --module NAME`.

**Stand-ins.** A tool that reaches a service, AiiDA or an MLIP runs on the module's stand-ins in the gate: give the
module `offline=`, a function returning a context manager that puts them in place. They work in process, as fakes of
the module's clients or recorded responses, since the network is blocked. If they provide programs, such as a fake
`sbatch` first on `PATH`, the context manager yields `StandIns(programs=(path, ...))` and only those may start. A
module with a tool that submits, deletes, runs a script or has no declared class cannot be registered without them.

## Forms and limits

A module names the forms that offer it (`forms=`). A tool may be offered by fewer (`ToolSpec(forms=...)`), such as a
bundle download in chat only. Chat and Ada import every module of goldilocks-workbench and Ada every module of
goldilocks-ada, so a module there holds no sandbox or local-MLIP tool, whichever forms it names: those go in
goldilocks-agent (AGENTS.md rule 4).
A module sets limits for a form (`limits={Form.CHAT: {"max_atoms": 500}}`, JSON values); each call receives its
form's limits in `ToolContext.limits`, and the tool holds to them itself, refusing with a typed error that names the
limit (ada D6; plan, M3): it returns an `ErrorEnvelope`, or raises `ToolFailure(envelope)`, whose kind an example can
expect.

## Before the PR

Run `bash tools/check.sh` and paste its output (AGENTS.md). The module's own test, registry sync, the offline gate and
the budgets check (every form's catalogue, every tool's interface) all run there.
