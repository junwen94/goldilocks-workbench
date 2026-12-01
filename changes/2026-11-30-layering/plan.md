# Plan: Layers inside goldilocks-workbench, checked (layering)

From: `intent.md` (same folder). Size: medium (v4-process D8). Status: accepted by the owner in plan mode on 2026-12-01
(v4-process D5, gate 3). Committed as the first commit of its PR; it may change until that PR merges (v4-process D4).

References: a bare "D*n*" is a decision of `changes/2026-11-25-workbench/spec.md`, "ada D*n*" one of
`changes/2026-11-26-ada/spec.md`; "M*n*", "owner's decision *n*" and the carry-over list are the workbench plan's
(`changes/2026-11-25-workbench/plan.md`), "A*n*" the ada plan's; "decision *n*" alone is one of this plan's. "The
shared package" is `packages/workbench/src/goldilocks_workbench`. A **unit** of it is the first part of a file's path
under that folder: a folder that is not hidden and not `__pycache__`, with or without `__init__.py` (`registry`), a
top-level Python file (`budgets`), or the package's own `__init__.py`. Other files, such as `budgets.toml`, are not
units.

## Context

The intent asks for no import cycle between the shared package's subpackages, a table of the imports each may make
that `bash tools/check.sh` enforces, forms that import from each subpackage's `__init__.py` only, and a table that
also places the subpackages still to come. Decisions 1 and 3 to 6 answer its five open questions.

