# Intent: Layers inside goldilocks-workbench, checked

Author: Junwen Yin (owner), written down with Claude. Size: medium (v4-process D8). Status: draft.
Date: 2026-11-30.
Source: none (v4-process D13).

## In the owner's words

The owner, while M2 (#38) was open, ran `/engineering:architecture` with:

> "Could you use this skill to check the package structure? I want it to be modular."

Claude reported the findings under Problem below and proposed: move the argument checks and the output caps out of
`dispatch/` into a lower subpackage, so that the registry no longer imports the dispatch path; give the import-boundary
check a table of the imports allowed between the shared package's subpackages; export `Profile` from the registry's
package; optionally, move the two error-envelope helpers that the carried middleware takes from the dispatch path;
keep the four packages as they are; a medium change, implemented in a PR of its own, not in M2's, on a branch from
`main` after M2 merges. Claude asked
whether to write the intent and the plan along those lines. The owner answered:

> "OK."

(Translated from Chinese by Claude.)

After M2 merged, while writing the plan, Claude found that a tool module cannot use the pause protocol (the last item
under Problem) and asked the owner, in English, whether this change should also fix it, with three options. The owner
chose the first, which Claude had marked recommended:

> "Move it in this PR (Recommended)": "Move the protocol and `PauseCard` from `server/` to a new subpackage
> `pauses/`, below the tool modules. The server imports it, and so can tool modules and the light agent. Behaviour
> unchanged. REVIEW.md's category-3 path `**/server/pauses.py` becomes `**/pauses/**`, and the workbench plan's two
> mentions are updated."

The other two were to leave it for M3, and to let tool modules import the server.

## Problem

Checked on 2026-11-30: first at `main` `94d0dab` and on M2's branch (#38, at `037a405`), then again at `main`
`3cd5f4c`, after #38 merged. Every fact below holds at `3cd5f4c`.

- **The four packages have a checked boundary; the subpackages inside the shared one have none.**
  `tools/checks/import_boundary.py` fails when a package imports a form it does not depend on, or when a light
  package imports agent code, Deep Agents, AiiDA or an MLIP package (D1; AGENTS.md, rule 4; ada D8). It has no rule
  for imports between the subpackages of `goldilocks_workbench`: `contracts/`, `registry/`, `dispatch/` and
  `modules/`, with `budgets.py`, from M1, and `models/`, `middleware/`, `server/` and `store/`, from M2 (#38).
  `tools/checks/registry_sync.py` checks two pairs only: a tool module may not reach `goldilocks_workbench.models`
  (D11), and nothing under `dispatch/` may import a module list (workbench plan, M1: "adding a module changes no
  dispatcher").
- **The registry and the dispatch path import each other.** When it runs, `registry/spec.py` imports
  `dispatch.arguments` (`ArgumentsRefused`, `check_arguments` and `hint_problems`, for the examples and input fields
  it checks when a tool is registered) and `dispatch.caps` (`MINIMUM_CAP`). `dispatch/langchain.py` imports
  `registry.spec` when it runs. `dispatch/call.py` imports the registry for annotations only, under `TYPE_CHECKING`,
  with the comment "the registry imports dispatch.arguments, so these are for annotations only".
- **The package imports only while `dispatch/__init__.py` leaves `langchain.py` out.** In a copy of `main`'s
  `packages/workbench/src` with one line added to `dispatch/__init__.py`,
  `from goldilocks_workbench.dispatch.langchain import langchain_tools, tool_node`, both
  `import goldilocks_workbench.registry` and `import goldilocks_workbench.modules` fail with "ImportError: cannot
  import name 'Form' from partially initialized module 'goldilocks_workbench.registry.spec' (most likely due to a
  circular import)", while `import goldilocks_workbench.dispatch` succeeds. Whether the package imports depends on
  which subpackage is imported first. The three forms' `modules.py` import `goldilocks_workbench.modules` first.
  `dispatch/__init__.py` does not export `langchain_tools` or `tool_node` today.
- **Neither `arguments.py` nor `caps.py` needs the rest of the dispatch path.** `dispatch/arguments.py` imports only
  `contracts`; `dispatch/caps.py` imports only `contracts` and `budgets`. `MINIMUM_CAP` is computed from `caps.py`'s
  own functions, so it cannot move without them.
- **The forms bypass the registry's package for `Profile`.** chat's, Ada's and the agent's `modules.py` import
  `Profile` from `goldilocks_workbench.registry.profile`; `registry/__init__.py` does not export it.
- **The carried middleware takes two helpers from the dispatch path.**
  `middleware/carried.py` imports `failure` and `envelope_content` from `dispatch.call`. `failure` builds an
  `ErrorEnvelope` and does nothing else; `envelope_content` caps the envelope's JSON with `caps.py`.
- **More subpackages are coming.** The workbench plan's "Files that change" adds `dft_client/`, `light_agent/`
  (ada D3), `post_analysis/` (ada D11) and four tool modules under `modules/`.
- **Apart from the cycle, the imports already go one way** (every import read without running the code, by
  Claude). `models/` imports only `budgets`; `store/` imports no other subpackage; `server/`
  imports `models/` and `store/`; `middleware/` imports `dispatch/`; `modules/` imports `registry/`. Every module of
  `goldilocks_workbench` imports on its own in a fresh interpreter, and no module imports another subpackage's private
  name.
- **A tool module cannot use the pause protocol.** `server/pauses.py` says that `pause()` is "Called inside a node or
  a tool" and that "Modules add their own kinds to `PauseKinds`"; D3 has choices made by `interrupt()` inside the
  tool. Importing `goldilocks_workbench.server.pauses` runs `server/__init__.py`, which imports `server.app`, which
  imports `models.layer`. So `tools/checks/registry_sync.py` would fail a tool that imports it: its own `reaches`,
  run from `goldilocks_workbench.server.pauses`, returns the chain `goldilocks_workbench.server ->
  goldilocks_workbench.server.app -> goldilocks_workbench.models.layer`. `server/pauses.py` imports only
  `server.frames`, for `PauseCard`.

## Proposed outcome

- No import cycle between the subpackages of `goldilocks_workbench`: the registry no longer imports the dispatch path.
- `bash tools/check.sh` holds a table of the imports each subpackage may make, and fails on an import the table does
  not allow. An import cycle cannot come back unseen, and a new dependency between subpackages is a change of one
  line in the table, which a review sees.
- The forms import from each subpackage's `__init__.py` only.
- The table also places the subpackages the workbench plan has still to add, so that the rule holds when they arrive.
- A tool module and the light agent can use the pause protocol without importing the server or reaching the model
  layer (owner's answer above).

## Affected

- `goldilocks_workbench`'s internals: the files that move and every import of them, tests included. Users of the
  forms see no change: no route, frame, card, file format or command changes.
- The three forms' `modules.py`: one import each.
- The pause protocol's place, and `REVIEW.md`'s high-risk paths that name it (`**/server/pauses.py`).
- `tools/checks/import_boundary.py` and its tests in `tools/checks/tests`, high-risk category 4 (`REVIEW.md`).
- The workbench plan's "Files that change" (its list of the shared package's subpackages) and the counts in
  `AGENTS.md`'s healthy run.

## Constraints

- No change in behaviour: the argument checks, the output caps and the dispatch path give the same answers, and the
  existing tests pass with only their imports changed.
- No new dependency, such as import-linter: the check is written in `tools/checks/`, so how the forms are installed
  and shipped does not change (D20, D21). No reason recorded.
- The four packages and their boundaries stay as D1 and the workbench plan's package table set them; tool modules
  stay listed in each package's `MODULES` (D10; workbench plan, M1).
- Implemented in a PR of its own, not in M2's (#38), on a branch from `main` after M2 merges. Claude's reason, chosen
  by the owner: the change is outside M2's scope in the workbench plan. No reason of the owner's recorded.

## Out of scope

None stated by the owner. Claude's proposal, which the owner accepted ("OK."), leaves out:

- splitting `goldilocks-workbench` into more packages;
- finding tool modules through entry points;
- the frontend's packages, which arrive with M4.

## Open questions

The plan answers each one.

1. Where the argument checks and the output caps go: a new subpackage (Claude proposed `validation/`), or
   `contracts/`.
2. The table's edges, for today's subpackages and for those still to come; and whether `server/` may import
   `registry/` and `dispatch/` once the server runs tools.
3. Whether the table lives in `import_boundary.py` or in a check of its own, and whether tests are bound by it
   (Claude proposed that they are not).
4. Whether the middleware's two helpers move (Claude marked it optional).
5. Whether `dispatch/__init__.py` then exports `langchain_tools` and `tool_node`.
