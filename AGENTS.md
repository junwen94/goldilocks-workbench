# AGENTS.md: goldilocks-workbench

Goldilocks Workbench: one repository for the three forms of the Goldilocks assistant, goldilocks-chat,
goldilocks-agent and goldilocks-Ada (spec D1). The change being built is `changes/2026-11-25-workbench/`
(intent, spec with decisions D1 to D53, plan). That spec stands except where `changes/2026-11-26-ada/spec.md`,
which builds goldilocks-Ada now, overturns parts of it; the ada spec's header lists them. The workbench plan also
overturns part of D17.6 (owner's decision 13: jobs may be stopped by the monitors a code's AiiDA plugin provides),
D18.5's placement and D22's placement clause (owner's decision 23: goldilocks-dft's records live in goldilocks-dft),
D18.2 (owner's decision 26: goldilocks-dft has no GUI of its own) and, in part, D37's MLIP clause (owner's decision
28: goldilocks-dft's mMACE ranking, given as advice); its header says so. In this repository a
bare "D*n*" is a decision of the workbench spec, and "ada D*n*" a decision of the ada spec. The shared process's
decisions are written "v4-process D*n*" (ddmms/goldilocks,
`changes/2026-11-24-v4-process/spec.md`). goldilocks-Ada's order of work is in `changes/2026-11-26-ada/plan.md`, and
the workbench plan points to it. That plan also overturns one item of the ada spec, the module names in ada D5.1;
its header says so.

## Check (v4-process D22)

```
bash tools/check.sh
```

A healthy run ends with `check: all passed`:

```
== change records (tools/lint-records.sh)
lint-records: ok
fixture good: passes, as it should
fixture bad-folder: fails, as it should
...                                    (one line per failing fixture)

== tests of the checks below (tools/checks/test.sh)
check tests: ok (35 cases)

== English only (tools/checks/english_only.sh)
english-only: ok

== NOTICE (tools/checks/notice.sh)
notice: ok (15 carried files)

== Markdown links (tools/checks/md_links.sh)
md-links: ok

== Python: lock, environment, ruff, mypy, pytest (uv)
uv lock --check: ok
uv sync --locked --all-packages: ok
ruff check: ok
ruff format --check: ok
mypy (strict): ok
pytest: ok (1269 passed)

== import boundary (tools/checks/import_boundary.py)
import-boundary: ok (79 files)

== registry sync (tools/checks/registry_sync.py)
registry-sync: ok (0 modules, 0 tools; no tool reaches the model layer)

== offline examples (tools/checks/examples_offline.py)
examples-offline: ok (0 examples of 0 tools, sync and async, network blocked)

== budgets (tools/checks/budgets.py)
budgets: ok (estimate at or above the tokenizer on 484 texts; Qwen/Qwen3.8-27B@3756181)

== light-form environments (tools/checks/light_env.py)
uv sync --package goldilocks-chat: ok
light-env chat: ok
uv sync --package goldilocks-ada: ok
light-env ada: ok

== frontend: npm ci, eslint, tsc, vitest, vite build
npm ci: ok
eslint: ok
tsc (strict): ok
vitest: ok
vite build (three apps): ok

check: all passed
```

It needs uv and Node.js with npm (`README.md`, "Working here"), and network access once, to fetch the pinned tokenizer
that `tools/checks/budgets.py` keeps in `~/.cache/goldilocks`. CI runs it on Linux and macOS; only the Linux run gates
a merge (workbench plan, owner's decision 31).

Before you report a task done or open a PR, run it and paste the output. If it fails, fix the cause, never the
check.

## Change records

- **Size first (v4-process D8).** Small: no records. Medium: `intent.md` and `plan.md`. Large: `intent.md`,
  `spec.md` and `plan.md`. State the size on the first line. When in doubt, go up.
- **Where (v4-process D1, D15).** A change that touches only this repository keeps its records here, in
  `changes/<YYYY-MM-DD>-<short-name>/`. A change that spans repositories keeps them in ddmms/goldilocks.
- **Templates (v4-process D14).** Use the `goldilocks-records` skill. The headings are required; extra sections
  are allowed.
- **Frozen once accepted (v4-process D4).** Never edit an accepted record. To overturn one, write a new record
  that explains what it overturns and why, with a line `Supersedes: changes/<old>/<file>.md`. The old record
  gets exactly one line, `Superseded by changes/<new>/<file>.md`. A `plan.md` may change until the last PR that
  implements it merges. `tools/lint-records.sh` checks the headings and the Supersedes pairs.
- **Living files** (`README.md`, this file, `NOTICE`) state only the current position. History is in git.
- **Issues are the inbox (v4-process D13).** `intent.md` is the record of what is wanted. Issues are opened on
  `junwen94/goldilocks-workbench`, where the work happens. Name it in `gh` commands (`-R`): without a default, a
  checkout with an `upstream` remote resolves to `ddmms/goldilocks-workbench`.
- **Reasons.** Never supply a reason the owner did not give. Write "no reason recorded". A reason of Claude's
  is attributed as such: "Claude's reason, chosen by the owner: …. No reason of the owner's recorded." Never
  follow "no reason recorded" with a reason that names no one.
- **Premises.** When a decision changes a fact, find the accepted decisions that rest on it, in their reason
  or in a premise their text states ("which run on shared network servers"). For each, the new record says
  whether it still holds, and on whose reason. Never carry such a decision over unchecked.
  - Name the reason for every decision checked, those that still hold included: "D*n* still holds, on the
    owner's reason (…)" or "…, on Claude's reasons (…)". A bare "D*n* holds" is not enough.
  - Look beyond the decisions the change names. A new dependency or install step reaches how the forms are
    installed and shipped (D20, D21); a feature brought forward reaches the hooks and milestones that still
    say it waits.

## Pull requests (v4-process D11, D17)

The description has these parts:

```
Size: <small | medium | large>. Implements: <issue or intent>. High-risk: <yes (category N) | no>.
What: <what changed>
Why: <why>

Written by an agent on behalf of the owner.
```

Keep the description true to the diff. When a later commit, a merge included, adds to the PR, update the
description: What lists everything the diff changes, every decision a change record gains included; its counts
match the check; and nothing out of date stays (a merged PR it was stacked on, one commit named as the whole
change).

High-risk categories (v4-process D17): 1 physics, 2 external contracts, 3 security and deployment, 4 the
process's own guardrails, 5 user data. `REVIEW.md` lists this repository's paths. Paste the check's output in
the PR conversation.

## Only the owner (v4-process D5, D6, D16)

Merging, approving, pushing to `main`, tags, releases and publishing. The owner gate blocks them. Open the PR and
stop. Before approving, the owner runs `/goldilocks-process:goldilocks-review <PR>` in a new session, from a
checkout of `main` (v4-process D19, D20). On each review event, not on pushes, CI sets the required commit status
`review-comment` on the PR's latest commit: success if a `goldilocks-review` review of that commit exists, failure
otherwise. The latest status counts, so a review posted earlier (a reply to a thread, say) does not block once the
`goldilocks-review` exists. A new commit has no status, so the merge stays blocked until that commit is reviewed.

## Never

- Read, edit or write credential files (`~/.ssh`, gcloud credentials, `.env`, …), or print tokens. The gate
  blocks it (v4-process D21).
- Put a secret in a commit, a PR or a comment.
- Edit an accepted change record, except to add its `Superseded by` line.
- Write anything on GitHub in a language other than English: files, PR titles and descriptions, comments,
  reviews, commit messages and branch names. The one exception is the user-interface translation files,
  `frontend/packages/ui/i18n/*.json` (owner, 2026-11-26). When a record quotes the owner, give only the English
  translation, marked "(Translated from Chinese by Claude.)". The check includes an English-only test.

## Rules for this repository

1. **No copied code (D23).** Copy no code, prose or assets from other projects. Re-implement from the design and
   cite `path@commit` in the PR. Two exceptions:
   - parts of `stfc/goldilocks-agent` carried under D13: the file's first comment line contains "Carried from
     stfc/goldilocks-agent" with its source path and `ea757c7`, and `NOTICE` lists it. A file in a format
     without comments, such as JSON, is listed in `NOTICE` only;
   - files ported from other Goldilocks repositories (same copyright holder, BSD-3-Clause), such as
     goldilocks-core's web components: the file's first comment line cites the source repository, path and
     commit.

   Dependencies and skills loaded at run time are not affected.
2. **Physics values** come only from goldilocks-dft (goldilocks-core 0.3.3 until the pin moves; plan, owner's
   decision 27), from calculations or from the user. Every threshold in a check names its source.
3. **Tools** enter only as registry modules, with examples and a return schema (D10). No tool calls an LLM
   (D11). To add one, start from `tools/new_module.py` and follow `docs/developer/adding-a-tool.md`; the skill
   `docs/developer/skills/goldilocks-module/` walks an agent through it.
4. **goldilocks-chat and goldilocks-Ada** never import agent code, Deep Agents, AiiDA or MLIP packages, nor each
   other, and have no shell (D1, D35; ada D8, ada D10). Ada's `slurm` module runs fixed programs only, with
   arguments built by code (ada D5).
5. **Shipped configurations** never set LangSmith variables (D48).
6. **Inputs.** Neither the Workbench nor the model writes native input files. Every DFT input setting comes
   through goldilocks-dft (D37; goldilocks-core 0.3.3 until the pin moves); MLIP settings come from the Workbench's
   typed MLIP tools.
7. **goldilocks-dft**, and goldilocks-core, its frozen predecessor, are reached over HTTP only; this repository
   imports neither.
8. **Nothing private**: no details of the unpublished study behind D7, no reference data, no deployment details
   of the shared instance. They live in ddmms/goldilocks.
9. **Counts in prose.** When a change adds or removes something that prose counts (experiments, cases, tests,
   files), search for every count of it (`git grep`) in READMEs, docstrings, records and this file, and correct
   them in the same commit.
10. **Scoring code is tested offline.** Code that turns model replies into verdicts or into a result's figures
    (judges, scorers, summaries), carried or new, gets offline tests on hand-written replies in the PR that adds or
    changes it: a pass, and each kind of failure it can report.
11. **Layers in the shared package.** Imports between `goldilocks_workbench`'s subpackages follow the table `LAYERS`
    in `tools/checks/import_boundary.py` (`changes/2026-11-30-layering/plan.md`). A new subpackage needs a row, and a
    new import between two subpackages an edge, in the same PR; if the edge would make a cycle, code moves instead.
    The forms take from a subpackage only the names in its `__all__`, and each name is exported by one subpackage.