While planning, on 2026-11-30 at `main` `3cd5f4c`, Claude found a layering problem the intent did not list: a tool
module cannot use the pause protocol, since importing `goldilocks_workbench.server.pauses` runs `server/__init__.py`,
which reaches the model layer, and `tools/checks/registry_sync.py` fails such a tool (intent, Problem, last item).
Claude offered three options; the owner chose to move the protocol in this change (decision 2; intent, "In the owner's
words").

## Decisions

### 1. The argument checks and the output caps move to a new subpackage, `validation/`

**Decision.** `dispatch/arguments.py` and `dispatch/caps.py` move to `validation/arguments.py` and
`validation/caps.py`, unchanged but for their imports, the module names in their docstrings, and the two helpers that
decision 3 adds to `caps.py`. `validation/__init__.py` exports what the other units use. The registry imports them from
there, so it no longer imports the dispatch path; the dispatch path imports them from there too.

**Reason.** Claude's reasons. The owner answered Claude's proposal, which named `validation/`, with "OK." (translated
from Chinese by Claude); the intent left the place open (open question 1), and the owner approved it with this plan, in
plan mode (2026-12-01). No reason of the owner's recorded. Claude's reasons:
- Neither file needs the rest of the dispatch path (intent, Problem): `arguments.py` imports only `contracts`, and
  `caps.py` only `contracts` and `budgets`. They are what the tool contract checks on its way in and on its way out,
  which the registry (when a tool is registered) and the dispatch path (at each call) both need, so they sit below
  both.
- `MINIMUM_CAP` is computed from `caps.py`'s own functions, so it cannot move alone.

**Rejected.**
- *`contracts/`.* It holds the contract's data types, which M4 turns into TypeScript; the 1,161 lines of the two files
  would sit among them, and `contracts` would gain an import of `budgets`.
- *Two subpackages, one per file.* One more row in the table for two files that the registry and the dispatch path
  always use together.
- *Moving the registry's checks of examples and caps into the dispatch path.* The registry refuses a bad entry when it
  is registered (M1); that rule would leave the registry.

**Revisit if** `validation/` needs the registry or the dispatch path.

**Overturns** nothing.

### 2. The pause protocol moves to a new subpackage, `pauses/`

**Decision.**
- `server/pauses.py` moves to `pauses/protocol.py`, unchanged but for its imports, the module names in its docstring
  and a paragraph there on its new place. `PauseCard` moves there from `server/frames.py`, unchanged, since the
  protocol builds it (`card`, `cards`) and checks answers against it (`check_answer`, `rejection`). Its model
  configuration, `extra="forbid", frozen=True`, is written again in `protocol.py`: `server/frames.py` keeps its
  private `_FRAME` for its own frames, and `pauses.py`'s `_STRICT` (which adds `strict=True`) is not used for it.
- `pauses/__init__.py` exports the protocol. `server/frames.py` imports `PauseCard` for `CardFrame`;
  `server/conversations.py` and `server/app.py` import the rest from `pauses`. Nothing in `pauses/` imports another
  unit, so a tool module or the light agent can import it without reaching the server or the model layer.
- `REVIEW.md`'s `**/server/pauses.py` (category 3) becomes `**/pauses/**`, and the workbench plan's two mentions of
  the path follow.
- Claude's addition, beyond the option the owner chose: `**/pauses/**` joins category 2 as well. Claude's reason:
  `**/server/**` put the protocol in category 2 until now, and the card's payload and answer schema are part of the
  contract between server and frontend (D3). No reason of the owner's recorded.

**Reason.** Owner's choice (2026-11-30), from three options Claude offered, the first of them marked recommended. No
reason of the owner's recorded. Claude's reasons for recommending it: the protocol is what tools (D3: choosing by
`interrupt()` inside the tool) and the light agent (A1: a kind for human-in-the-loop) use to pause, and the server only
shows its cards; under the server, no tool could use it while D11's check holds.

**Rejected.**
- *Leave it for M3*, which would move the protocol when its first tool pauses. Not chosen by the owner; no reason
  recorded.
- *Let tools import the server*: keep `pauses.py` in `server/`, stop `server/__init__.py` from importing
  `server.app`, and allow `modules -> server`. Not chosen by the owner; no reason recorded. Claude had noted that the
  forms would then import `server.app` directly, against the intent's outcome that forms import from `__init__.py`
  only.

**Revisit if** the protocol needs the server's state, such as the thread locks of `server.conversations`.

**Overturns** nothing. The workbench plan's M2 lists "the pause and card protocol" in the milestone of the server kit;
it stays the same protocol, in a subpackage of its own.

### 3. The helpers the carried middleware takes move below the dispatch path

**Decision.** `failure` and `GIVE_UP` move from `dispatch/call.py` to `contracts/errors.py`, unchanged, and
`envelope_content` and `result_content` move to `validation/caps.py`, unchanged. `middleware/carried.py` then imports
`contracts` and `validation` only, and the dispatch path imports the helpers from there.

**Reason.** Claude's reasons; the owner's "OK." (translated from Chinese by Claude) answered a proposal that marked this
move optional, and the owner approved it with this plan, in plan mode (2026-12-01). No reason of the owner's recorded.
Claude's reasons: `failure` only builds an `ErrorEnvelope`, and `envelope_content` and `result_content` only serialise
and cap with `caps.py` (intent, Problem). Without the move the middleware, which every form's agent shares, would need
the whole dispatch path for two helpers. `result_content` goes with `envelope_content` so that the JSON the model gets
is written in one module.

**Rejected.** *Keep them in `dispatch/call.py`* and allow `middleware -> dispatch`. It makes no cycle, but the
middleware would depend on the dispatch path.

**Revisit if** the middleware needs the dispatch path itself, to dispatch a call rather than to answer one.

**Overturns** nothing.

### 4. The table of imports between the shared package's units

**Decision.** A unit may import itself and the units in its row, and nothing else in the shared package. Every unit
may name the bare package (`import goldilocks_workbench`), whose `__init__.py` imports nothing. A row holds an edge if
the code has it after decisions 1 to 3, or if an accepted record names the need and where it lives; a need whose
place is still open is left to its milestone, which adds the edge (one line here, seen in review).

| Unit | May import | Where it comes from |
|---|---|---|
| the package's `__init__.py` | nothing | D1 |
| `budgets` | nothing | M1 |
| `contracts` | nothing | M1 |
| `pauses` | nothing | M2; decision 2 |
| `store` | nothing | M2 |
| `validation` | `contracts`, `budgets` | decision 1 |
| `registry` | `contracts`, `budgets`, `validation` | M1 |
| `dispatch` | `contracts`, `validation`, `registry` | M1 |
| `models` | `budgets` | M2 |
| `middleware` | `contracts`, `validation` | M2; decision 3 |
| `server` | `models`, `store`, `pauses` | M2 |
| `dft_client` (not yet) | `contracts` | M3: the goldilocks-core client, goldilocks-dft's when the pin moves |
| `post_analysis` (not yet) | `contracts` | A3: functions that return value records with units (ada D11.1) |
| `modules` | `contracts`, `registry`, `pauses`, `dft_client`, `post_analysis` | M1 (tools return value records, `contracts`); D3 (choosing by `interrupt()` inside the tool) and `pauses/protocol.py` ("Modules add their own kinds"); M3 (the DFT module and Structure Builder's orderings use the client); ada D11.2 (Ada calls the Post Analysis functions as tools) |
| `light_agent` (not yet) | `models`, `middleware`, `dispatch`, `registry`, `pauses` | A1: the model layer, the carried fixes, the tool node, the form's profile (its tool limit per turn and the tools that ask first), a kind for human-in-the-loop |

Of the edges of units that exist, every one is an import the code has after decisions 1 to 3, except four of the
`modules` row: `contracts`, `pauses`, `dft_client` and `post_analysis`, named by the records in its row. The
light agent gets no `store` or `budgets`: the server kit passes the checkpointer to the form's graph builder
(`server/app.py`, `create_app`'s `build_graph`), and the profile carries the limit (`registry/profile.py`,
`tool_calls_per_turn`).

Post Analysis's tools are a tool module, `modules/post_analysis/`, as `modules/__init__.py` (M1) lists them among the
modules to come; `post_analysis/` keeps the functions and readers (ada D11.1), and imports `contracts` only.

Left to their milestones, with no edge here (intent, open question 2):
- The server imports neither `registry` nor `dispatch`: today it needs neither, and the form composes the server kit
  with its agent (`create_app` takes the graph builder and the pause kinds).
- The predecessor's routes for drafts, bundles and structure match and fetch, which the carry-over list puts in the
  server kit (row "SSE protocol and chat routes"), come with M3 and M4. Whether they are module backends (D10: "an
  optional backend") that the form mounts, or the server imports their module, is M3's choice.
- The DFT module's drafts (`store/index.py`: "The DFT drafts table moves with the DFT module (M3)"; carry-over row
  "DFT drafts"): an edge `modules -> store`, or a handle the tool receives, is M3's choice.
- A tool's own events on the page (the predecessor's `dft_draft` frame) need no import of the server if they go
  through LangGraph's stream; M3 decides.

**Reason.** Claude's reasons, chosen by the owner with this plan, in plan mode (2026-12-01). No reason of the owner's
recorded. An edge not in the table fails the check, so a new dependency is one line of the table, which a review sees
(intent, Proposed outcome). The table has no cycle.

**Rejected.**
- *Layers only* (an order, each unit importing any unit below it). Shorter, but it allows imports nobody asked for,
  such as `models -> contracts`, and a new one would not show in a review.
- *Rows only for the units that exist.* The intent asks that the table place those still to come.
- *Edges for every need a milestone might have* (`modules -> store`, `server -> modules`, `light_agent -> budgets`).
  They would decide M3's and A1's designs here, and allow imports no code has.

**Revisit if** a milestone needs an edge that would make a cycle; that milestone then moves code, as this change does.

**Overturns** nothing.

### 5. The table lives in `tools/checks/import_boundary.py` and binds the shared package's own code

**Decision.** `import_boundary.py` gains the table and these rules, for every Python file under
`packages/workbench/src/goldilocks_workbench/`:
- an import of another unit that the file's unit's row does not allow fails, naming the file, the line, both units
  and the table;
- imports are those the check reads today (`import`, `from ... import`, `__import__` and `importlib.import_module`
  with a literal name, inside functions and under `if TYPE_CHECKING:` too), plus:
  - relative imports, resolved like Python: a file's package is its own dotted path for `__init__.py` and its folder's
    otherwise, at any depth (`modules/<tool>/sub/x.py`); one past `goldilocks_workbench` fails with its own message;
  - each name of `from goldilocks_workbench import a, b as c`, after resolving: a name is a unit if it has a row or a
    file or folder in the tree; any other name fails ("no unit");
  - a dynamic name with a leading dot, resolved against a literal `package` (positional or `package=`); in the shared
    package, an `__import__` or `import_module` whose name or package is not a literal fails (none exists today);
- a unit with no row fails (a folder with or without `__init__.py`, or a top-level Python file), as a package folder
  with no rule does today; hidden folders, `__pycache__` and non-Python files are not units;
- the table itself is checked on every run by a function of the script, `table_problems`: no cycle, every edge names a
  unit with a row, and the package's `__init__.py` has a row. The tests call it on hand-made tables by loading the
  script, as `test_registry_sync.py` does. No argument or environment variable replaces the table.

The leading-dot resolution also closes a gap in today's rules (`import_module(".orm", "aiida")` passes them). Tests,
`tools/` and the other packages are not bound by the table: tests reach across units on purpose. Not checked, and
named in the docstring beside today's "a name built at run time": `importlib.util.find_spec`, `pkgutil.resolve_name`,
`sys.modules`, and `__import__` with `fromlist` or `level`; an edge in the table that no code uses (kept by review).

**Reason.** Claude's reasons; the owner's "OK." (translated from Chinese by Claude) answered a proposal to give the
import-boundary check the table, and the owner approved the rest with this plan, in plan mode (2026-12-01). No reason of
the owner's recorded. Claude's reasons: the check already reads every file of the packages and most of the import forms
the table needs (absolute, dynamic, inside functions and under `TYPE_CHECKING`), so a second walk would repeat it; and
the table is a boundary of the same kind as those it holds.

**Rejected.**
- *A check of its own* (`tools/checks/layers.py`). It would repeat the parsing and add a step to `check.sh`.
- *import-linter.* A new dependency (intent, Constraints).
- *Binding tests too.* `test_caps.py`, for one, uses the dispatch path, the registry and the caps together.

**Revisit if** the agent package's own subpackages need a table; the table may then move to a file of its own.

**Overturns** nothing.

### 6. The forms import from a unit's `__init__.py` only, and each name has one home

**Decision.**
- In every Python file of every package other than `workbench` that has a rule in `import_boundary.py` (today chat,
  Ada and the agent, tests included, as the check's other rules), a name taken from a package unit of the shared
  package must be in that unit's literal `__all__`: `from goldilocks_workbench.registry import Profile` passes;
  `goldilocks_workbench.registry.profile` imported in any form the check reads, and
  `from goldilocks_workbench.registry import profile`, fail. The same holds for attribute access on a name bound to a
  unit (`from goldilocks_workbench import registry`, then `registry.profile.Profile`; or `import goldilocks_workbench`,
  then `goldilocks_workbench.registry.spec`), read without following reassignments. Importing a unit itself, or a
  top-level module unit such as `goldilocks_workbench.budgets` and its names, passes. A unit whose `__all__` is not a
  literal list or tuple of strings exports nothing to the forms; `modules/__init__.py` gains `__all__ = ["MODULES"]`.
- `registry/__init__.py` exports `Profile`, and the three forms' `modules.py` import it from there;
  `tools/checks/registry_sync.py` does too (tools are not bound; for consistency).
- `dispatch/__init__.py` exports `RegistryTool`, `langchain_tools` and `tool_node` (intent, open question 5); the
  import that broke the package in the intent's experiment becomes the package's own.
- Each moved name is exported from its new unit only: `dispatch/__init__.py` stops exporting `ArgumentsRefused`,
  `check_arguments`, `refusal` and `failure`, and `server/__init__.py` stops exporting `CHOOSE`, `CONFIRM`,
  `PauseCard`, `PauseKind`, `PauseKinds` and `pause`. The check fails a name in the literal `__all__` of two units.
- `dispatch/call.py` and `dispatch/langchain.py` import the registry when they run, not under `TYPE_CHECKING`: the
  comment that explained it ("the registry imports dispatch.arguments") is no longer true.

**Reason.** Claude's reasons, chosen by the owner with this plan, in plan mode (2026-12-01); exporting `Profile` was in
the proposal the owner answered with "OK." (translated from Chinese by Claude). No reason of the owner's recorded.
Claude's reasons: a unit's `__all__` is then what the forms may rely on, and a module can move inside its unit without
touching a form; a name exported from two units would leave two ways in to keep.

**Rejected.**
- *Re-export the moved names from their old units.* Outside the shared package's tests, only
  `tools/checks/budgets.py` uses an old path, and it changes in this PR; the tests' imports may change (intent,
  Constraints).
- *Fail only imports of a unit's modules*, not other names missing from `__all__`. It would let a form take a name an
  `__init__.py` defines without exporting, and it needs the tree to tell modules from names.

**Revisit if** a form needs a name its unit does not export; the unit then exports it.

**Overturns** nothing.

### 7. AGENTS.md gains a rule for the table

**Decision.** `AGENTS.md`'s "Rules for this repository" gains rule 11: imports between the shared package's
subpackages follow the table in `tools/checks/import_boundary.py`; a new subpackage needs a row, and a new import
between two needs an edge, in the same PR; the forms take only names in a subpackage's `__all__`.
`docs/developer/adding-a-tool.md` says which units a tool module may import.

**Reason.** Claude's reasons, chosen by the owner with this plan, in plan mode (2026-12-01). No reason of the owner's
recorded. Claude's reasons: an agent adding `dft_client/` in M3 or `light_agent/` in A1 reads `AGENTS.md` first, and the
check's failure then names a rule it already knows.

**Rejected.** *The check's message alone.* It explains the failure only after the code is written.

**Revisit if** the rule list grows past what an agent reads.

**Overturns** nothing.

### Decisions that rest on what this change moves

- D1 still holds, on Claude's reasons, chosen by the owner (the forms share most of their code; a change across forms
  is one PR; the process files exist once): the four packages and their boundaries stay, and D1 leaves the folder
  layout to the plan.
- D3 still holds, on Claude's reasons, chosen by the owner (the chat's graph is `create_agent`'s loop; choosing,
  confirming and editing are covered by middleware and `interrupt()` in tools; one loop and runtime for all three
  forms). Decision 2 is what lets a tool module pause through the protocol, as D3's "Choosing" has it.
- D6 still holds, on the owner's call (the agent must be extensible to connect all kinds of tools; no further reason
  recorded): a tool that imports `contracts`, `registry`, `pauses`, `dft_client` or `post_analysis` needs no change
  outside its module; its Revisit-if ("adding a tool regularly requires changes outside that tool") is not met.
- D10 still holds, on the owner's reason ("I want a tool, where needed, to have its own GUI inside this app";
  translated from Chinese by Claude) and on the amendments Claude proposed, to which the owner did not object (no
  reason recorded): the argument checks and the output cap are unchanged, and only their folder moves.
- D11's "No hidden models" still holds, on Claude's proposal, to which the owner did not object (no reason recorded):
  no tool reaches the model layer, and `registry_sync.py`'s checks are unchanged.
- D20 still holds, on the owner's call ("a container as well, and an app as well"; no further reason recorded), and
  D21, on Claude's reasons, chosen by the owner (the app stays small; the backend is updated without a new app
  download): no dependency is added, and nothing about installing or shipping changes.
- ada D3 still holds, on Claude's reasons, to which the owner did not object (D3's one light agent belongs in D1's
  shared part; no new package): `light_agent/` gets its row.
- ada D8 still holds, on Claude's reasons, to which the owner did not object (Ada is light and has no shell, and a
  check makes that hold): its rules are unchanged, and decision 6 adds one that narrows what Ada may import and
  loosens nothing.
- The workbench plan's M1, "adding a module changes no dispatcher", implementing D6, still holds on the same call:
  `registry_sync.py` checks by path that nothing under `dispatch/` imports a module list, and the table now also
  forbids `dispatch -> modules` and `validation -> modules`.

## Files that change

```
changes/2026-11-30-layering/intent.md, plan.md        this change's records
packages/workbench/src/goldilocks_workbench/
  validation/__init__.py                              new: exports (decision 1)
  validation/arguments.py                             moved from dispatch/arguments.py
  validation/caps.py                                  moved from dispatch/caps.py; gains envelope_content and
                                                      result_content
  pauses/__init__.py                                  new: exports (decision 2)
  pauses/protocol.py                                  moved from server/pauses.py; gains PauseCard
  contracts/errors.py, contracts/__init__.py          gain failure, GIVE_UP (decision 3)
  dispatch/call.py, dispatch/langchain.py             imports; docstrings (dispatch.caps); the TYPE_CHECKING comment
  dispatch/__init__.py                                exports (decision 6)
  registry/spec.py                                    imports; docstring (dispatch.caps, dispatch.arguments)
  registry/__init__.py                                exports Profile
  middleware/carried.py                               imports; docstring (dispatch.call.failure, server.pauses)
  server/frames.py                                    PauseCard imported from pauses
  server/conversations.py, server/app.py              imports; docstring (server.pauses)
  server/__init__.py                                  exports (decision 6)
  modules/__init__.py                                 __all__
  __init__.py                                         docstring names the table
packages/{chat,ada,agent}/src/*/modules.py            Profile from goldilocks_workbench.registry
packages/workbench/tests/                             imports of the moved names; test_layers.py (new): each unit
                                                      imported first in a fresh interpreter, then every module;
                                                      PauseCard's configuration
tools/checks/import_boundary.py                       the table and its rules (decisions 4 to 6)
tools/checks/tests/test_import_boundary.py            a pass and each kind of failure; workbench files planted in
                                                      a unit with a row
tools/checks/tests/test_registry_sync.py              a tool importing goldilocks_workbench.pauses passes D11's check
tools/checks/budgets.py                               envelope_content, result_content from validation
tools/checks/registry_sync.py                         Profile from goldilocks_workbench.registry
REVIEW.md                                             **/pauses/** in categories 2 and 3, for **/server/pauses.py
AGENTS.md                                             rule 11; the healthy run's counts
docs/developer/adding-a-tool.md                       what a tool module may import
changes/2026-11-25-workbench/plan.md                  "Files that change" (validation/, pauses/,
                                                      modules/post_analysis/) and the pause protocol's row in "Spec
                                                      items resolved here" name the new paths; its summary of
                                                      REVIEW.md's high-risk paths is brought in line with REVIEW.md
```

No accepted record names a moved path: `git grep` finds them in the workbench plan only, which may change until its
last PR merges.

High-risk: yes, categories 2 (the tool contract's checks and the pause protocol move, with no change in behaviour), 3
(the pause protocol, `**/server/pauses.py` today) and 4 (`tools/**`, `REVIEW.md`, `AGENTS.md`, `changes/**`).

## Order of work

One PR (intent, Constraints), on `workbench/layering` from `main` `3cd5f4c`, in three commits:
1. The records: this plan and the intent as updated.
2. The moves (decisions 1 to 3, and decision 6's exports): `git mv` first, then imports, exports and docstrings; the
   tests' imports; `REVIEW.md`; the workbench plan's paths. Then `git grep` for every old path and moved name across
   the repository. The check passes as before, with the old `import_boundary.py`.
3. The check (decisions 4 to 6) and its tests, `test_layers.py`, the registry-sync test, `AGENTS.md` rule 11 and
   counts, the developer guide. Before committing, the new check is run on a worktree of `main` `3cd5f4c` to show that
   it reports the cycle.

Then an adversarial review of the whole diff, its fixes as one more commit, the full check, and the PR.

## Risks

- **A name used through an old path is missed** (riskiest, step 2): a module that imports `dispatch.caps`,
  `dispatch.arguments`, `server.pauses` or a dropped re-export only inside a function. Mitigation: `git grep` across
  the repository for every old path and name; mypy strict; the full pytest; `test_layers.py` imports every module.
- **Behaviour changes in a move.** Mitigation: `git mv`, so that the rename diff shows the three moved files with only
  import and docstring lines changed, plus `envelope_content` and `result_content` in `caps.py` and `PauseCard` in
  `protocol.py`, each as at its source (`dispatch/call.py`, `server/frames.py`); the existing tests pass with only
  their imports changed (intent, Constraints); the frames' JSON Schema is compared with `main`'s.
- **The check misses an import form, or the existing tests stop testing.** Today's tests plant workbench files at the
  package's top level, which the no-row rule would fail whatever they hold. Mitigation: they plant in a unit with a row
  (`store/`), a clean planted file passes, and the new tests assert the message, not only the exit code; a test per
  import form.
- **A checkpoint names a moved class.** None does: `pause()` stores JSON, the serializer is strict
  (`allowed_msgpack_modules=None`) and names none of our modules, and no version has shipped.

## Proof

- `bash tools/check.sh` ends `check: all passed`, with `import-boundary: ok (N files)` and pytest's count; the counts
  in `AGENTS.md`'s healthy run match.
- The new `import_boundary.py`, run on a worktree of `main` `3cd5f4c`, fails and names `registry/spec.py` importing
  `goldilocks_workbench.dispatch.arguments` and `goldilocks_workbench.dispatch.caps`, and the three forms' imports of
  `goldilocks_workbench.registry.profile`.
- `test_layers.py`: for each unit, a fresh interpreter imports it first and then every module of the package, and all
  import; with `dispatch/__init__.py` exporting `langchain_tools`, the intent's failing experiment is the package as
  shipped.
- `test_import_boundary.py`: the repository passes; an import the table does not allow fails (the old
  `registry -> dispatch` among them) through each form (absolute; relative at several depths; `from
  goldilocks_workbench import a, b as c`; dynamic, with and without a leading dot and `package`; inside a function;
  under `TYPE_CHECKING`); a relative import past the package, a name that is no unit and a non-literal dynamic import
  fail; an allowed import, an import inside one unit (`dispatch/store.py` is not unit `store`) and a bare `import
  goldilocks_workbench` pass; a unit with no row fails, with and without `__init__.py`, while `__pycache__` and a
  `.toml` file are not units; `table_problems` fails a cycle, an edge to a unit with no row and a missing `__init__.py`
  row, and passes the real table; a test file of the shared package is not bound; in a form, a name not in `__all__`
  (a module, a private name), by import and by attribute access, fails, and a name in `__all__`, a unit, and a
  top-level module unit pass; a name in two units' `__all__` fails; the cases that plant workbench files plant them in
  `store/`.
- `test_registry_sync.py`: a tool stand-in that imports `goldilocks_workbench.pauses` passes the model-layer check.
- A test that `PauseCard.model_config` is `{"extra": "forbid", "frozen": True}`; `FRAMES.json_schema()` is the same
  as at `main` `3cd5f4c` (compared once, output in the PR).
- `git diff -M main --stat` shows the three moved files as renames.
