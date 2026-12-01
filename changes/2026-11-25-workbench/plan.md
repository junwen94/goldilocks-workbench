# Plan: Goldilocks Workbench, first version (workbench)

From: `intent.md`, `spec.md` (same folder). Size: large (v4-process D8). Status: accepted by the owner in plan mode
on 2026-11-26 (v4-process D5, gate 3). Committed as `changes/2026-11-25-workbench/plan.md`, the first commit of
the first implementation PR; it may change until the last implementation PR merges (v4-process D4). Work happens in the fork `junwen94/goldilocks-workbench`, with PRs inside the fork; how `main`
reaches `ddmms/goldilocks-workbench` is the owner's call.

References: "D*n*" is a decision in this change's spec; "v4-process D*n*" is one in `ddmms/goldilocks`
`changes/2026-11-24-v4-process/spec.md`; "hook *n*" is item *n* of the roadmap's "Hooks the first version keeps";
a "candidate" is an item from the code review of 40 agents. Large changes keep their decisions in the spec, so
this plan has no Decisions section; where the spec leaves a choice to the plan, "Spec items resolved here"
settles it.

Supersedes: changes/2026-11-25-workbench/spec.md

That spec stands, with the ada spec's changes, except where owner's decisions below overturn parts of it: decision 13
overturns part of D17.6 (jobs may be stopped by the monitors a code's AiiDA plugin provides), decision 23 overturns
D18.5's placement and D22's placement clause (goldilocks-dft's records live in goldilocks-dft), decision 26 overturns
D18.2 (goldilocks-dft has no GUI of its own), and decision 28 overturns, in part, D37's MLIP clause (goldilocks-dft's
mMACE ranking of magnetic orderings, given as advice).

## Context

**Why.** The predecessor runs both editions from one hand-built graph, its local agent loop was never built, and
the `stfc` repositories are retiring (intent). The spec (D1–D53, accepted 2026-11-25 in
junwen94/goldilocks-workbench#2) designs three forms in one repository. This plan builds the first version.

**What the first version is**
1. **goldilocks-agent**: a Deep Agents agent that runs D8's five tasks end to end with qwen3.8 27B on Ollama
   (D11). Every calculation goes through AiiDA (D4, D43). Quantum ESPRESSO first; VASP, CP2K and CASTEP as
   goldilocks-dft delivers them (D22). Shipped as a container image and a macOS app (D20, D21).
2. **goldilocks-chat, after the agent**: the light `create_agent` form (D3), reusing the agent's shared tools and
   frontend components. It replaces the website only when it matches the old site (same tools, end-to-end tests
   passing); until then the site keeps the `stfc/goldilocks-agent` image (D13).
3. **goldilocks-Ada is built** after M4 and before M5 (ada D1): chat that reaches SCARF from each user's own Ada VM
   (ada D2, D9). Its order of work, spike, risks and proof are in `changes/2026-11-26-ada/plan.md` (Phase 2b).

**Owner's decisions for this plan** (2026-11-25 to 2026-11-30; quotes translated from Chinese by Claude)
1. Order: goldilocks-agent first, goldilocks-chat after. Overturned in part by ada D1: goldilocks-Ada, with the light
   agent that chat will reuse, comes after M4 and before M5.
2. D7's private reference data and scoring definition live in the private `ddmms/goldilocks`; evaluation runs build
   LangSmith datasets from there. This repository holds only public tasks.
3. LICENSE: BSD-3-Clause, "Copyright (c) 2026, UKRI Science and Technology Facilities Council". Code carried over
   from `stfc/goldilocks-agent` keeps its notice ("Copyright (c) 2026, Junwen Yin") in `NOTICE`; each carried file
   cites its source commit (D13).
4. Phonon routes for task 1: Quantum ESPRESSO by DFPT (ph.x, q2r.x, matdyn.x); VASP by finite displacements
   (aiida-phonopy over aiida-vasp, with D53's LO-TO correction); **CP2K has no phonon route** in the first
   version; **CASTEP is decided when its route is built**. D53's rule applies to the phonon routes that exist.
5. Division of labour with goldilocks-dft: "goldilocks-dft generates parameters; it does not execute, so it does
   not need aiida-phonopy; only the agent needs the AiiDA plugins", and "put the translation layer into dft".
   goldilocks-dft returns plain data: parameters with sources, phonon supercell and displacement settings,
   Born-charge settings, and parameter tables shaped for each AiiDA plugin. It imports no AiiDA package and runs
   nothing. Every AiiDA plugin (aiida-quantumespresso, aiida-vasp, aiida-cp2k, aiida-castep, aiida-phonopy,
   aiida-mlip) and every execution lives in this repository. Overturned in part by owner's decision 28:
   goldilocks-dft's mMACE ranking of magnetic orderings, given as advice.
6. Skill scripts in D29's sandbox may use the network by default (owner's choice over Claude's recommendation of
   deny-by-default). D29's other limits stand.
7. Local MLIP calculations through aiida-mlip need no approval of their own; they count against the plan card's
   caps (jobs, wall time), and going beyond a cap asks, as D25 does for HPC jobs.
8. User-interface languages: keep all five (English, French, German, Chinese, Italian). UI translation string files
   are the one exception to the English-only rule; everything else stays English.
9. DFT GUI (D12): settings forms are generated from goldilocks-dft's published capabilities, so both GUIs always
   show the same settings; the structure, magnetic-orderings and bundle cards are ported from goldilocks-core's
   `web/` components and adapted (same copyright holder, BSD-3-Clause; each ported file cites its source commit).
10. AiiDA panel (D12; 2026-11-28): organised by task and by what the user has to do, not by AiiDA plugin. Three tabs:
    - **Jobs**: one row per task (its group, M5), in four sections: *needs you* (a plan card or D26 edit awaiting an
      answer, a job in "needs check", a failed step waiting for the user after D9.7's two repairs), *running* (queued
      or running, with the scheduler's state), *failed*, and *done* (folded by default). A run here is one plan run,
      the approved plan on its background thread (D34). A task whose runs and cards fall in different sections has
      its row in the first of them, in the order above. Each run and each AiiDA process, with its own state and the
      provenance, is in the task's details. Filters by code, computer and section; search. "Needs check" is labelled
      as such inside *needs you* and never shown as failed; until the start-up catch-up (M8) has reconciled a run,
      the run shows as "checking", not as its last known state.
    - **Codes and computers**: one row per code: its AiiDA plugin and version; its Codes (one per code version); the
      computers it is set up on, each with its test job's result; pseudopotential families (Quantum ESPRESSO) or the
      POTCAR library (VASP, M21); the registry's route status (implemented, validated, not integrated; M9). A Code
      whose `prepend_text` the user edited beyond what the wizard wrote is marked "customised".
    - **Doctor**: the doctor's checks (M5). A failed SSH transport is reported by its cause (host key verification
      failed, passphrase needed, public key refused, connection refused, timed out, host not found), taken from the
      transport's error, never by reading key files.

    The macOS app also shows a system notification when a run pauses for the user or ends, the moments at which
    D34.3 sends a card; a round's decisions gathered on one card (D34.5) raise one notification. It is a typed event
    of M2's one notifier (hook 18). A Dock badge counts the tasks in *needs you* (M8, M17). D17.4's "job finished"
    card stays. This brings forward the desktop notice of the roadmap's T06-05 (notifications outside the app, "soon
    after the first version"), for the macOS app only; T06-05's email and team-chat messages still wait. T06-05's
    default still holds, on the reason the roadmap gives ("in line with D48's opt-in rule"): by default a notice
    carries no material names. A task's name can be one, so by default a notification shows the run's new state,
    with no task name and no results; a D51 preference, off by default, adds the task's name (M12). D48 itself, on
    traces sent to outside services, is not touched: macOS shows the notification on the user's machine.

    Proposed by Claude, chosen by the owner: "I agree with your design", then, on the four points taken from Orca, "I
    want all of 1 to 4". The owner had asked whether the AiiDA tool would have a tab per plugin
    (aiida-quantumespresso, aiida-vasp, aiida-castep). Not taken, on Claude's reasons: one task often spans plugins
    (aiida-phonopy over aiida-vasp; an MLIP pre-screen before DFT), parameter forms per plugin would break D37, and
    the codes after Quantum ESPRESSO arrive only in M21 to M23. The four points (sections by what needs the user, an
    explicit unconfirmed state, system notifications, and per-agent rows and SSH errors in its settings) take their
    design from stablyai/orca 1.4.272 (MIT), whose macOS arm64 build's interface strings Claude read on 2026-11-28.
    No code is taken (D23). For choosing the four points, no further reason recorded.
11. VASP's POTCARs (2026-11-29): the user gives the path of their own POTCAR library on their machine, as a setting
    (M21). Owner, answering S8's question of where the POTCARs live: "The user gives their own local POTCAR path; this
    setting should be added to settings." No reason recorded. Claude's notes, from S8
    (`spikes/S6a-S9-desk-checks.md`): aiida-vasp 5.1.0 writes each job's POTCAR from the POTCAR nodes in the local
    AiiDA profile and cannot use the cluster's files, so M21 imports the library at that path into the profile as an
    aiida-vasp POTCAR family; in the container the path is a mount. The POTCAR files then sit in the AiiDA repository
    on the user's machine and are never exported. For VASP's POTCARs this answers the spec's Concerns line ("point the
    agent at the codes and potentials installed on their HPC system (D22)") and replaces the code-review candidate
    "POTCARs on the HPC side"; D22, and "neither the container nor the app may ship ... VASP's POTCAR files", hold on
    their own reasons.
12. VASP's POTCARs in exports and recordings (2026-11-29; hook 4, risk 9). Proposed by Claude after S8
    (`spikes/S6a-S9-desk-checks.md`), chosen by the owner: "Agreed."
    - POTCAR files, which live only in aiida-vasp's PotcarFileData nodes, are never exported: the export leaves out
      that node type.
    - A research record with VASP outputs carries the flag "licensed": the export warns the user and does not block.
      The flag is for the POTCAR headers in every VASP job's retrieved OUTCAR. Whether they are licensed content
      Claude could not judge (it did not read VASP's licence terms), so the user decides whether to share.
    - VASP recordings committed to this repository (M21's replay tier) have the POTCAR header blocks removed from
      OUTCAR, and a check fails on a committed file that contains `VRHFIN`, `TITEL` or `End of Dataset` (M21).

    Claude's reasons: the first rule is not in doubt; for the second, only the user can judge their own licence; for
    the third, the repository is public and the strict rule costs little.
13. The plugins' own monitors may stop jobs (2026-11-29). **This overturns part of D17.6** (see Supersedes, above):
    "No job is killed early" and "but not to stop it" no longer hold for the CalcJob monitors a code's AiiDA plugin
    provides. Owner, answering S9's finding that every monitor AiiDA and the plugins provide stops the job: "Use the
    built-in ones; killing jobs is allowed." No further reason recorded.
    - D17.6's "Goldilocks writes no monitoring code of its own" stands, so monitors of our own stay out of the first
      version, and D17.6's rejection of "monitors of our own that end a diverging job early" stands.
    - Claude's reading of "the built-in ones", from S9 (`spikes/S6a-S9-desk-checks.md`): aiida-quantumespresso's
      `quantumespresso.accuracy_stuck` on pw.x jobs (M9), and aiida-vasp's `vasp.stdout` and `vasp.loop_time`, which
      `VaspWorkChain` attaches by default (M21). aiida-core's `core.always_kill` is a demonstration and is not used.
    - After `accuracy_stuck` stops a pw.x job, `PwBaseWorkChain`'s handler restarts it from the stopped job's folder: a
      relaxation with a smaller `IONS.upscale`, any other calculation (SCF, NSCF, bands) with its inputs otherwise
      unchanged (aiida-quantumespresso 5.1.0, `workflows/pw/base.py:607-645`). A stuck SCF can therefore be stopped
      and sent again up to the work chain's `max_iterations` (5 by default) before the step fails and D9.7's repairs
      begin.
    - Premises (AGENTS.md):
      - D39 still holds, on the owner's reason (caching on by default; no further reason recorded). A stopped job ends
        with exit 150 (`STOPPED_BY_MONITOR`), which invalidates the cache (Claude's reading of aiida-core 2.9.4,
        `engine/processes/calcjobs/calcjob.py:550`), so it is never reused.
      - D17.1 to D17.5 still hold, on Claude's reasons: they rest on reacting as soon as a job ends and on AiiDA being
        the one record of what ran, not on jobs running to their end. The watcher wakes for a stopped job as for any
        job that ends.
      - D9.7 still holds, on Claude's proposal, to which the owner did not object (no reason recorded for it): the
        plugin's handlers come first, the restarts above included, then at most two repairs computed by code. No
        `VaspWorkChain` handler names exit 150; M21 checks what aiida-core's restart does with it.
      - A monitor input changes a job's hash (S2), so jobs of one kind carry the same monitors, or none hits the
        other's cache.
14. MLIP phonons are in the first version (2026-11-29). Owner, answering whether they enter now that aiida-mlip's main
    has them (`mlip.ph`; "aiida-core and aiida-mlip versions"): "MLIP phonons go into the first version" (the owner's
    words, in English). No reason recorded.
    - What it adds: a phonon tool in the MLIP module through `mlip.ph` (M11), open to any plan (D9.3). Its settings
      (supercell, displacement, q-points) are typed MLIP settings with defaults and ranges in code, each default naming
      its source (D37 as amended; AGENTS.md rule 2); its force constants are kept (hook 3).
    - Premises (AGENTS.md):
      - D43 still holds, on the owner's reason and Claude's reasons; its known cost ("what it lacks, such as phonons,
        waits for it") is met.
      - D53 still holds, on Claude's reasons (Claude's proposal, chosen by the owner; no reason of the owner's
        recorded). It covers "phonons in any plan". `mlip.ph` takes no Born charges or dielectric tensor (aiida-mlip
        `calculations/phonon.py` at `0a7becb`), so the MLIP route cannot apply the LO-TO correction, and its card and
        report say "LO-TO correction not applied" (Claude's reading; M11).
      - Owner's decision 4 still holds (no reason recorded for it): it names task 1's DFT phonon routes, and MLIP
        phonons are an MLIP tool, not one of them. The owner named no task for them.
      - The code-review row "Band YAML renderer" (drop; "no MLIP phonons") loses its reason. It stays dropped, since
        Post Analysis's phonon analysis draws phonons for every route; M11 checks that it reads janus-core's output
        (Claude's reading).
      - S5 ran no phonons; M11 tests them on the version pinned then.
15. M1's open points (2026-11-29). Proposed by Claude on #28, #29 and in the conversation, chosen by the owner: "I
    agree with your suggestions." (Translated from Chinese by Claude.) No reason recorded.
    - Side-effect classes (#28): writing a draft or a file in the task's folder (`writes_local`) needs no approval.
      The class covers only those, as #28's question named them. Installing a skill or adding a skill source (D5),
      keeping a skill draft as a custom skill or submitting it (D44), and changing the user's memory or settings
      (D51) are the user's actions, not `writes_local` (Claude's reading of the question, written after the review
      of #28). A DFT job on the user's own machine (D47) declares `submits_to_cluster` and goes through D25's plan
      approval like an HPC job; owner's decision 7 frees only local MLIP jobs.
    - Results (#29): every result number whose unit is not `1` is a Value with an evidence kind (hook 7); plain
      numbers are left to counts, indices and ratios.
    - D27 (M1's catalogue): the catalogue is built as D27 decides. Whether to revisit D27 on S1b's finding that its
      revisit condition is met if read literally (`spikes/S1b-qwen-routing.md`) is decided in M6's PR, where the review
      of #11 placed it.
    - Token counts (M1's budget check and output caps): `budgets.py` counts with Qwen's tokenizer, fetched at test time
      with a checksum and kept out of the repository (AGENTS.md, rule 1). At run time the output cap is counted with a
      conservative character estimate, which the check compares with the tokenizer, so chat and Ada take no new
      run-time dependency.
    - "No second call after an error" (M1): the dispatch path never calls a tool again by itself after an error and
      never retries a side-effecting tool. The model's one rewrite (D9.9) is a new call through the same path.
    - Premises (AGENTS.md):
      - D10 still holds, on the owner's reason ("I want a tool, where needed, to have its own GUI inside this app")
        and on the amendments Claude proposed, to which the owner did not object. Its approval rule named no class for
        writing drafts and files in the task's folder, and this item names one; a tool with no declared class still
        needs approval.
      - D25 still holds, on Claude's reasons, chosen by the owner: a local DFT job joins the HPC jobs it approves once
        per plan, within its caps. D25.5's "no confirmation of intent" is why `writes_local` asks nothing (Claude's
        reading).
      - D5, D44 and D51 still hold, since `writes_local` leaves out the changes they keep for the user. D5 holds on the
        owner's call: "C. Skills must be provided by us or by the user." (Translated from Chinese by Claude.) No
        reason recorded. D44 and D51 hold on Claude's reasons, chosen by the owner: changes that applied by themselves
        would make the agent's behaviour drift between runs (D44); limited to preferences the user can see and edit,
        memory cannot quietly steer scientific choices (D51).
      - D27 still holds, on Claude's reasons, chosen by the owner, until M6's PR answers S1b's finding.
      - D11 still holds, on Claude's reasons, chosen by the owner: the size budgets are checked in CI with the target
        model's tokenizer; only the run-time count of the output cap is an estimate.
      - D20 and D21 still hold, on the owner's call (D20) and on Claude's reasons, chosen by the owner (D21): nothing
        shipped changes, since only the check fetches the tokenizer.
16. Operational quantities (2026-11-29). Proposed by Claude on #29, chosen by the owner: "OK." (Translated from
    Chinese by Claude.) A result number about running the work rather than about the material, such as a job's wall
    time, core-hours or memory, declares its unit with `operational=True` and may stay a plain number with that unit:
    decision 15's rule that a result number whose unit is not `1` is a Value does not apply to it. It still declares
    its unit (D10), and review watches the mark for misuse. Claude's reason, chosen by the owner: no evidence kind fits
    such a number. No reason of the owner's recorded.
    - Premises (AGENTS.md):
      - Decision 15's rule on results still holds for every other result number, on the owner's choice (no reason
        recorded).
      - D10 still holds, on the owner's reason and on the amendments Claude proposed, to which the owner did not
        object: every number a tool returns carries its unit.
      - Hook 7 ("every result value carries an evidence kind") still holds, on Claude's reading that an operational
        quantity is not a value of the material; the roadmap records no reason for its hooks.
17. Optional arguments are converted (2026-11-29). Proposed by Claude on #30, chosen by the owner: "Go with your
    suggestions." (Translated from Chinese by Claude.) No reason recorded. An optional field, whose only other value is
    null, gets the same JSON-type conversion as a required field: "1.5" for an optional number in eV becomes 1.5. A
    union of two or more possible values, such as a number or a string, still gets none (M1, below).
    - Premises (AGENTS.md):
      - D10 still holds, on the owner's reason and on the amendments Claude proposed, to which the owner did not
        object: conversion stays between JSON types, never between units.
      - M1's "never under `anyOf`" still holds for unions of two or more values, on its reason from the code review of
        ToolUniverse, whose conversion took the first branch that changed a value ("366" became 366 where a string was
        allowed); an optional field has one such value (Claude's reading).
18. A choice between objects in a tool's arguments carries a label (2026-11-29). Proposed by Claude on #30, chosen by
    the owner: "Go with your suggestions." (Translated from Chinese by Claude.) In a tool's input, a union that includes
    an object is a discriminated union: each branch carries a field, such as `op`, whose value names it. The registry
    refuses a tool whose input has a choice between objects without one. Claude's reason, chosen by the owner: a
    refusal can then name the branch and the wrong field. No reason of the owner's recorded.
    - Premises (AGENTS.md):
      - D10 still holds (Pydantic arguments, "did you mean" hints for a small model), on the owner's reason and on the
        amendments Claude proposed.
      - M3's "typed operation union" (Structure Builder) still holds, on Claude's resolution in this plan: the
        operations become a union discriminated by a label field. D15 names the operations, not their schema, so it is
        not touched.
19. A registry tool's arguments: the Pydantic model defines and checks them; LangChain gets their JSON schema
    (2026-11-29). Proposed by Claude in the conversation, chosen by the owner, who answered Claude's explanation with
    "ok" (the owner's word, in English; Claude reads it as agreement). A registry tool is a LangChain tool whose
    `args_schema` is its input model's JSON schema as a dict, and the dispatch path checks the arguments with the
    input model (`check_arguments`). Claude's reason, chosen by the owner: LangChain then neither validates first, in
    its lax mode, nor answers a slip in its own words. No reason of the owner's recorded.
    - Premises (AGENTS.md):
      - D10 still holds, on the owner's reason and on the amendments Claude proposed, to which the owner did not
        object: tools are Python, LangChain tools with Pydantic arguments, and there are no pure-JSON tool descriptors,
        since the JSON schema is generated from the model, never written by hand.
20. A labelled union is converted in the branch its label names (2026-11-29). Proposed by Claude on #30, from the
    review's finding, chosen by the owner, who picked "Convert as usual (recommended)" (translated from Chinese by
    Claude). In a tool's arguments, a labelled union (decision 18) gets the same JSON-type conversion as an object
    outside a union, in the branch its label names: `{"op": "strain", "percent": "1.5"}` becomes 1.5. With no label,
    or a label that names no branch, nothing is converted, and the refusal names the label. Decision 17's "a union of
    two or more possible values ... still gets none" no longer covers a labelled union. Claude's reason, chosen by the
    owner: the label picks the branch, so the reason against conversion under a union does not apply, and decision 18
    labels every choice between objects, so M3's operations would otherwise get no conversion at all. No reason of the
    owner's recorded.
    - Premises (AGENTS.md):
      - Decision 17 still holds for an optional field, on the owner's choice (no reason recorded); its last sentence
        now covers only unions with no label.
      - M1's "never under `anyOf`" still holds for unions of two or more values with no label, on its reason from the
        code review of ToolUniverse, whose conversion took the first branch that changed a value ("366" became 366
        where a string was allowed). A labelled union is written `oneOf` with a discriminator, and conversion starts
        only once the label has named one branch (Claude's reading).
      - D10 still holds, on the owner's reason and on the amendments Claude proposed, to which the owner did not
        object: conversion stays between JSON types, never between units ("1.5 %" is still refused).
      - Decision 18 still holds, on Claude's reason, chosen by the owner: a refusal can name the branch and the wrong
        field. Inside a branch it now also gives "did you mean" and the hints (review of #30).
      - M3's "typed operation union" still holds, on Claude's resolution in this plan: its operations are converted in
        their branch.
21. A paused tool runs again from its start when the run resumes (2026-11-29). Proposed by Claude on #31, chosen by
    the owner: "Yes." (Translated from Chinese by Claude.) No reason recorded. When a paused run resumes, LangGraph runs
    the paused tool's body again from its start (spike S4). That second run is not a retry by the dispatch path
    (decision 15), provided that:
    - a tool whose catch-up is not `run_again` does nothing with an effect before its `interrupt()`;
    - each tool call runs as its own task, as create_agent and Deep Agents run them. A plain ToolNode given several
      calls in one message runs a sibling call that had finished again on resume; `tool_node`'s docstring says so.
    - Premises (AGENTS.md):
      - Decision 15's "no second call after an error" still holds, on the owner's choice (no reason recorded): the
        second run resumes a paused call; it does not follow an error.
      - D17.1 still holds, on Claude's reasons, chosen by the owner (it reacts as soon as a job ends; AiiDA keeps the
        record of every job): a subgraph submits in one node and pauses in the next for the same fact, and this
        decision asks the same of a tool's body.
      - D10's catch-up classes still hold, on the owner's reason and on the amendments Claude proposed, to which the
        owner did not object: `run_again` is the catch-up of read-only tools, which have no effect to repeat, and
        every other class keeps its effects after the pause.
22. Budgets at run time (2026-11-29). Proposed by Claude on #32, chosen by the owner, who answered its question g
    with "budgets.toml inside the package is fine" and its question h with "Keep it." (Translated from Chinese by
    Claude.) No reason of the owner's recorded.
    - `budgets.toml` ships inside the shared package (`packages/workbench/src/goldilocks_workbench/budgets.toml`), not
      at the repository root, and the forms read it at run time through `importlib.resources`. Claude's reason, chosen
      by the owner: a file at the root reaches neither the wheel nor the container image nor the app's installed
      backend. The layout below and REVIEW.md's category-4 path (`**/budgets.toml`) follow it.
    - The output cap stays 1,200 (D10) and is counted at run time by the conservative estimate (decision 15): a
      text-heavy result gets about 420 of the tokenizer's tokens under it, an array of numbers the full 1,200. The
      question said about 500; measured afterwards, the estimate runs 2.8 times the tokenizer on the predecessor's DFT
      settings explanation (`spikes/S1/predecessor/fixtures/explain.json`) and 1.6 to 1.7 times on its structure and
      inspection results. Claude's reason, chosen by the owner: S1b kept the cap for the history budget, not for
      accuracy, and a count that is never low keeps that budget safe.
    - Premises (AGENTS.md):
      - D10 still holds, on the owner's reason and on the amendments Claude proposed, to which the owner did not
        object: the cap is still 1,200 tokens, and no result goes over it, since the estimate never counts fewer
        tokens than the tokenizer on the check's corpus.
      - D11 still holds, on Claude's reasons, chosen by the owner: CI checks the budgets with the target model's
        tokenizer.
      - Decision 15's token counts still hold, on the owner's choice (no reason recorded).
      - D20 and D21 still hold, on the owner's call (D20) and on Claude's reasons, chosen by the owner (D21): the wheel
        gains one small TOML file, and nothing is installed or shipped differently.

23. goldilocks-dft's records live in goldilocks-dft (2026-11-29). **This overturns D18.5's placement and D22's
    placement clause** (see Supersedes, above). The rename to goldilocks-dft, the carrying in of goldilocks-ml's code
    and the other changes on goldilocks-dft's side are recorded in goldilocks-dft, `changes/2026-11-29-goldilocks-dft/`
    (intent open as junwen94/goldilocks-dft#1, "Where these records live"), not in ddmms/goldilocks. goldilocks-core
    and goldilocks-ml are frozen: read as sources, not edited. Proposed by Claude in the goldilocks-dft session; the
    owner chose it from three options that Claude laid out (goldilocks-dft's own records; ddmms/goldilocks, as D18.5
    says; a cross-repository record there with goldilocks-dft's records beside it), as Claude recommended. After
    reviewers pointed out that D22's clause "This goes into the cross-repository record that D18 calls for, in
    `ddmms/goldilocks`" places goldilocks-dft's work there too, the owner chose, as Claude recommended, that it is
    overturned too, and chose that this plan records the overturning, as decision 13 did for part of D17.6. No reason
    of the owner's recorded. Claude's reasons, given with the option the owner chose: v4-process D1's own reason, that
    AI review checks a PR against its spec and plan, and that is simplest when the records and the code share a
    repository; goldilocks-dft is public, so the reasons behind its physics rules can be public; with goldilocks-core
    and goldilocks-ml frozen, only goldilocks-dft's code changes. For D22's clause, Claude's reason, given with the
    option: otherwise two accepted decisions would contradict each other.
    - Premises (AGENTS.md):
      - v4-process D1 still holds, on Claude's reasons, accepted by the owner (AI review checks a PR against its spec
        and plan, which is simplest when records and code share a repository). With goldilocks-core and
        goldilocks-ml frozen, the change touches only goldilocks-dft, so its records are not cross-repository
        (Claude's reading, in goldilocks-dft's intent). The edits it causes elsewhere (this decision and, later, this
        repository's goldilocks-dft client, pin and fixtures; `ROADMAP.md` and `ops/rollback.md` in
        ddmms/goldilocks) are separate changes, each under its own repository's rules.
      - D18.1, D18.2 and D18.4 still hold, on the owner's calls (no reason recorded). With goldilocks-core and
        goldilocks-ml frozen and still published, goldilocks-dft is a new package beside goldilocks-core, and
        goldilocks-ml's code is carried in rather than moved (Claude's reading). AGENTS.md's rule 7 and the README,
        which called goldilocks-dft the renamed goldilocks-core, now say so.
      - D18.3 still holds, on its recorded reason (it answers the owner's question: core's package already ships the
        GUI). The component-library build can be dropped in goldilocks-dft; goldilocks-core keeps it.
      - D22 still holds apart from its placement clause: the owner chose the codes and the per-code plugins (no
        reason of the owner's recorded), on Claude's reasons (code by code, and the plugins over the AiiDAlab apps),
        and on the owner's words on where parameters come from ("four sources, ml, heuristic, human, llm").
      - D37 still holds, on the owner's call (no reason recorded). Its known cost, that "D18's cross-repository
        record" has to cover the settings the four codes need, now falls to goldilocks-dft's records.
      - D52 and D53 still hold, on Claude's reasons (Claude's proposals, chosen by the owner; no reason of the owner's
        recorded): a run can end in another ordering, and D7's and D32's ranking depends on it (D52); supercell
        phonons miss the LO-TO term near Gamma (D53). Neither rests on where the record lives. Their notes marked
        "D18's record" (moment units for each code; each code's settings for the extra calculation) now point to
        goldilocks-dft's records. D52's facts name the +1/-1 pattern of goldilocks-core's PR #310; that pattern now
        comes from goldilocks-dft's enumeration (dependency 4).
      - D15's magnetic-orderings amendment still holds, on the owner's decision of 2026-11-24 ("Use spinforge",
        junwen94/goldilocks-core#308) and on Claude's reading of D18 that the enumeration lives in goldilocks-dft.
        #308 is open in a frozen repository, so goldilocks-dft's records carry that decision (its intent carries,
        redesigns or drops core's open issues and PRs).
      - D16 still holds, on Claude's reasons, chosen by the owner (Goldilocks's main line; a ready baseline; results
        that improve the rules directly). With goldilocks-core frozen, the rules it improves are goldilocks-dft's,
        which D44 already names (Claude's reading). D44 still holds, on Claude's reasons, chosen by the owner (no
        draft applies by itself); whether its "change only through D16's rule studies" binds goldilocks-dft's own
        first rules is for goldilocks-dft's records.
      - The spec's Concern "Name clash (resolved by D18)" is resolved in goldilocks-dft only: a frozen
        goldilocks-core's `web/package.json` keeps the name `goldilocks-workbench`, which is private and was never
        published. The Concern "What D18's cross-repository record must carry", and this plan's "goldilocks-dft
        dependencies", are input to goldilocks-dft's records.
      - The intent's Affected line on goldilocks-core ("Whether core has to change is not yet known") and its
        question "Does any of this need changes in `goldilocks-core`? If so, that part gets its own cross-repository
        record in `ddmms/goldilocks` (D1)" are answered: a frozen goldilocks-core gets no change; goldilocks-dft
        takes the work.
      - Dependencies 4, 5 and 22 named goldilocks-core's PRs #310 and #302 to #304 and #300 and its issue #258, which
        a frozen goldilocks-core will neither merge nor resolve. The needs still hold, and goldilocks-dft's records
        decide how it meets them; Risk 1's safe degradations now wait for the dependencies, not for #310 and #258
        (Claude's reading).
      - Dependency 21 and the carry-over's core pin ("0.3.3, then goldilocks-dft") rested on goldilocks-core changing
        until M20. With goldilocks-core frozen, every row beyond row 1 arrives only in a goldilocks-dft release, so
        until the Workbench moves its pin to goldilocks-dft, rows 2 to 20 take their "If late" column. Rows 5 and 6
        are needed at M6, and row 2 at M9. When the pin moves (at M20, as the row says, or earlier) is open for the
        owner, with goldilocks-dft's records; row 21 says so.
      - Risk 12 ("Two DFT GUIs drift") still holds, on the owner's call in D18.2 (no reason recorded): goldilocks-dft
        keeps its GUI. goldilocks-core's GUI stays published but frozen.
      - Dated lines are not edited: the plan's fact "D18's and D40's records are not written" (2026-11-26), and S3's
        note that its per-step wall time is "an item for the dependency list that feeds D18's record"
        (`spikes/S3-submission-key.md`). That item has no row yet; junwen94/goldilocks-workbench#24 tracks it, and it
        goes to goldilocks-dft's records from there.
24. Chat and Ada keep cut results in memory for now (2026-11-29). Proposed by Claude on #34, chosen by the owner:
    "acceptable until chat's and Ada's own milestones" (the owner's words, in English). No reason of the owner's
    recorded. When an output cap cuts a result, the dispatch path keeps the full result in the store its runner gives
    (M1). Until goldilocks-chat's milestone (M18) and goldilocks-Ada's (the ada plan) decide otherwise, chat and Ada
    give it a `MemoryStore`: the full results stay in the process's memory, and nothing reads them yet. A reader on
    the shared chat instance would have to be scoped to the user. The agent keeps its full results in the task's
    folder, with its tasks. Claude's reason, given with the question, chosen by the owner: chat and Ada have neither
    AiiDA nor a task's folder.
    - Premises (AGENTS.md):
      - D10's "full results stay in AiiDA or the task's folder" cannot hold for chat and Ada, which have neither;
        this decision says where theirs stay until their milestones. For the agent, D10 still holds, on the owner's
        reason and on the amendments Claude proposed, to which the owner did not object.
      - D51 still holds, on Claude's reasons, chosen by the owner (limited to preferences the user can see and edit,
        memory cannot quietly steer scientific choices; evaluations stay reproducible): a `MemoryStore` is not user
        memory in D51's sense, since nothing reads it, the model never sees it, and it does not outlive the process
        (Claude's reading).
25. One PR per milestone (2026-11-29). The owner: "Right now one milestone has too many PRs; from now on, one milestone
    is one PR." (Translated from Chinese by Claude.) "How each PR works", below, no longer lets a milestone be split
    into several PRs of under ~800 changed lines; each milestone is one PR, whatever its size. M1 was split into six
    (#28 to #32 and #34) before this decision; the rest of M1 is one more PR (Claude's reading of "from now on"). The
    ada plan's "How each PR works", which follows this plan's, changes with it.
    - Premises (AGENTS.md):
      - The ~800-line limit came with this plan's first version, written by Claude and accepted by the owner
        (1b56b97); no reason was recorded for it.
      - v4-process D11 and D17 still hold, on their own reasons: each PR still has its description, its high-risk
        categories and the pasted check output, and the owner still reviews and merges each one.
26. goldilocks-dft has no GUI of its own (2026-11-29). **This overturns D18.2** (see Supersedes, above).
    goldilocks-dft ships no browser GUI: it is an engine reached over HTTP and through its command line, and this
    repository's DFT GUI (D12) is the one GUI for it. goldilocks-core 0.3.3's GUI stays published, frozen with it. This
    takes up the option D18 rejected, "core drops its GUI and becomes an engine only", with the cost D18 recorded for
    it: "users who install only core would lose the GUI". It is dft D13 in goldilocks-dft's spec, still a draft
    (junwen94/goldilocks-dft#2, read at `d97f296`). The owner chose it there from three options that Claude laid out
    (a GUI after the engine, in a later 0.x release, which Claude recommended; a GUI in 0.1.0; no GUI), and chose that
    this plan records the overturning now. No reason of the owner's recorded.
    - Premises (AGENTS.md):
      - D18.3 still holds, on Claude's reading: there is nothing to embed, and D12's part 2 (the owner's call) had
        already chosen not to embed. Its recorded reason, the answer "It already is" to the owner's question "can't
        the frontend be included in goldilocks-core?", now describes goldilocks-core 0.3.3 only.
      - D12 still holds, on the owner's choice (part 1 proposed by Claude; part 2 the owner's call; no reason of the
        owner's recorded). Its Revisit-if ("this repository's DFT GUI and core's own drift apart, or keeping this GUI
        in step with core's capabilities costs more than mounting core's GUI would") can no longer be met through
        goldilocks-dft, which has no GUI to drift from or to mount. Read literally, it and D18's Revisit-if will be met
        through goldilocks-core 0.3.3's frozen GUI once the pin moves, since the two will differ. Claude's reading,
        for the owner: they call for no change, since mounting a frozen GUI is no option and that GUI leaves the
        website at M19.
      - D18's Revisit-if ("the two DFT GUIs drift apart in ways users notice"), the spec's Concern "Two DFT GUIs" and
        risk 12 lose a second GUI that is kept in step: goldilocks-core 0.3.3's stays published but frozen, and
        goldilocks-dft has none. Risk 12 is resolved as a maintenance risk (Claude's reading). goldilocks-core 0.3.3's
        frozen GUI, which
        the predecessor's site embeds until M19 (D13.2), will differ from this one once the pin moves (Claude's
        reading); risk 12 says so.
      - Decision 9 still holds, on the owner's choice (no reason recorded). Its stated purpose, "so both GUIs always
        show the same settings", has no second GUI to serve. Settings forms generated from goldilocks-dft's published
        capabilities still keep this GUI in step with goldilocks-dft (Claude's reading). The structure,
        magnetic-orderings and bundle cards are still ported from goldilocks-core's `web/`, frozen at the commit each
        ported file cites (AGENTS.md, rule 1), and move to goldilocks-dft's data with the pin (decision 27).
      - Decision 23's premises that D18.2 and risk 12 still hold, and its line on D18.3's reason, no longer hold. Its
        lines on the component-library build and the name clash hold trivially: goldilocks-dft has no `web/` (dft D4,
        D13), so there is nothing to drop and no package name to clash.
27. What goldilocks-dft's draft spec changes for this plan (2026-11-29). The owner chose, in goldilocks-dft's spec
    (junwen94/goldilocks-dft#2, a draft, read at `d97f296`), how goldilocks-dft is written, its API, its first release
    and its scope, and chose that this plan records what follows from them now. dft D4: the owner's calls, against
    Claude's recommendations for its parts 1 to 3, and Claude's recommendations, chosen by the owner, for parts 4 and
    5. dft D6 to D9, D11, D12 and D14 to D19: Claude's proposals, chosen by the owner. dft D10: the owner's call,
    against Claude's recommendation to move the ranking to this repository. No reason of the owner's recorded. Where
    this plan has to choose, the choice is marked as Claude's reading.
    - **The pin (dft D9).** goldilocks-dft 0.1.0 is aimed at M9: Quantum ESPRESSO through its new API, with rows 2, 4
      to 9, 11 (its warning) and 15. The pin moves from goldilocks-core 0.3.3 to goldilocks-dft before M9 (dft D9),
      in a PR of its own (the heading before M9) as soon as 0.1.0 is released, whether before or after M9 is due
      (Claude's reading of "when exactly is for its plan"). If 0.1.0 is not released when M9 is due, that meets dft
      D9's Revisit-if ("M9 arrives before 0.1.0 is ready") and goes to the owner, who decides whether M9 starts on
      the interim route: row 2's fallback covers pw.x inputs without a Hubbard U or a band path only (S3), so M9's
      bands, DOS, phonon and +U parts and their proof would be held until the pin moves. The same goes to the owner
      if M6 needs values set by the model that row 5's fallback cannot give (the rest of dft D9's Revisit-if). Until
      the pin moves, rows 2 to 20 take their "If late" column, and
      "goldilocks-dft" in M3 to M8 and in the ada plan's A1 to A5 means goldilocks-core 0.3.3. This settles, for the
      owner, the timing decision 23 left open (before M9); the exact step is Claude's reading.
    - **What moves with the pin.** The client, written against the new API (dft D8); the DFT module's error and draft
      handling; the review, bundle and magnetic-orderings cards and the settings-form generator (decision 9);
      Structure Builder's orderings; M5's pseudopotential families and resource estimate; M6's list of settings; the
      recorded fixtures and the replay tier's recordings, made again against goldilocks-dft, whose outputs may differ
      (dft D4); and goldilocks-dft's recorded responses, which join `tools/checks/budgets.py`'s corpus so that the
      output cap's estimate is checked on them (decision 22).
    - **Ada moves with the pin.** Ada's first version, A1 to A5, comes before M5 and submits goldilocks-core 0.3.3's
      bundle (dft D9's known cost). When the pin moves, Ada moves with it: A4's bundle handling (the manifest and
      sha256 checks, the `job` record on the card, the fetch list, A-2's mapping, A-3's drift test) moves onto
      goldilocks-dft's bundle, designed anew (dft D8, D11). Asked by Claude, chosen by the owner: "Ada moving with it"
      (the owner's words, in English), over a second pin on goldilocks-core 0.3.3. Claude's reason, given with the
      question, chosen by the owner: this repository has one pin and one client (M3), and a second would need a
      second client. No reason of the owner's recorded. A-1 now states the need without naming an engine.
    - **The API (dft D8).** goldilocks-dft's HTTP API is designed anew, published as OpenAPI with typed errors, and
      goldilocks-core's 0.3.x API is not kept. Row 1's "keep the 0.3.x HTTP API" stood for every 0.3.3 capability the
      Workbench uses (Claude's reading of dft D8). dft D8 designs the new API for rows 1 to 21 and A-1 to A-3, and dft
      D16 meets row 1 and A-1 "by their counterparts in the new API", so row 1 now lists those capabilities as needs,
      which goldilocks-core 0.3.3 meets until the pin moves.
    - **Written anew (dft D4).** No file comes from goldilocks-core or goldilocks-ml, and goldilocks-dft's outputs may
      differ from goldilocks-core 0.3.3's, each difference a category-1 change. Decision 23's reading that
      goldilocks-ml's code "is carried in rather than moved" no longer holds.
    - **The command and the server (dft D6, D19).** goldilocks-dft's command is `goldilocks-dft`, not `goldilocks`.
      Its first version runs as a local, single-user server that listens on localhost and requires a token generated
      at each launch, as D21.6 does here. The carried starter runs goldilocks-core 0.3.3 until the pin moves, then
      `goldilocks-dft`, passing or reading that token.
    - **Scope and goldilocks-core's open work (dft D16, D17).** goldilocks-dft's first version covers rows 1 to 21 and
      A-1 to A-3; row 22's MCP and row 23 come later. Nothing of goldilocks-core's open work is carried: #308 and #310
      (dependency 4) and #258 (dependency 5, widened to row 8) are design inputs, and #302 to #304 (dependency 22)
      come later; #300's typed errors are a design input and come with row 1's new API (dft D16). That answers decision
      23's premise that goldilocks-dft's records decide how dependencies 4, 5 and 22
      are met. junwen94/goldilocks-workbench#24 joins goldilocks-dft's first version when this list adds it.
    - Premises (AGENTS.md):
      - D18.1 and D18.4 still hold, on the owner's calls (no reason recorded): goldilocks-dft succeeds goldilocks-core
        as a new package, D18.1's "renamed" now meaning a successor written anew (Claude's reading), and goldilocks-ml
        is no longer a separate dependency; its ML lives in goldilocks-dft, written anew.
      - D22 still holds, on the owner's choice (no reason of the owner's recorded) and on Claude's reasons (code by
        code, and the per-code plugins over the AiiDAlab apps): all four codes are in the first version. VASP, CP2K and
        CASTEP come in goldilocks-dft 0.x releases before M21, M22 and M23, each with a goldilocks-dft record of its own
        (dft D14), which is not D22's staging; each of those milestones starts by moving the pin to that release
        (Claude's reading).
      - D37 still holds, on the owner's call (no reason recorded): every input setting still comes through
        goldilocks-dft. M9's round-trip and D37 tests run against goldilocks-dft once the pin moves (Claude's
        reading).
      - Owner's decision 5 ("goldilocks-dft generates parameters; it does not execute") still holds in a narrower
        sense (Claude's reading, from dft D10 and dft's Concern "Runs nothing"): goldilocks-dft runs no calculation
        that enters a plan or AiiDA's record, but it does run its mMACE ranking of magnetic orderings, as advice (dft
        D10). dft D10's known cost, Claude's: it "sits uneasily with 'it does not execute'". The plan's "returns plain
        data and runs nothing" is read that way. The magnetic-orderings card labels that ranking as advice, and its
        energies never enter a result, the D36 record, hook 2 or D52's ranking.
      - A plan step that ranks orderings (D7's step 4) runs through aiida-mlip, as D43 has it (on the owner's reason,
        "If all our calculations go through AiiDA, AiiDA's own database stores this", and on Claude's reasons). That
        is Claude's reading in dft D10, and it is not checked: goldilocks-core ranks on a magnetic MACE (mMACE), S5
        ran non-magnetic MACE only, and D41 names MACE through janus-core (on Claude's reasons; the owner's "at this
        stage we only plan to use MACE", no reason recorded). M11 checks that aiida-mlip or janus-core can relax
        magnetic moments; if neither can, and aiida-mlip cannot be extended in time, D43's Revisit-if ("aiida-mlip lacks
        what the five tasks need and cannot be extended in time") is met and goes to the owner.
      - ada D5.5 still holds, on Claude's reasons (ada D5: Claude's proposal, to which the owner did not object), and
        AGENTS.md's rule 6 on D37 (the owner's call): Ada's first version submits goldilocks-core 0.3.3's bundle, and
        goldilocks-dft keeps writing the bundle and `submit.sh` once the pin moves (dft D11).
      - D13.2 still holds, on Claude's reasons, chosen by the owner (the simplest path; its rollback is written down).
        Once the pin has moved, normally before M9, chat's parity (M18) is checked with end-to-end fixtures recorded
        against goldilocks-dft, and the switch (M19) also changes the DFT engine from goldilocks-core 0.3.3 to
        goldilocks-dft, whose values may differ (dft D4). M18, M19 and risk 13 say so.
      - D20 still holds, on the owner's call ("a container as well, and an app as well"; no further reason recorded):
        the image and the app run goldilocks-dft in its own environment, with the command `goldilocks-dft`. On the
        shared chat instance one goldilocks-dft serves every user through chat's server; Claude's reading: it runs
        inside chat's container, reached only by chat's server with the per-launch token, so it is not shared in dft
        D19's sense ("another deployment shares one goldilocks-dft among users"). M18 checks it.
      - D21 still holds, on Claude's reasons, chosen by the owner (the app stays small; the backend updates without a
        new app download): goldilocks-dft's ML inference, with torch, is in its base install (dft D12), which D21's
        long first launch already covers, and its `/ready` reports the download of the models' weights from PSDI
        (dft D18), as row 3 asks.
      - D16 still holds, on Claude's reasons, chosen by the owner (Goldilocks's main line; a ready baseline; results
        that improve the rules directly); its baseline is now goldilocks-dft's first rules (dft D15; Claude's reading).
      - D44 still holds, on Claude's reasons, chosen by the owner (changes that applied by themselves would make the
        agent's behaviour drift between runs). The question decision 23 left to goldilocks-dft's records is answered
        there: goldilocks-dft's change sets its first rules, and D44's "change only through D16's rule studies"
        governs changes after release (dft D15). goldilocks-dft carries the owner's decisions in goldilocks-core #305
        (AFLOW's d-block U values among them); those are VASP PAW values, so under Quantum ESPRESSO they carry row 11's
        warning (dft D15).
      - AGENTS.md's rules 2 and 6, REVIEW.md's item 5 and the README name goldilocks-dft as the source of physics
        values and DFT settings; until the pin moves that source is goldilocks-core 0.3.3, and they now say so.
28. goldilocks-dft's advice ranking overturns, in part, owner's decision 5 and D37's MLIP clause (2026-11-29). **This
    overturns, in part and only for a ranking given as advice, owner's decision 5 ("it does not execute", "runs
    nothing" and "every execution lives in this repository") and D37 (amended)'s MLIP clause ("MLIP calculations
    belong to the Workbench: their settings ... do not go through goldilocks-dft"; the owner's words: "MLIP settings
    do not go through dft [goldilocks-dft]")** (see Supersedes, above). goldilocks-dft keeps ranking magnetic
    orderings by relaxing their moments on mMACE, with its own relaxation settings, as advice on which orderings to
    compute first: not a calculation in a plan, and in neither AiiDA's record nor a result (dft D10,
    junwen94/goldilocks-dft#2, a draft, read at `b694e3b`). The owner chose to keep the ranking in goldilocks-dft,
    against Claude's recommendation to move it to this repository, and, after reviewers showed that it also
    overturns D37's MLIP clause, chose to record it as a partial overturn of both, as Claude recommended. No reason
    of the owner's recorded. Both decisions still hold for everything else, on the owner's calls (no reasons
    recorded). This replaces decision 27's reading of owner's decision 5 "in a narrower sense".
    - Premises (AGENTS.md):
      - D43 still holds, on the owner's reason ("If all our calculations go through AiiDA, AiiDA's own database
        stores this") and on Claude's reasons, chosen by the owner, for every calculation in a plan: the advice
        ranking runs in goldilocks-dft and enters neither AiiDA's record nor a result. A plan step that ranks
        orderings (D7's step 4) runs through aiida-mlip; that is Claude's reading in dft D10, not yet checked, and
        M11's proof checks it (decision 27).
      - D41 still holds, on Claude's reasons, chosen by the owner, on the owner's "at this stage we only plan to use
        MACE" and on the owner's amendment "For MLIP we want to use aiida-mlip" (no reasons recorded): every MLIP
        calculation the Workbench's MLIP tools run uses MACE through janus-core and aiida-mlip; the advice ranking's
        mMACE runs in goldilocks-dft.
      - D37's rule for DFT inputs, and its MLIP clause for every MLIP calculation the Workbench's MLIP tools run,
        still hold, on the owner's calls (no reason recorded). AGENTS.md's rule 6 still reads correctly: it governs
        the MLIP calculations this repository runs.
      - D36 still holds, on Claude's reasons, chosen by the owner (each round's decisions must be recorded anyway,
        for D32's evaluations and for reports; as an output it is not one more record to keep in step). When a
        plan's set of orderings follows the advice (dft D10's part 4), the D36 record names the advice,
        goldilocks-dft's version and the ranking's settings as the reason, without its energies (Claude's reading,
        for M6 and M7).
      - D52 still holds, on Claude's reasons, chosen by the owner (a run can end in another ordering, and D7's and
        D32's ranking depends on it): the ranking's energies never enter a result, the D36 record, hook 2 or D52's
        ranking, and the magnetic-orderings card labels them as advice from M4 on. D52's reason bears on the advice
        too, since its relaxation can end in another ordering: the owner chose that goldilocks-dft's ranking compares
        each candidate's relaxed moments with its intended ordering, marks one that did not keep it "not kept" and
        does not rank it as that ordering (dft D10's part 5, read at `0c04984`). Hook 2 still holds, as the plan's
        hooks do (Claude's proposals, to which the owner did not object; no reason recorded).
      - D13.2 still holds, on Claude's reasons, chosen by the owner (the simplest path; its rollback is written down).
        The predecessor's site runs the mMACE ranking in its magnetic-orderings card today
        (`spikes/S1/predecessor/tools_dft_workbench.json`), so whether chat offers it is weighed in M18 against that
        parity and against one ranking queue shared by every user (dft D10's known cost).
      - D20 and D21 still hold, on the owner's call (D20: "a container as well, and an app as well") and on Claude's
        reasons, chosen by the owner (D21: the app stays small; the backend updates without a new app download). A
        ranking needs several GB: an mMACE worker peaked at 4.3 GB for 128 atoms and 6.3 GB for 200 on Linux, and
        goldilocks-core refuses structures above 200 atoms by default (dft D10's facts). That bears on where
        goldilocks-dft runs (dft D19), on Macs with little memory (risk 7, M17's doctor), on the shared chat instance
        (M18) and on Ada's VMs (the ada plan's S10 and A2).
29. junwen94/goldilocks-workbench#24's items are in goldilocks-dft 0.1.0's scope (2026-11-29). S3's per-step wall
    time (each pw.x step's `max_seconds` fits the wall time of its own AiiDA job) and S6a's QE `report` (left at its
    default or set above 0, so that D52 can read per-site moments) are in goldilocks-dft 0.1.0's scope (dft D9, a
    draft, junwen94/goldilocks-dft#2, read at `b694e3b`). The owner chose that in goldilocks-dft's spec after its
    review, as Claude recommended there. No reason of the owner's recorded. The goldilocks-dft dependencies list
    (below) adds no rows for them, and decision 23's and decision 27's lines on #24 are answered. If 0.1.0 is late,
    the owner's decision on M9's interim route (decision 27) covers these two items too.
30. M2's open points (2026-11-30). Proposed by Claude on #38, chosen by the owner. No reason of the owner's recorded.
    - The parallel tool-call split runs in the model layer (`models/split.py`), not as middleware as M2's text had it:
      LangChain joins a streamed reply's pieces inside the chat model, before any middleware sees the message. Owner:
      "Putting the split in the model layer is fine." (Translated from Chinese by Claude.)
    - D3's Revisit-if ("a behaviour the chat needs cannot be expressed in middleware without working around
      `create_agent`") is not met. Read literally, its first half is met, since the split cannot be middleware; the
      split works around nothing in `create_agent`, which takes the chat model as given. The owner, after asking
      whether the old graph was still used (it is not: only four of its fixes are carried, and the agent loop is
      `create_agent`), chose option A, "D3 need not be revisited; `create_agent` stays": "a" (the owner's word).
    - The server sends model output as text inside JSON frames, never as HTML, and the renderer that turns it into
      sanitised HTML is M4's, in `frontend/packages/ui` as the layout has it. Owner: "Fine." (Translated from Chinese
      by Claude.) M2's and M4's texts below follow.
    - Premises (AGENTS.md):
      - D3 still holds, on Claude's reasons, chosen by the owner (the chat's graph is the standard loop
        `create_agent` provides; its interactive steps are covered by built-in middleware and `interrupt()`; all
        three forms share tools, middleware and runtime). Its known cost, "two fixes must be checked again under
        middleware", is met for the typed-ahead fix under middleware (`test_carried_middleware.py`) and for the
        parallel-call fix in the model layer (`test_carried_model_fixes.py`).
      - D13 still holds, on Claude's reasons, chosen by the owner (D3, D9, D10 and D12 change most of the structure
        anyway; no history imported; the tests guard against regressions; the switch's rollback is written down): the
        split is carried, with its predecessor's tests, in another place.
      - D21.6 still holds, on Claude's proposal, to which the owner did not object (added in the VASP Agent (Xia)
        code-review session; no reason recorded): model output is rendered sanitised, by M4's renderer, and M2
        renders none.
31. macOS CI no longer gates a merge (2026-11-30). The owner: "The macos-latest CI often gets no machine; can this CI
    be made an optional item that can be skipped?" (Translated from Chinese by Claude.) On 2026-11-30 the macOS job of
    two of this repository's runs of `check.yml` (the push to `main` at 10:38 UTC and #38's run at 11:00 UTC) was
    cancelled after 15 minutes without ever getting a runner: "The job was not acquired by Runner of type hosted even
    after multiple attempts", beside GitHub's notice "Due to capacity constraints, jobs targeting macOS arm64 runners
    may experience longer queue times". Both times the required `check` failed, although the Linux run had passed.
    - `check.yml`'s job named `check`, the status the ruleset requires, runs the check on `ubuntu-latest` alone. A
      second job runs the same check on `macos-latest` for every pull request and every push to `main`; its result
      shows on the PR and on the commit, and no merge waits for it. The ruleset does not change.
    - The macOS job still runs on every PR rather than only when asked for. Claude's proposal, to which the owner did
      not object; Claude's reason: its result is then there whenever a runner is free. No reason of the owner's
      recorded.
    - A PR whose proof names macOS (M12's D29 tests and the sandbox row under "Proof", the unsigned app build, the ada
      plan's A4) shows a passing macOS run of its latest commit, which the owner checks before merging, since the
      ruleset no longer does. Claude's proposal, to which the owner did not object; Claude's reason: those tests check
      what only macOS has, the Seatbelt sandbox and the app, so the Linux run cannot stand in for them. No reason of
      the owner's recorded.
    - Premises (AGENTS.md):
      - "Proof" says that CI runs the check on `ubuntu-latest` and `macos-latest`, macOS adding the Seatbelt tests and
        an unsigned app build. Both still run; the line now says that only the Linux run gates, and gives the rule
        above.
      - No accepted decision of the workbench spec or the ada spec rests on CI running on macOS (searched
        2026-11-30): D20, D21 and D29 decide what ships on macOS and how scripts are sandboxed there, not where the
        check runs. v4-process D22 is not touched: the check itself does not change.
      - PR 2's proof ("green on Linux and macOS") and the ada plan's A0 proof ("check: all passed on Linux and macOS")
        were met before this decision.

**Not in the first version**
- Adaptive selection and streaming funnels (D8).
- MLIP equations of state and NEB (aiida-mlip lacks them, D43; MLIP phonons are in, owner's decision 14); MLIP
  molecular dynamics beyond a reserved input block (hook 12); ab initio molecular dynamics (goldilocks-dft, later;
  D37).
- CP2K phonons; CASTEP phonons until decided (owner's decision 4).
- Spin-orbit coupling and non-collinear magnetism (fields recorded, nothing computed; hook 1); partially occupied
  structures (a typed "needs ordering" state only; hook 11); charged cells (setting reserved and refused; hook 8).
- MLIPs other than MACE (D41); MLIP committees (T04-01); a model reviewer at run time (D45); a durable-execution engine
  (D33); a submission ledger (D17); monitors of our own (D17.6; jobs may be stopped only by the plugins' own monitors,
  owner's decision 13).
- Canary or smoke runs (T08-06; the AiiDA dry run and the wizard's test job stay); packing small jobs (T08-04);
  reverting a task; resource estimates calibrated on past runs (allowed by D22, later).
- Our tools over MCP (roadmap) and outside MCP servers as tools (Open); installing DFT codes (D47); shipping VASP,
  CASTEP or POTCARs; general web search and browser automation (D35, D49).
- Memory in chat and user accounts on the shared instance (D51; T07-06); Windows and Linux desktop builds (X-03);
  a CUDA image; cluster set-up by a model (later); the skills marketplace's design (D40's record).

**Facts this plan relies on** (checked 2026-11-25, or 2026-11-26 where marked)
- This repository: the fork's `main` holds `README.md` and `changes/2026-11-25-workbench/{intent,spec}.md`; no
  LICENSE, `AGENTS.md`, `REVIEW.md` or check. `ddmms/goldilocks-workbench` holds a README only.
- `stfc/goldilocks-agent` @ `ea757c7`: FastAPI with SSE frames (`tool_status`, `tool_result`, `dft_draft`,
  `confirmation_needed`, `[DONE]`); a two-node LangGraph graph with fixes c7bfc57 (one tool call per node run),
  5a037d8 (orphaned tool-call repair), 6473803/#149 (Ollama parallel calls split by id), 22e6ee8/997558e/09a3da3
  (qwen thinking off), edcb5ee (single system message), b345ffe/#151 (tool budget with wrap-up); litellm; SQLite
  (AsyncSqliteSaver plus revisioned DFT drafts); goldilocks-core over HTTP only, pinned 0.3.3; 13 tools (2
  database, 5 MLIP through a `janus` subprocess, 6 DFT); React 19 + Vite 8, `App.tsx` 10,878 lines; 185 pytest,
  34 vitest, 18 manual Playwright tests; no auth and no thread-ownership checks on the website; five UI languages
  inside `App.tsx` (2026-11-26); `app/public/phonon/` is a third-party build without a licence file (2026-11-26).
- goldilocks-core @ `junwen94/goldilocks-core` main `a6d4c19` (0.3.3): HTTP `/capabilities`, `/inspect`, `/explain`
  (200 even when blocked), `/run`, `/magnetic-orderings` (ranking jobs in memory), `/health`, `/ready` (503 until
  assets are installed); Quantum ESPRESSO only; native input text only; per-file sha256 manifests for SSSP 1.3.0
  and PseudoDojo 0.4; human > ml > llm > heuristic with no LLM channel (#258 open); provenance without rule ID or
  version; orderings from enumlib (spinforge in #310, open); no per-site spins in records; MCP stdio only
  (#302–#304 open); base dependencies include goldilocks-ml (torch, mace-torch).
- `ddmms/goldilocks-dft` and `ddmms/goldilocks-skills` exist and are empty; D18's and D40's records are not
  written (2026-11-26).

**Dependencies on other repositories**

| Where | What the Workbench needs | Milestones that wait |
|---|---|---|
| `ddmms/goldilocks-dft` (through its own records, owner's decision 23) | the ordered list in "goldilocks-dft dependencies" | M6, M9, M16, M20–M23 |
| `ddmms/goldilocks-skills` (through D40's record) | the official skills below, a skill lint, tagged commits to pin | M12, M13, M16 |
| `ddmms/goldilocks` (private) | D7 reference data, scoring file, leak list, shared-instance deployment and rollback notes, the D40 record | M16, M19 |
| Owner's settings and accounts | ruleset (owner approval, required `check` and `review-comment`) and secret scanning on the fork and ddmms; GHCR and PyPI names; Apple Developer membership; LangSmith organisation and key | PR 1, M10, M16, M17 |

## Files that change

All paths in this repository; representative files, not every one.

```
LICENSE  NOTICE  AGENTS.md  REVIEW.md  README.md
changes/2026-11-25-workbench/plan.md
changes/2026-11-25-workbench/spikes/S1a-qwen-mechanics.md … S6a-S9-desk-checks.md   written spike results
pyproject.toml  uv.lock                uv workspace root (members packages/*), ruff, mypy, pytest
tools/check.sh                         the single check (v4-process D22)
tools/lint-records.sh                  records lint, ported from ddmms/goldilocks; lint-records-fixtures/ test it
tools/new_module.py                    the module scaffold: template, list entry, offline examples (M1; hook 14)
tools/checks/                          import_boundary.py, light_env.py (chat and Ada), no_shell.py (ada plan, A4),
                                       registry_sync.py, budgets.py, examples_offline.py,
                                       english_only.sh (exempts frontend/packages/ui/i18n/*.json), notice.sh,
                                       md_links.sh, test.sh (tests the shell checks),
                                       no_tracing_defaults.py, frontend_types_sync.py, leaks.py
.github/workflows/                     check.yml (Linux; macOS, not gating), review-comment.yml, images.yml,
                                       desktop.yml (manual), weekly-live.yml (D10 live sweep; never gates),
                                       dependabot.yml
packages/workbench/src/goldilocks_workbench/      shared part (D1)
  budgets.toml                         D10 output caps, D11 size budgets; inside the package so every install reads it
  contracts/  validation/  registry/  dispatch/  pauses/  models/  middleware/  server/  store/  dft_client/
                                       registry/catalogue.py (D27's catalogue and interfaces), registry/profile.py;
                                       validation/ holds the argument checks and output caps, pauses/ the pause and
                                       card protocol; imports between them follow the table in
                                       tools/checks/import_boundary.py (changes/2026-11-30-layering/plan.md)
  light_agent/                         the light agent factory for chat and Ada (ada D3)
  post_analysis/                       Post Analysis functions and the QE reader (ada D11)
  modules/{find_in_databases,structure_builder,dft,literature,post_analysis}/
                                       and modules/__init__.py, the package's MODULES
packages/chat/src/goldilocks_chat/                modules.py (chat's registry and profile), profile.py, server.py,
                                                  retention.py
packages/ada/src/goldilocks_ada/                  modules.py (Ada's MODULES, registry and profile), server, profile,
                                                  slurm module (ada D5; changes/2026-11-26-ada/plan.md)
packages/agent/src/goldilocks_agent/
  modules.py                           the agent's MODULES, registry and profile
  agent.py                             create_deep_agent: driver, tools, skills, sandboxed shell, memory
  planner/  executor/  runs/  watcher/
  aiida/                               owner thread, profile, wizard data, codes, routes/<code>/ (builders from
                                       goldilocks-dft's plugin-shaped tables), checks/
  mlip/  post_analysis/ (calcfunctions over the shared functions, ada D11)
  skills/  sandbox/  memory.py  update.py  doctor.py  cli.py
packages/agent/mlip-env/               isolated janus environment, if S5 shows it is needed
frontend/                              npm workspaces
  packages/types/                      TypeScript generated from the Pydantic contracts
  packages/ui/                         chat shell, card renderer, panel frame, viewer, sanitised Markdown;
                                       i18n/{en,fr,de,zh,it}.json (owner's decision 8)
  packages/modules/                    each module's panel and cards; registry.gen.ts generated from the backend
  apps/chat/  apps/agent/  apps/ada/  e2e/
desktop/                               Electron shell: main, preload, first-launch installer, updater
deploy/agent/  deploy/chat/            Dockerfiles, compose; shared-instance settings live in ddmms/goldilocks
deploy/ada/                            how Ada is installed in a VM (ada plan, A5)
evals/                                 public tasks, fetchers (CompMat-Bench C06/C07, GENIUS request strings),
                                       arm configurations, runner, code evaluators, schema of the private scoring file
fixtures/                              recorded goldilocks-core responses, recorded pw.x/ph.x/q2r.x/matdyn.x outputs
                                       for replay stand-ins, recorded model replies
spikes/                                scripts behind the spike results (not packaged)
docs/developer/                        adding-a-tool.md; skills/goldilocks-module/ (the developer skill)
```

**Package boundaries (D1; ada D3, D8, D11)**

| Package | Holds | Depends on | Never imports |
|---|---|---|---|
| goldilocks-workbench | contracts, registry, dispatch, model layer, server kit, store, goldilocks-dft client, light modules, the light agent factory (ada D3), Post Analysis functions and readers (ada D11) | langchain-core, langchain (`create_agent` and middleware), langgraph, langgraph-checkpoint-sqlite, aiosqlite, langchain-litellm, litellm, fastapi, uvicorn, pydantic, ase, pymatgen, mp-api, httpx | goldilocks_chat, goldilocks_ada, goldilocks_agent, deepagents, aiida, torch, janus_core |
| goldilocks-chat | chat server, chat profile, retention | goldilocks-workbench | all of the above, any shell |
| goldilocks-ada | Ada server, Ada profile, the `slurm` module (ada D5) | goldilocks-workbench | goldilocks_chat, goldilocks_agent, deepagents, aiida and its plugins, MLIP packages; no shell (ada D8, ada D10) |
| goldilocks-agent | Deep Agents, planner, executor, watcher, AiiDA and MLIP modules, Post Analysis as calcfunctions over the shared functions (ada D11), skills, sandbox | goldilocks-workbench, deepagents, aiida-core 2.9 (pinned in PR 2, before S2; see below), aiida-quantumespresso, aiida-pseudo, aiida-mlip from its main branch at `0a7becb` (see below); later aiida-vasp, aiida-cp2k, aiida-castep, aiida-phonopy | goldilocks_chat, goldilocks_ada; goldilocks_core/goldilocks_dft (HTTP only) |
| goldilocks-dft | not in this repository; own environment and process; returns plain data, including plugin-shaped tables; imports no AiiDA (owner's decision 5); its mMACE ranking is advice (owner's decision 28) | — | — |

**aiida-core and aiida-mlip versions (PR 2, 2026-11-26; aiida-mlip changed on 2026-11-29)**

- **aiida-core 2.9.** The built-in ZeroMQ broker came with AiiDA 2.9 (D21.3; the facts under D20). On 2026-11-26 the
  owner kept SQLite with the ZeroMQ broker: "We use ZeroMQ + SQLite; base the decision on this." (Translated from
  Chinese by Claude.) No further reason recorded. The other way round, aiida-core 2.7 with aiida-mlip 0.5.0, would
  lose that broker. S2 tests the pinned version.
- **aiida-mlip from its main branch, pinned to commit `0a7becb` (2026-10-26), until a release supports aiida-core 2.9;
  then from PyPI again.** The owner, 2026-11-29: "Good, for now we use aiida-mlip's newest version, downloaded from its
  address, and change back to PyPI once it is formally released. This differs from the decision made before; take
  care." (Translated from Chinese by Claude.) It answered spike S7's finding that aiida-phonopy 1.8.0, which M21's
  VASP phonons would use, does not install beside aiida-mlip 0.3.0 (janus-core 0.7.6 needs phonopy below 3;
  `spikes/S6a-S9-desk-checks.md`, S7 item 8). No further reason recorded.
  - **This replaces the owner's choice of 2026-11-26**: aiida-mlip 0.3.0 from PyPI, the newest release that installs
    with aiida-core 2.9, with the same git source weighed and not taken (no reason recorded then). aiida-mlip's newest
    release is still 0.5.0, which requires `aiida-core~=2.7.4`.
  - **A goldilocks-agent release made before then keeps the source.** The owner, 2026-11-29, answering what happens if
    no aiida-mlip release has come when goldilocks-agent is released: "if not released, use a source" (the owner's
    words, in English). No reason recorded.
  - **The source is GitHub's archive of the commit** (`.../archive/0a7becb….tar.gz`), not a git checkout. Proposed by
    Claude, chosen by the owner (2026-11-29). Claude's reasons: a git source needs the git program for every install,
    so the spike images, M10's build stage and a released app's first launch would need it, and macOS has git only
    once the Command Line Tools or Xcode are installed, against D21.2's "the user never runs a command"; the archive
    installs without git (checked 2026-11-29 in a `python:3.12-slim` container, which has none), and `uv.lock` records
    its sha256, which matched a separate download. Known cost: GitHub makes the archive on request, and if its bytes
    ever change, the locked sha256 no longer matches and installs stop until the lock is updated.
  - **What changed in the lock** (2026-11-29): janus-core 0.9.9 (was 0.7.6), the version D41's facts describe;
    aiida-workgraph 0.9.0 and aiida-pythonjob 0.5.2 (were 0.5.3 and 0.2.5); phonopy 4.11.0 (was 2.48.0); typer 0.27.3
    (was 0.29.3), since janus-core 0.9.9 requires typer below 0.28. The workspace has one lock, so chat and Ada get
    typer 0.27.3 too (through langchain-litellm and huggingface-hub); it is the one version that changes in their
    environments. numpy stays at 1.26.4, though nothing in the lock requires below 2 any more.
  - **What it brings.** aiida-mlip's calculations now include phonons (`mlip.ph`), and its workgraph workflow
    (`aiida_mlip.workflows.ht_workgraph`) imports with aiida-core 2.9.4 once a profile exists, which 0.3.0's did not;
    `packages/agent/tests/test_dependencies.py` checks both. aiida-phonopy 1.8.0 resolves beside it (S7).
  - **The version string does not name the code.** The pinned commit reports version 0.5.0 (its `pyproject.toml`), the
    same string as the PyPI release 0.5.0, which is other code and requires aiida-core 2.7. The installed package's
    `direct_url.json` (PEP 610) holds the archive's URL, which names the commit, so while the source stands, M11
    records that commit as D41's "version actually used".
  - **Its cost**: unreleased code, and a source that binds only this workspace and the locks made from it. PyPI refuses
    a direct dependency (pypi/warehouse, `warehouse/forklift/metadata.py` at `fc0d8e6`), so a goldilocks-agent wheel
    keeps `aiida-mlip~=0.5.0`; from PyPI alone it does not install while the source stands, because PyPI's 0.5.0 does
    not resolve with aiida-core 2.9 (checked 2026-11-29). The app follows the release lock (D21.2; "Release channel")
    and the container is built from the lock (M10), so both carry the source (Claude's reading).
  - **Premises** (AGENTS.md).
    - S5 tested aiida-mlip 0.3.0 with janus-core 0.7.6. Its findings tied to those versions no longer describe the
      workspace: janus-core 0.9.9 refusing 0.3.0's command line, janus-core 0.7.6 failing with typer 0.29, and numpy
      below 2. Its other findings (the job's `PYTHONPATH`, MPS and float32 checkpoints, a relaxation out of steps
      exiting 0, other failures exiting 305, one structure per CalcJob, failures reused by the cache) were measured on
      0.3.0; M11 rechecks them on the version pinned then, and until then the D41 row keeps them as S5's measurements.
      S5's offline test that read 0.3.0's installed source now checks only S5's own command line.
    - D41 still holds, on Claude's reasons for janus-core and the owner's choice of aiida-mlip (no reason recorded for
      it); none of them rests on a version. Its "version actually used" is the commit while the source stands
      (above).
    - D43 still holds, on the owner's reason ("If all our calculations go through AiiDA, AiiDA's own database stores
      this") and Claude's reasons; none of them rests on a version. Its known cost ("what it lacks, such as phonons,
      waits for it") is met on main, and the owner put MLIP phonons in the first version (owner's decision 14).
    - D21.3 still holds, on the owner's choice of 2026-11-26 (above): aiida-core stays at 2.9.
    - D20 still holds, on the owner's reason ("a container as well, and an app as well"; no further reason recorded).
      The image installs the locked environment, source included, with no git: S2's, S3's and S5's images, which do
      the same, build unchanged (checked 2026-11-29).
    - D21.2 still holds, on its reason (Claude's proposal, chosen by the owner, who asked whether uv would make users
      run commands; it does not). A released app may carry the source, and the archive installs without git.
    - The plan's "Release channel" item (our wheels to PyPI; the app follows the release lock), a resolution of
      Claude's whose names the owner is still to confirm, still holds: the wheels still go to PyPI, but while the
      source stands they install only through the release lock (above; Claude's reading).
- **Move to PyPI** when an aiida-mlip release supports aiida-core 2.9 (junwen94/goldilocks-workbench#19, which
  replaces ddmms/goldilocks-workbench#2). The owner, 2026-11-26: "Remember to open an issue: upgrade aiida-mlip
  later, because we want to use ZeroMQ." (Translated from Chinese by Claude.) S5 tested 0.3.0; M11 tests the version
  pinned then.

**Tool modules in the first version (D6, D10, D12; ada D5, D6, D11)**

| Module | Package | Forms | Tools |
|---|---|---|---|
| Find in Databases | workbench | chat, agent, Ada | search (Materials Project with the user's key, OPTIMADE, JARVIS cache), get structure |
| DFT | workbench | chat, agent, Ada | open structure, review, settings, set (human values; LLM values once goldilocks-dft has the channel), bundle download (chat), capabilities |
| Structure Builder | workbench | chat (with size limits, ada D6), agent, Ada | D15's operations, magnetic orderings from goldilocks-dft, identity check |
| AiiDA | agent | agent | long steps (SCF, relaxations, bands, DOS/PDOS, phonons, convergence scans); read-only job and group queries; failure diagnosis; cancel (destructive, approved each time) |
| MLIP | agent | agent | single point, geometry optimisation, phonons (owner's decision 14), descriptors, batch pre-screen |
| Post Analysis | workbench (functions, readers); agent (calcfunctions) | agent; Ada, on the results it fetches (ada D11; the ada plan's A3) | gap and bands, DOS, phonon analysis, convex hull (one method signature), symmetry classification, ground-state ranking (aware of D52), MLIP-against-DFT errors, multi-objective ranking, D16 comparator |
| Literature | workbench | agent | search works, get work, acquire open-access text, index search, verify quote, resolve citations |
| SCARF jobs (`slurm`) | ada | Ada | submit (approved each time), status, fetch, cancel (destructive, approved each time) (ada D5) |

The agent's own tools: planner, `start_run`, history fetch, sandboxed shell, memory.

**Official skills the first version needs** (in `ddmms/goldilocks-skills`, rewritten after AtomisticSkills'
designs where one exists, fixed parameterised scripts only, pinned by commit): MLIP pre-screen (task 2); MLIP
validation conventions (task 3); reading DFT results (task 1); reading magnetic orderings and D52 marks (task 5);
convergence-study practice (task 4); literature queries (D49); units and conventions (all).

**Process files**
- `AGENTS.md`: the check at the top with a healthy run; the shared rules from ddmms/goldilocks (Change records,
  Pull requests, Only the owner, Never); and this repository's rules: no code, prose or assets copied from other
  projects (D23), except Goldilocks's own repositories, whose ported files cite their source commit (owner's
  decision 9); carried files keep NOTICE (D13); physics values come only from goldilocks-dft, calculations or the
  user, and every threshold names its source; tools enter only as registry modules with examples and a return
  schema; no LLM call inside a tool (D11); chat never imports agent code, Deep Agents, AiiDA or MLIP packages and has
  no shell (D1, D35); shipped configurations never set LangSmith variables (D48); no native input files (D37);
  nothing private (no D7 details or data, no deployment details); English only, except UI translation files.
- `REVIEW.md` high-risk paths: category 1 (physics) `packages/agent/**/{aiida/routes,aiida/checks,mlip}/**`,
  `**/post_analysis/**`, `**/structure_builder/**`, `**/units*`, `**/checks/*.toml`, `**/dft_client/pin.json`,
  `evals/scoring/**`; category 2 (external contracts) `**/server/**`, `**/pauses/**`, `frontend/packages/types/**`,
  `**/cli.py`, the research-record schema, the D31 format, the task-package format; category 3 (security and deployment)
  `**/server/security.py`, `**/pauses/**`, `**/server/conversations.py` (the pending-pause check and the thread locks;
  M2), `**/models/credentials.py` (M2), `packages/agent/**/{sandbox,executor/caps.py,aiida/profile.py}`,
  `packages/ada/**/slurm/**` (ada D5), `**/config.py`, `deploy/**`, `desktop/**`, `.github/workflows/**`, dependency
  declarations; category 4 `AGENTS.md`, `REVIEW.md`, `NOTICE`, `tools/**`, `**/budgets.toml`, `changes/**`,
  `docs/developer/skills/**`; category 5 `**/store/**`, `packages/chat/**/retention.py`, `packages/agent/**/memory.py`,
  task-folder and record writing and deletion, AiiDA profile creation and migration.

## Order of work

**How each PR works.** One PR per heading below, whatever its size (owner's decision 25). Claude opens each PR with
a v4-process D11 description, the high-risk categories and the pasted check output; the owner runs
`goldilocks-review`, approves and merges. Spikes come first: a script under `spikes/S<n>/` and a written result
under `changes/2026-11-25-workbench/spikes/`. A spike result that contradicts a spec decision stops the dependent
milestones and goes to the owner as a new record.

**Gates**: S1 before M2's model layer is final and before M6; S2 before M5; S2, S3 and S4 before M8; S5 before M11; M9
end to end on the replay tier before M10's first image; M18's parity before M19; goldilocks-dft 0.1.0 before M9
(owner's decision 27; if it is late, the owner decides) and its later releases before M21–M23; M2 before A1, M3 and M4
before A2, S10 before A4 and A5 (ada plan). If the first version cannot carry all five tasks, M15 (task 4) moves later
first (D8); if four codes delay it, codes are staged with VASP first (D22).

### Phase 0: foundations
**PR 1: Foundations** (category 4). `plan.md` first; LICENSE, NOTICE (header), `AGENTS.md`, `REVIEW.md`, README; a
minimal check (records lint, English-only with the i18n exemption, NOTICE consistency, Markdown links, and tests
of these checks) and `check.yml`; `.gitignore`; `review-comment.yml` (on each review event, sets the required
commit status `review-comment` on the PR's latest commit: success if the PR has a `goldilocks-review` review of that
commit by the owner, a member or a collaborator, failure otherwise; no model call; v4-process D19's fallback for the
new public repositories). Implements D14, D23; v4-process D9, D17, D18, D21, D22. Proof: check ends
`check: all passed`; CI green; the owner then sets the ruleset and secret scanning, and confirms that a
`goldilocks-review` review unblocks the merge, also after an earlier review of the same commit set the status to
failure. It was first built as a check run that also ran on pushes; on PR 2 its failed run stayed beside the passing
one and kept the merge blocked, and a follow-up PR made it a commit status, of which the latest counts.

**PR 2: Workspace and full check** (categories 3, 4). uv workspace with three empty packages and entry points; two
blank Vite apps; the full check (lock, ruff, mypy, pytest, import boundary, chat environment, eslint, strict tsc,
vitest, vite build); macOS CI. Implements D1. Proof: one lock resolves aiida-core, aiida-quantumespresso,
aiida-pseudo, aiida-mlip, deepagents, langchain-litellm and FastAPI together; after `uv sync --package
goldilocks-chat`, `chat_env.py` finds no torch, aiida, deepagents or janus_core; a planted import of
`goldilocks_agent` from `goldilocks_workbench` fails; green on Linux and macOS.

### Phase 1: spikes
- **S1 qwen3.8 27B on Ollama** (gates M2, M6). Schema-constrained choices (Ollama `format`) through ChatLiteLLM and
  ChatOllama; whether `tool_choice` is honoured; tool calls with structured output in one request; whether the
  parallel-call split is still needed; flat vs nested schemas; robustness (missing, extra, mistyped arguments; one
  rewrite from the error list); routing on the predecessor's 36 tool-choice cases at `ea757c7` (the 19 of #68 and
  the 17 added after it; owner, 2026-11-26; translated), GENIUS's 295 request strings (fetched at test time from a
  pinned commit with a checksum, never committed; each labelled by a committed keyword rule, unlabelled ones left
  out and counted; owner, 2026-11-26) and D27 step-1 picks on a draft catalogue; degradation at 8K/16K/24K context;
  whether temperature, `num_ctx` and thinking-off reach Ollama (captured requests). 3 runs per case, bootstrap
  intervals, Ollama version and quantisation recorded. Pass: written rates, the forced-choice route, calibrated
  budget values. If schema-constrained choices are unreliable, stop and take D7's and D11's revisit clauses to the
  owner. Two PRs (owner, 2026-11-26): S1a, the mechanics (result `spikes/S1a-qwen-mechanics.md`), then S1b, the
  routing (`spikes/S1b-qwen-routing.md`); both run on the owner's Mac.
- **S2 AiiDA on the desktop** (gates M5, M8): profile on macOS arm64 and in the Linux container with SQLite and the
  built-in ZeroMQ broker, on aiida-core 2.9 as pinned in PR 2; daemon control from the app; `call_on_process_finish`
  from a FastAPI process for finished, excepted and killed states; polling fail-safe with the broker stopped; laptop
  sleep; caching (identical CalcJobs hit; a `prepend_text` version change misses; which aiida-quantumespresso exit codes
  invalidate); CalcJob monitors available (observe only); storage-thread binding and ToolNode threads. Pass: 20/20
  broadcast wakes within seconds; fail-safe wakes within the poll interval with the broker blocked; caching facts
  written.
- **S3 submission key through aiida-quantumespresso** (gates M8, M9): store the key at node creation (reserved
  prefix in `metadata.label`; extras only if settable at creation); kill between `submit()` and the checkpoint and
  find the node by key; what a created-but-never-sent node looks like ("needs check"); build a builder from
  goldilocks-dft's (or, interim, goldilocks-core's) parameters, dry-run it (`store_provenance=False`) and compare
  value by value; list PwBaseWorkChain handlers; whether a retry can turn caching off for itself. Pass: key route
  written; 0 duplicates in 20 kill trials; handlers mapped to the repair table.
- **S4 interrupts and resume through our server** (gates M7): `interrupt()` in a tool of the Deep Agents loop
  surfaces as a card on our SSE stream and resumes with `Command(resume=...)`; the same inside a subgraph run from a
  separate executor thread; both after a real OS restart (SIGKILL, new process, AsyncSqliteSaver); how Deep Agents
  reads a skills directory and whether skill state survives a resume; whether HarnessProfile is public API. Pass:
  20/20 on all resume paths with a scripted fake model.
- **S5 aiida-mlip with MACE** (gates M11), on the aiida-mlip version pinned then (0.3.0 with janus-core 0.7.6 in PR 2;
  see "aiida-core and aiida-mlip versions"): install on macOS arm64 (CPU, MPS) and in the container (CPU wheels);
  whether the `janus` executable can run from an isolated environment as a localhost AiiDA code; float32 MPS vs
  float64 CPU on energies, forces and relaxed volumes for a public set; install size and time; checksummed weights.
- **S6a, S7, S8, S9 desk checks** (one PR): S6a per-site moments parsed by aiida-quantumespresso (names, units,
  integration method) → D52's QE reader; S7 aiida-vasp's Born-charge and dielectric outputs vs aiida-phonopy's
  `nac_parameters` (units, axes, atom order; real test in M21); S8 whether aiida-vasp stores POTCAR contents in the
  AiiDA repository (hook 4); S9 aiida-hyperqueue maturity (T08-04), the monitoring AiiDA and the plugins provide,
  whether aiida-cp2k and aiida-castep have protocol builders.

### Phase 2: shared foundation
**M1 Registry and tool contract** (category 2). The Value record (number, unit, evidence kind, optional
uncertainty, accuracy target; missing never zero); typed results and an error envelope (`retriable`,
`next_steps`, also for returned errors); the registry as data (IDs `source:name`, versions, hashes, typed I/O with
units, side-effect class, output cap, origin, tags, availability, examples, return schema); one validate-before-
execute dispatch path (`extra="forbid"` with "did you mean" hints; JSON-type conversion only, never under `anyOf`
(an optional field converts as its one type, owner's decision 17; a labelled union in the branch its label names,
owner's decision 20), never between units; no second call after an error; null results refused); error middleware that re-raises
LangGraph's interrupt; valid-JSON output caps with a pointer to the full result; catalogue and per-form profiles
generated from the registry; `budgets.toml` with a Qwen-tokenizer check; the offline examples gate; a module
scaffold command and developer skill; side-effect classes include submitting to a cluster, which Ada's `slurm`
tools use (ada D5). Implements D6, D10, D11, D27. Hooks 7, 14. Proof: a test per validation
rule; a tool without examples or return schema fails check; an over-budget prompt fails; adding a module changes no
dispatcher; a tool importing the model layer fails.

**M2 Model layer, server kit, store** (categories 2, 3, 5). ChatLiteLLM with roles (driver, router, planner; all
qwen3.8 27B by default), explicit `num_ctx`, thinking off, recorded-reply mode, per-role call and token counters
always on with a local event log, an outage state, a self-refreshing credential option; the carried fixes (orphan
repair and single system message as middleware, the parallel-call split in the model layer, owner's decision 30);
typed SSE frames plus card frames; the
pause and card protocol (pause ID, kind, typed payload; CatMaster-style strict validator; text typed at a pending
card counts as a rejection with feedback); security (localhost, per-launch token, Host and Origin checks, CSP,
model output sent as text, never HTML, its sanitising renderer M4's (owner's decision 30), bundled assets); store (owner and project keys with one default each, schema version,
migrations, 0600 files, AsyncSqliteSaver with `pickle_fallback=False` on one loop); notifier and one status.
Implements D3 (card contract), D11, D21.6, D33.4. Hooks 5, 13, 17, 18. Proof: carried fix tests pass under
middleware; a stale pause ID is refused; requests without token or with foreign Host/Origin refused; a fake outage
shows the outage card and resumes; counters count retries. Waits on S1.

**M3 Shared tools carried over** (category 2; 1 for Structure Builder). Find in Databases carried (Materials
Project records filled by code; typed structure requests; database text untrusted); the goldilocks-core 0.3.3 client
carried with its version gate (goldilocks-dft's client is written against its new API when the pin moves, owner's
decision 27), a runner for its own environment, `/ready` 503 shown as install progress; the DFT
module carried (revisioned drafts, 409 on conflict, all errors at once with closest keys, `error.kind` matching,
bundle path guards, review card with each value's source); Structure Builder (typed operation union with versions,
generator/version/seed/space group/parent-site mapping recorded, spglib before and after, short-contact check fails
the step, identity checks, occupancies kept with "needs ordering", moments as µB site properties, orderings from
goldilocks-dft; size limits and a time limit per operation taken from the form's profile, a larger result refused
and a longer operation stopped, each with a typed error naming the limit, ada D6); the DFT module keeps
goldilocks-dft's archive with its manifest, which Ada submits (ada D5.5). Implements D12, D13, D15, D50. Hooks 11, 19
(database part). Proof: carried suites pass against recorded core fixtures; an identity mismatch stops the workflow;
a seeded substitution repeats exactly; a profile's size limit refuses a larger result and its time limit stops a
longer operation; weekly live sweep set up.

**M4 Frontend foundation** (category 2). Shared UI package, generated types, the five UI languages carried into
`i18n/` (owner's decision 8); the renderer that turns model output into sanitised HTML (D21.6; owner's decision 30); panels and cards for Find in Databases, DFT and Structure Builder: DFT settings forms
generated from goldilocks-dft's capabilities; structure, magnetic-orderings and bundle cards ported from
goldilocks-core's `web/` (cite the commit; owner's decision 9), the magnetic-orderings card labelling the mMACE ranking
as advice (owner's decision 28); a viewer comparison (WEAS carried, MatterViz, 3Dmol:
frames, room for moment arrows, size, licence, offline bundle; WEAS stays unless MatterViz wins). Implements D12,
D21.6. Hook 16 (viewer that plays frames). Proof: eslint, strict tsc, vitest pass; types in sync; Playwright smoke
of the apps on the recorded-reply model; the shared packages build the chat, agent and Ada apps (ada D7); the ranking
is shown with its advice label and its energies are never offered as results; check finds no
`dangerouslySetInnerHTML` and no CDN URLs.

### Phase 2b: goldilocks-Ada (ada D1)
**A1 to A5** are in `changes/2026-11-26-ada/plan.md`: the light agent factory that chat reuses (A1), Ada's server
and app without SCARF (A2), Post Analysis functions and the QE reader (A3), the `slurm` module (A4) and Ada on a VM
(A5). They come after M4 and before M5. The owner runs the Ada-platform spike S10 before A4; if S10 has no result
when A3 is done, the owner is asked whether M5 starts first (ada D1's revisit clause).

### Phase 3: the agent's core, on Quantum ESPRESSO
**M5 AiiDA module foundation** (categories 3, 5). One owner thread holding the profile and running every AiiDA call
through a queue (graph state holds UUIDs only); profile creation (SQLite, ZeroMQ broker, caching on) and daemon
control; wizard data (computer templates with publicly documented settings plus a per-user part, SCARF first;
codes from a local path, `module load` or an HPC path, never installed; `core.direct` workstations; a test job per
set-up); one Code per code version (version in `prepend_text`); job options from goldilocks-dft's estimate,
clamped to the computer's limits; extras on every process (thread, step, tool call, plan, parameter source); one
group per task; read-only failure diagnosis; a doctor (profile, daemon stopped/zero workers/busy, broker round-trip
broadcast, transport, codes, pseudopotential families against goldilocks-dft's per-file checksums, model reachable);
the AiiDA panel with its jobs, codes-and-computers and doctor tabs (owner's decision 10), the jobs tab with the full
list of states and the section each falls in, though most states are produced only by M6 to M9; storage policy
(remote folders kept for the plan's lifetime; cleaning is destructive).
Implements D4, D21.3, D21.5, D39, D43, D47. Hooks 3, 5, 17. Proof: integration tests on a test profile; the wizard's
test job on a stand-in code; the doctor detects a stopped daemon, zero workers and a dropped broadcast; a wrong
pseudopotential checksum is refused; S2's caching tests pass; stand-in runs and cards in every state each fall in
exactly one section of the jobs tab, "needs check" never in *failed*, and a task with items in two sections has its
row in the first; a Code whose `prepend_text` was edited after the wizard is marked "customised"; each SSH failure
cause gets its own message. Waits on S2.

**M6 Plans and the plan card** (category 3). Plan schema (steps by registry ID; inputs as literals, output
references or AiiDA UUIDs; branch points with allowed next steps; caps; a recipe is a plan with open slots and no
parameter values); the checker (tools exist and are enabled; types and units match; no bound check removed; DFT
settings only ones goldilocks-dft knows, each LLM value with a reason; UUIDs in the task's group; within caps
computed from goldilocks-dft's estimates); the D27 planning graph (schema-constrained catalogue pick → chosen
interfaces → plan → check → one rewrite → pause); the seven-part card (goal; system; steps as a graph; parameters
with source and reason; pseudopotentials; estimate and caps: jobs, compute time, model calls, wall time, local
MLIP jobs, room for GPU hours; code, computer, warnings, risks); D26 edits as human values, warnings below the
recommendation naming its source, re-check against caps; approval only from the interface, storing the plan hash
and each job's input digest; D31 receipts, answers files and the fixed responder; `start_run(plan_id)` loading the
approved document and checking its hash. Implements D9.2–9.4, D25, D26, D27, D31, D34.1, D37. Hooks 14, 15.
Proof: D25 cap tests; no model tool can answer an approval; D31 stale answer; a test per checker rejection; step-1
picks on the recorded set meet S1's bar; a plan card awaiting an answer puts its task in the jobs tab's *needs you*.
Waits on S1.

**M7 Executor, background runs, research record** (categories 2, 5). One fixed interpreter graph that reads the
approved plan from its state: select next step; run (long steps as subgraphs); check; branch (router picks among
allowed next steps, code's choice is the default, router skipped when inputs are fully determined); fan out per
candidate in strict rounds; pause in nodes that only call `interrupt()`. Caps checked before every submission.
Background threads `uuid5(parent thread, tool call)`, one turn at a time per conversation with a queue. The D36
record (header: schema version; app, goldilocks-dft, plugin and model versions with quantisation; UUIDs; parent
run; skills and recipes with hashes; user files with checksum and origin; licensed/private flags; code-written
events). Code-written step summaries and a history tool; stuck detection; invalid output → errors, one rewrite,
then pause; D42 revisions shown as a diff with finished steps kept; finishing decided by code and confirmed by the
user; an entry point with no model (plan in, record and UUIDs out, approval as an answers file). Implements D9.5,
D9.8–9.12, D34, D36, D42. Hooks 4, 9, 15, 18. Proof: scripted-model tests (failed route, one rewrite then pause,
stuck detection); a replayed start opens no second thread; a mid-turn card queues; checkpoint writes within budget;
the record validates; a revision skips finished steps. Waits on S4.

**M8 Watcher and recovery** (category 3; riskiest). Submit and pause in separate nodes; key `uuid5(thread, step,
candidate, repair index)` stored at job creation (S3's route) and looked up before submitting; inputs submitted only
if their digest matches the approved one; the watcher waits on `call_on_process_finish` with polling as fail-safe,
runs the step's checks on the owner thread and resumes with a typed outcome; de-duplication of resumes on (thread,
process UUID) plus a pending-pause check; a notification event (owner's decision 10) wherever D34.3 sends a card,
when a plan run pauses for the user or ends, de-duplicated on (run's thread, pause ID) for a pause and (run's thread,
end) for the end, so one process can lead to two events, a pause and then the end; catch-up at start-up (table in
"Spec items resolved here"), with the jobs tab showing each run as "checking" until it is reconciled; excepted and
killed processes come back as failures to the repair rule, never resubmitted as they were; a bounded diagnostics
bundle reading only the job's folder; process groups for local subprocesses, killed at restart; D24 (version stamp
per paused run, start-up list of runs paused by an older version, `goldilocks-agent status`, updater hold).
Implements D17, D24, D33. Hooks 17, 18. Proof: the crash test with real restarts; two jobs with one key go to "needs
check", and their task to *needs you*; a duplicate notice resumes nothing twice and raises one notification event; a
run that pauses for the user and later ends raises two; a funnel round's decisions on one card raise one; a run not
yet reconciled at start-up shows as "checking"; a job that ends while the server is down resumes at start-up; a
forced update with a renamed node goes to "needs check". Waits on S2, S3, S4.

**The pin moves to goldilocks-dft 0.1.0** (categories 1, 2; owner's decision 27). A PR of its own, as soon as
goldilocks-dft 0.1.0 is released, before M9. The client written against goldilocks-dft's new API (OpenAPI, typed
errors) with its version gate; the DFT module's error and draft handling; the review, bundle and magnetic-orderings
cards (the ranking labelled as advice) and the settings-form generator; Structure Builder's orderings; M5's
pseudopotential families and resource estimate; M6's list of settings; Ada's bundle handling (A4); the starter runs
`goldilocks-dft` with its per-launch token; fixtures and replay recordings made again; goldilocks-dft's recorded
responses join the budgets corpus. Proof: M3's, M5's, M6's and A4's tests pass against 0.1.0's recorded responses;
`tools/checks/budgets.py` passes with them; no value of goldilocks-core 0.3.3 is left in a fixture.

**M9 Quantum ESPRESSO routes and task 1** (categories 1, 2). Routes through aiida-quantumespresso: SCF
(PwBaseWorkChain), relaxation (PwRelaxWorkChain), bands (PwBandsWorkChain), DOS and PDOS, phonons by DFPT (ph.x →
q2r.x → matdyn.x), convergence scans. The pin has moved to goldilocks-dft 0.1.0 before M9 (owner's decision 27).
Builders are made from goldilocks-dft's QE plugin-shaped tables (dependency 2); **if 0.1.0 is late**, the owner
decides (dft D9's Revisit-if), and an interim route parses goldilocks-core's native input with the plugin's own
parser, with no translation logic of ours, for pw.x inputs without a Hubbard U or a band path only (S3), removed in
M20. Pseudopotential families from goldilocks-dft's pinned files; an AiiDA dry run before the card, the card showing
the resolved inputs; aiida-quantumespresso's `accuracy_stuck` monitor on pw.x jobs (owner's decision 13); the DFT
check list; D52 for QE (active on real runs once records carry per-site spins, dependency 4); D53 labels for QE; Post
Analysis calcfunctions wrapping the shared functions (ada D11) and renderers; a report with code-rendered tables and
the D46 number checker; the task 1 recipe and the public cross-check set (QE now); QE as a registry entry (rule set,
plugin and workchain, parser, version, licence note, routes marked implemented, validated or not integrated).
Implements D8 task 1, D9.1, D9.7, D22, D36, D37, D46, D52, D53. Hooks 1, 2, 3, 8, 13, 16, 17, 20. Proof: D22/D37 round
trip and the plumbing allowlist; replay tier for pw.x and ph.x; D52, D53 and D46 tests; A3's reader and
aiida-quantumespresso's parser give the same values on the recorded outputs; a step stopped after D9.7's two repairs
puts its task in the jobs tab's *needs you*; task 1 end to end on the replay tier in CI; one real cluster run by the
owner. Waits on S3, S6a and the pin move to goldilocks-dft 0.1.0 (owner's decision 27; if 0.1.0 is late, the owner
decides).

**M10 Agent container** (category 3). Node build stage, slim uv Python 3.12, non-root, goldilocks-dft in its own
environment (enumlib only while it still needs it); compose with 127.0.0.1, token, `cap_drop: [ALL]`,
`no-new-privileges`, read-only root where possible; `images.yml` builds on PRs, pushes on `main` and owner tags;
the status command. Implements D20, D24, D48. Proof: no token refused; no `LANGSMITH_*`; runs paused by an older
image listed; non-root.

### Phase 4: tasks and remaining features
**M11 MLIP through aiida-mlip, task 3** (category 1). Routes (single point, optimisation, phonons through `mlip.ph` per
owner's decision 14, descriptors, batch pre-screen) with a localhost code, one CalcJob per batch; typed MLIP settings
with defaults and ranges in code (D37 as amended); model cards (training data and functional, elements, spin support,
licence, weights hash) on every run; explicit device; wall time, peak memory, hardware snapshot; sanity checks that fail
the step (volume ratio out of band, cell relaxation not converged on stress, step limit reached, species unknown to the
model); the task 3 recipe (matched protocols; per-structure, per-model errors with source IDs; errors attributed to
local environments; admission rules: whole systems held out, unclear species mapping fails, model hash recorded, N/A
never zero; a gate on the bootstrap upper bound). Local MLIP jobs count against the card's caps (owner's decision 7).
Implements D8 task 3, D37, D41, D43, D53 (the MLIP phonon route's note). Hook 12. Proof: replay with recorded janus
outputs; a planted volume-ratio failure fails; an MLIP phonon result says "LO-TO correction not applied"; task 3 end to
end on public structures; model card on every result; a check that aiida-mlip, or janus-core under it, relaxes magnetic
moments on a magnetic MACE (owner's decision 27). Waits on S5.

**M12 Skills, sandbox, shell, memory** (category 3). Loader (bundled official skills, pinned; user-added sources;
never a workspace's `.agents/skills/`; lock with source, commit, path, licence; triggers in code; a flat per-run
snapshot with manifest; vendor instructions detected and shown, never altered); sandbox (macOS: generated Seatbelt
profile; container: separate user ID, scrubbed environment, file permissions; allowlisted environment, task folder
only, no credentials, no AiiDA files; **network allowed by default**, owner's decision 6; an isolated environment
per third-party skill source); the shell tool inside the sandbox only; the "Tools and skills" panel (third-party
skills enabled one by one or by tag); D44 drafts with a typed evidence field; D51 memory (preferences and settings,
visible and editable, owner or project scope, off in evaluations; the preference that adds the task's name to system
notifications, off by default, so that by default they carry no task or material name; owner's decision 10, hook
18). Implements D5, D29, D30, D35, D40.5, D40.7, D44, D51. Hooks 14, 17, 18. Proof: D29 tests on macOS and Linux;
skill budgets; a skill naming an unregistered tool fails; with memory off in an evaluation, the next run is
identical; with the notification preference at its default, a notification event carries no task name.

**M13 Task 2, the screening funnel** (category 1). Canonical candidate identity; per-candidate state; a selector
step (top-k by MLIP score, room for a seeded random selector); routing checks returning a category and reason with
thresholds as registry data; every cut recorded, dropped candidates kept and marked; strict rounds with one card
per round; multi-objective ranking and a stop condition in code; caps that count candidate structures; DFT on the
top few; the MLIP pre-screen skill; a "target unreachable" outcome that pauses. Implements D8 task 2, D34.5. Hook
10. Proof: a funnel on public candidates on the replay tier, each round's decisions in the record.

**M14 Literature** (category 2). OpenAlex first, then arXiv and Crossref, Semantic Scholar with the user's key;
legal open-access text with an honest User-Agent, throttled and cached; a check that the file is the expected
paper; FTS5 index with page locators; quote verification incl. number and unit; citation resolution with update
status; a folder for the user's PDFs with origin; the review recipe; LiteratureValue records reaching inputs only as
LLM values through goldilocks-dft and the card. Implements D49, D50. Hook 19. Proof: a fabricated quote fails; an
unresolvable DOI blocks the answer; the weekly sweep covers the services.

**M15 Task 4, parameter-rule studies** (category 1). A generic harness: rules as named, versioned objects; any
number of arms (current rule, proposed rule, naive fixed scan); fixed development and held-out labels; metric
written before the run; reference out of the agent's reach; accuracy and core-hours per material from AiiDA; a
comparator D32 can name. Implements D16. Hook 6. Proof: a study on a small public set on the replay tier with the
metric frozen first.

**M16 Task 5 and the evaluation harness** (category 2). The public magnetic-screening recipe (method only, open
slots; D7's inputs stay in ddmms/goldilocks); the D9.13 consistency check; the evaluation runner (CompMat-Bench
packages fetched at test time; arms 1–5; public/private/held-out labels; pass^k and pass@k; procedure and answer
scored separately; LangSmith runs by the owner with the owner's key; the schema of the private scoring file); the
D32 leak check in CI using salted hashes of the reference picks and key values held as a repository secret that
the owner manages, so CI fails on a leak without the values ever entering the public repository; a full leak check
the owner runs privately. Implements D7, D8 task 5, D9.13, D28, D31, D32, D38, D39. Hooks 2, 13. Proof: stages
E0–E2. Waits on dependency 4.

### Phase 5: the macOS app
**M17 macOS app** (category 3). Electron shell with uv bundled and checksummed; first launch with progress (locked
environments for the backend, goldilocks-dft and MLIP; AiiDA profile and daemon; MACE weights checksummed; Ollama
detected and the model pulled through `POST /api/pull`; the doctor, which reports memory for Ollama's model and for
goldilocks-dft's mMACE ranking (owner's decision 28); permission for system notifications asked, with a
test notification); system notifications from M8's notification events and the Dock badge (owner's decision 10);
updates held while runs are paused (D24) with the previous lock kept for one-step rollback; on quit with active runs,
the daemon keeps running if the user agrees; ad hoc signing for internal builds, Developer ID and notarisation once
the owner holds a membership. Implements D20, D21, D24, D48. Hook 18. Proof: a first launch on a clean macOS account
reaches a green doctor; a forced update with a paused run goes to "needs check"; a failed update rolls back; in a
task with nothing in *needs you*, a run that pauses for the user raises one system notification, with no task name
at the default preference, and raises the Dock badge's count by one; a second pause in the same task raises a second
notification and leaves the count unchanged.

### Phase 6: goldilocks-chat
**M18 goldilocks-chat** (categories 3, 5). The light agent from A1's factory (ada D3): `create_agent` with ToolCallLimitMiddleware (6 calls a turn),
ModelCallLimitMiddleware, HumanInTheLoopMiddleware for the predecessor's confirmation tools, `interrupt()` for
choices, a checkpointer; whether the chat profile offers goldilocks-dft's mMACE ranking, given as advice, weighed
against D13.2's parity (the predecessor's card runs it) and one ranking queue shared by every user (owner's decision
28); the chat profile (Find in Databases, DFT, Structure Builder with at most 500 atoms in any
structure it returns, supercells at most 64 times the input cell and 30 s per operation, ada D6 and the ada plan's
owner's answer 3); the chat app; an anonymous owner key from a
signed session cookie, checked on every thread read and write; carried retention and concurrency limits; no shell,
MLIP or AiiDA. Implements D3, D12, D13, D35, D51. Hook 17. Proof: carried e2e specs pass on the recorded model in
CI and on live qwen when the owner runs them, with fixtures recorded against the pinned goldilocks-dft (owner's
decision 27); D3's two fixes; the D35 test; another session's thread cannot be read.

**M19 Switching the website** (category 3; done by the owner). The chat image; switch-over and rollback notes in
ddmms/goldilocks; the notes state that the DFT engine changes from goldilocks-core 0.3.3 to goldilocks-dft, whose
values may differ (dft D4; owner's decision 27). Proof: e2e parity first; the owner switches and rehearses the
rollback.

### Phase 7: the other codes, as goldilocks-dft delivers them (none blocks chat)
- **M20 QE through goldilocks-dft's plugin-shaped tables**: if M9 ran on goldilocks-core 0.3.3, the pin moves (owner's
  decision 27: the client, the fixtures, the replay recordings) and the interim parse route, if it was used, is removed.
  Proof: the same round-trip and D37 tests, unchanged.
- **M21 VASP through aiida-vasp**: first, the pin moves to the goldilocks-dft 0.x release that delivers VASP (dft
  D14; owner's decision 27); S6b (VASP per-site moments); phonons by finite displacements through aiida-phonopy
  over aiida-vasp with supercell and displacement settings from goldilocks-dft and NAC from aiida-vasp's Born charges
  and dielectric tensor (S7 as a real test, compared with QE's LO-TO splitting as a difference); owner's decision 12
  (PotcarFileData never exported; records with VASP outputs flagged "licensed", with a warning at export; committed
  recordings without OUTCAR's POTCAR header blocks, and the check for them); POTCARs from the local library path the
  user sets (owner's decision 11), imported into the AiiDA profile, with substitutions shown on the card; aiida-vasp's
  handlers (custodian a reference only) and its two default monitors (owner's decision 13); a non-collinear executable
  allowed.
- **M22 CP2K through aiida-cp2k**: first, the pin moves to the goldilocks-dft 0.x release that delivers CP2K;
  inputs from goldilocks-dft's plugin-shaped tables, validated against
  `Process.spec()`; D52 per S6c, or "not checked"; **no phonon route** (owner's decision 4).
- **M23 CASTEP through aiida-castep**: as M22, with the release that delivers CASTEP; its phonon route is decided when
  CASTEP is built (owner's decision 4), and if built, D53 applies.
- **M24 First release**: the owner's evaluation results (E2, then E3); user documentation; a "prepare release" PR;
  the owner releases (v4-process D24).

**Decisions to milestones**: D1 PR 2 · D3 M2, M18 · D4, D39, D47 M5 · D5, D29, D30, D35, D40, D44, D51 M12 · D6, D10,
D11 M1, M2 · D7, D28, D32, D38 M16 · D8 M9, M11, M13, M15, M16 · D9 M6–M9 · D12 M4 and each module · D13 M3, M18, M19
· D14, D23 PR 1 · D15 M3 · D16 M15 · D17, D33 M8 · D20, D21 M2, M5, M10, M17 · D22, D37 M9, M20–M23 · D24 M8, M10, M17
· D25–D27, D31 M6 · D34, D36, D42 M7 · D41, D43 M5, M11 · D46, D52, D53 M9 (and M21–M23) · D48 M10, M17 · D49, D50 M14,
M3 · ada D1 to D11: `changes/2026-11-26-ada/plan.md`.

## Risks

| # | Risk | Where | Mitigation |
|---|---|---|---|
| 1 | **goldilocks-dft is the critical path**: written anew (dft D4), its spec still a draft (junwen94/goldilocks-dft#2); 0.1.0 aimed at M9 (dft D9); outputs may differ at each pin move; plugin-shaped tables, VASP/CP2K/CASTEP, LLM channel, spinforge and per-site moments outstanding | M6, M9, M16, M20–M23 | QE over goldilocks-core 0.3.3's frozen API until the pin moves to goldilocks-dft 0.1.0 before M9 (owner's decision 27); the interim parse route only if 0.1.0 is late, then the owner decides (dft D9's Revisit-if); safe degradations (no model-set values until dependency 5; D52 "not checked" until dependency 4; repairs stop at plugin handlers until the catalogue exists); fixtures and replay recordings made again at each pin move; round-trip and D37 tests as the contract |
| 2 | **qwen3.8 27B capability** | M6, M7, M16 | S1 first; constrained choices; code's choice as default; recipes used as they are; arms 2 and 4 measure the gap; D7's and D11's revisit clauses go to the owner |
| 3 | **AiiDA on a desktop** (SQLite + ZeroMQ broker, daemon, sleep) | M5, M8, M17 | S2; polling fail-safe; doctor; D4's revisit clause |
| 4 | **Scope for one maintainer** | all | gates; D8 (task 4 later first); D22 (stage codes); chat reuses shared parts and A1's light agent; the "Not in the first version" lists, here and in the ada plan; Ada adds one module (`slurm`) to M1 to M4's parts, and ada D1's revisit clause lets M5 start if Ada stalls (ada D1 removed "agent first") |
| 5 | **Deep Agents and LangGraph move fast** | M7, M12 | pinned minor versions; public API only; S4 tests kept as regression tests |
| 6 | **Security**: local server, sandbox (Seatbelt is deprecated by Apple; network allowed by default widens what a skill can send out), shared chat, container, supply chain | M2, M10, M12, M18 | M2 security tests; D29 tests on macOS and Linux; skills only from Goldilocks or sources the user adds (D5), enabled one by one (D30); owner key in chat; container defaults; locks, checksums, dependabot |
| 7 | **MACE install and speed on Macs**; goldilocks-dft's mMACE ranking needs 4.3 to 6.3 GB (owner's decision 28) | M11, M17 | S5; CPU float64 default; isolated janus environment; install progress; M17's doctor reports the memory |
| 8 | **Privacy of D7 data and LangSmith** | M16 | private data only in ddmms/goldilocks; evaluators run locally; hashed leak check in CI; inputs hidden in private traces; owner holds the key; shipped builds never trace |
| 9 | **Licences** of carried and ported code and third-party assets | M3, M4, M9, M21 | NOTICE and its check; ported goldilocks-core files cite their commit; phonon viewer and third-party logos dropped; CompMat-Bench and GENIUS strings fetched at test time; VASP replay recordings committed without OUTCAR's POTCAR header blocks, and a check that fails on `VRHFIN`, `TITEL` or `End of Dataset` (owner's decision 12) |
| 10 | **Caching pitfalls** | M5, M9 | S2, S3; version in `prepend_text`; "reused from" on cards; retries that must not reuse a failure turn caching off |
| 11 | **Signing and notarisation** | M17 | ad hoc internally; Developer ID once the membership exists |
| 12 | **Two DFT GUIs drift**: resolved as a maintenance risk, since goldilocks-dft has no GUI and goldilocks-core 0.3.3's is frozen (owner's decision 26); that frozen GUI, on the predecessor's site until M19, will differ from this one once the pin moves | M4, M19 | settings forms from goldilocks-dft's capabilities (owner's decision 9); M19's notes name the change |
| 13 | **Switching the website** | M19 | e2e parity first, recorded against goldilocks-dft once the pin has moved; the switch also changes the DFT engine from goldilocks-core 0.3.3 to goldilocks-dft, which M19's notes state (owner's decision 27); rollback by pinning the image |

The riskiest steps are M8 (behaviour across crashes) and M9's parameter hand-over (physics).

## Proof

**The check.** `bash tools/check.sh` ends `check: all passed` (exit 0) or `check: FAILED`. It runs: `uv lock --check`
and `uv sync --locked --all-packages`; `ruff check`, `ruff format --check`, `mypy`; `pytest -m "not live"` (unit,
AiiDA integration on a test profile with SQLite, the broker, localhost and replay stand-ins, offline tool
examples, recorded-reply model tests, the import boundary); `light_env.py` for the chat and the Ada environment; `no_shell.py` (from A4); `registry_sync.py` (frontend registry and
types in sync; prompts and skills name only registered tools; no duplicate IDs; examples and return schemas
present); `budgets.py`; `english_only.sh` (no CJK outside `frontend/packages/ui/i18n/*.json`), `notice.sh`,
`md_links.sh`, the records lint and the checks' own tests, `no_tracing_defaults.py`; frontend `npm ci`, eslint, strict `tsc --noEmit`, vitest, both Vite builds, Playwright on
the recorded-reply model. CI runs it on `ubuntu-latest` and `macos-latest` (macOS adds the Seatbelt tests and an
unsigned app build); only the Linux run gates a merge, and a PR whose proof names macOS shows a passing macOS run of
its latest commit (owner's decision 31). Tests marked `live` (real Ollama, a real cluster, live services) never run
in CI; the owner runs them and records the results in the PR.

**The replay tier.** Stand-in executables for pw.x, ph.x, q2r.x and matdyn.x, registered as localhost codes, return
a recorded output only if the input is byte-identical, and fail loudly otherwise, so any change to the hand-over or
the rules fails offline. The owner records them once with a real code on public structures.

| Test | Decision | A pass | Milestone |
|---|---|---|---|
| Cap tests | D25 | a plan or job beyond any cap is refused before the card or pauses with a beyond-cap card; an edit that exceeds the compute-time cap is refused; a scripted model cannot answer an approval | M6 |
| Stale answer | D31 | an answers file whose ID is not pending is refused, the run stays paused, the refusal is recorded | M6 |
| Sandbox | D29 | a script cannot read an API key from the environment, the credentials file, the AiiDA profile or database, or files outside the task folder, and cannot write outside it; network access works by default (owner's decision 6); passes on macOS and in the container | M12 |
| Chat and Ada have no shell | D35, ada D10 | no shell tool in the chat or Ada registry; no deepagents in either environment; no shell route; `no_shell.py` allows processes only in listed files | M18, A2, A4 |
| Round trip | D22, D37 | every goldilocks-dft value, non-default ones included, appears unchanged in the builder read back from the dry run; no key beyond those values and a reviewed list of plugin plumbing keys; the starting-magnetisation pattern matches the intended ordering | M9, M20–M23 |
| Ordering kept | D52 | an AFM run ending FM is "not kept" and left out of the ranking; a collapsed site gives "not kept"; a global sign flip is still "kept"; no parsed moments gives "not checked"; card and record show the final moments | M9, M16 |
| Polar flags | D53 | a gapped binary with non-zero Born charges gives "LO-TO correction applied"; a metal "not applicable"; a phonon route without NAC support shows "LO-TO correction not applied" on card and report; no renderer shows polar phonons without a note; CP2K offers no phonon route | M9, M11, M21–M23 |
| Number checker | D46 | a number missing from the record triggers one rewrite, then a visible mark; a number that matches only an identifier is refused; Ry and eV conversions pass | M9 |
| Size budgets | D11 | an over-budget prompt or skill fixture fails check | M1, M12 |
| Import boundary | D1, ada D8 | the planted import fails; the chat and Ada environments have no heavy packages; goldilocks_ada and goldilocks_chat import neither each other nor agent code | PR 2, A0 |
| Offline examples | D10 | a tool without examples fails; every example passes on stand-ins | M1 |
| Crash test | D33, D17 | the server as a real subprocess, SIGKILLed and restarted after a model reply, inside a submit node before `submit()`, after `submit()` before the checkpoint, while paused, while a job ends with the server down, during a resume, while a card is answered, mid fan-out: every thread reaches its expected state, no key has two AiiDA processes, unclear cases go to "needs check" | M8 |
| Forced update | D24 | with a paused run, an update that renames the paused node gives "needs check"; the status command lists the run; the previous lock rolls back in one step | M8, M17 |
| Background start | D34 | a replayed `start_run` opens no second thread; a mid-turn card waits | M7 |
| Caching | D39 | a cached failure is not reused by a retry; a new code version gets a new Code and no cache hit | M5, M9 |
| No tracing | D48 | builds start with tracing off and no `LANGSMITH_*` defaults | M10, M17 |
| Leak check | D32 | a planted reference pick or key value in a recipe, skill or prompt fails CI through the hashed secret | M16 |

**Evaluation in stages (D38).** E0, during development: a small standing first-step set (T11-01; tool choice, D27
picks, structured output), on recorded replies in CI and live by the owner at each prompt or catalogue change. E1,
public tasks, run by the owner: task 1's cross-check set, task 3 on public structures, CompMat-Bench C06 and C07
(fetched at test time; only what the first version can do). E2, the first D7 evaluation: one funnel round on fixed
candidates, five arms, paired, failures scored zero, bootstrap intervals, the evaluator frozen and versioned first
with its hash recorded, private data from ddmms/goldilocks. E3: all three rounds plus held-out compositions.

## Carry-over list (D13)

Source `stfc/goldilocks-agent` @ `ea757c7`. Each carried file starts with a line citing its source path and
`ea757c7` and is listed in NOTICE; comments citing the Chinese design doc are rewritten in English.

| Component | Source | Action | Why |
|---|---|---|---|
| Self-hosted qwen options | `graph.py` `resolve_model`, `_self_hosted_options` (22e6ee8) | with changes | into the model layer |
| Single system message | `graph.py` `system_message` (edcb5ee) | with changes | prompt builder from the registry |
| Orphaned tool-call repair | `graph.py` `_repair_orphaned_tool_calls` (5a037d8) | with changes | middleware; also prevented at the source |
| Parallel tool-call split | `graph.py` `add_tool_call_delta` (6473803, #149) | with changes | re-checked under ChatLiteLLM (S1) |
| One tool call per node run | `graph.py` `call_tool` (c7bfc57) | rewrite | ToolNode in `create_agent`/Deep Agents; behaviour kept by tests |
| Tool budget with wrap-up | `graph.py` (b345ffe, #151) | rewrite | ToolCallLimitMiddleware plus a wrap-up note |
| Profiles and prompt | `agent_profile.py` | rewrite (prompt with changes) | profiles from the registry |
| SSE protocol and chat routes | `server.py` (chat, history, drafts, bundles, preferences, projects, conversations, structure match and fetch, concurrency) | with changes | server kit; typed frames; ownership checks |
| MLIP routes | `server.py` `/api/mlip/*` | drop | aiida-mlip (D41, D43) |
| Core GUI forwarding | `server.py` `core-server/ensure`, `_proxy_to_core` | drop | D12, D18 |
| Credentials endpoint | `server.py` `/api/credentials` | with changes | agent only; 0600; never visible to the sandbox |
| Configuration | `config.py` | with changes | per form; no tracing defaults |
| Store | `store.py` | with changes | owner and project keys, schema version |
| Idle-chat retention | `chat_retention.py` | as-is, re-keyed | shared-instance policy |
| DFT drafts | `dft_draft.py` (#150, #152, #153) | with changes | revisions, 409 |
| goldilocks-core client | `core_api.py` (e829897) | with changes | the goldilocks-core 0.3.3 client with its version gate until the pin moves; goldilocks-dft's client is then written against its new API (dft D8; owner's decision 27) |
| Starting core | `core_server.py` (bf093bd) | with changes | goldilocks-core 0.3.3, then goldilocks-dft (command `goldilocks-dft`, dft D6, with its per-launch token, dft D19), each in its own environment |
| Core pin | `core_pin.json` | with changes | 0.3.3, then goldilocks-dft |
| CLI | `cli.py` | rewrite | one entry per form; `status` |
| Tool plumbing | `tools/__init__.py`, `tools/context.py` | rewrite | the registry |
| DFT Workbench tools | `tools/dft_workbench/*.py` | with changes | the DFT module |
| Find in Databases | `tools/structure_search/*.py` (c07a6d7, e2cc552) | with changes | typed Materials Project records; declare pymatgen |
| MLIP Playground | `tools/mlip_playground/*.py` | rewrite | aiida-mlip; result models as a start |
| Isolated janus environment | `mlip-cli/pyproject.toml` | with changes, if S5 confirms | janus code environment |
| Band YAML renderer | `mlip-cli/render_band_yaml.py` | drop | MLIP phonons (owner's decision 14) are drawn by Post Analysis's phonon analysis (Claude's reading; M11 checks) |
| Unit tests | `tests/test_{core_api,core_pin,core_server,dft_draft,store,chat_retention}.py`, `tests/tools/test_{dft_*,structure_search}.py` | with changes | safety net |
| Graph and server tests | `tests/test_graph.py`, `tests/test_server.py` | with changes | re-targeted at middleware |
| MLIP, compose, README tests | `tests/tools/test_mlip_playground.py`, `tests/test_docker_compose.py`, `tests/test_readme.py` | drop or rewrite | replaced |
| Tool-choice evaluation (#68) | `tests/eval/tool_choice.py` | with changes | English prompts; seed of S1 and E0 |
| App shell | `app/src/App.tsx` | rewrite | 10,878 lines in one component |
| Structure files | `app/src/utils/structureFiles.ts` (+ test) | as-is | |
| Viewer | `app/src/components/WeasStructureViewport.tsx` | with changes | subject to M4's comparison |
| DFT review | `app/src/dftReview.ts` (+ test), `components/DftReviewCard.tsx` | with changes | the DFT card |
| Draft sync | `app/src/dftDraftSync.ts` (+ test) | with changes | drops the embedded workspace |
| Embedded core glue | `app/src/dftWorkbench.ts`, CoreWorkbench* components, `app/vendor/goldilocks-workbench-0.3.3.tgz` | drop | D12; cards are ported from core's sources instead (owner's decision 9) |
| Bug report | `components/BugReportDialog.tsx`/`.css` | with changes | target this repository; never auto-submits |
| Translations | `TRANSLATIONS` in `App.tsx` (en, fr, de, zh, it) | with changes, all five | into `i18n/` (owner's decision 8) |
| Recorded core fixtures | `app/src/__fixtures__/core/*.json`, `app/scripts/record-core-fixtures.mjs` | with changes | test fixtures |
| Phonon viewer | `app/public/phonon/**` | drop | third-party, no licence file |
| Third-party logos | `app/public/mode-icons/{aiida,janus-core}.png` | drop | our own icons; our SVGs carry as-is |
| Saved 404 page | `app/public/data.json` | drop | unused |
| End-to-end tests | `app/e2e/*.e2e.ts`, helpers, `Si.cif`, `Fe_bcc.cif` | with changes | chat's parity gate |
| Dockerfile, compose | `Dockerfile`, `docker-compose.yml` | with changes | `deploy/agent`, `deploy/chat`; D20 defaults |
| Image workflow | `.github/workflows/docker-publish.yml` | with changes | `images.yml` |
| Dependabot, issue template | `.github/dependabot.yml`, `ISSUE_TEMPLATE/agent-app-bug.yml` | with changes | |
| Shared-instance deployment | `deploy/stfc-cloud/**`, `app/.env.stfc-cloud` | not carried | ddmms/goldilocks (v4-process D12) |
| Docs | `mkdocs.yml`, `pages.yml`, `docs/*.md` | drop for now | Chinese design doc never copied; English docs later |
| Scripts | `scripts/bump_core.py`; `scripts/e2e_web.py` | rewrite; with changes | pin only; local chat e2e |
| Agent instructions | `AGENTS.md` | rewrite | V4 process |

## goldilocks-dft dependencies (input to goldilocks-dft's records)

goldilocks-dft returns plain data and runs nothing (owner's decision 5), apart from its mMACE ranking of magnetic
orderings, given as advice (owner's decision 28, which overturns decision 5 in part). In the order the Workbench needs
it:

| # | Need | Decision | Waits | If late |
|---|---|---|---|---|
| 1 | every goldilocks-core 0.3.3 capability the Workbench uses, met by goldilocks-core 0.3.3 until the pin moves, then by goldilocks-dft's new API (OpenAPI, typed errors) in releases that can be pinned: capabilities listing every known setting (M4, M6); human values validated and recorded, with the below-recommendation note (D26); QE pseudopotential manifests with a sha256 per file (M5, M9); a resource estimate per job (M5, M6, hook 5); all input errors at once, with closest keys (M3); orderings from the enumeration (M3); the mMACE ranking of orderings, as advice (M4's magnetic-orderings card; dft D10); the bundle (A-1) (dft D8, D16; owner's decision 27) | QE first | M3, M9 | — |
| 2 | QE parameter tables shaped for aiida-quantumespresso (the translation layer, owner's decision 5) | D22, hook 8 | M9 | interim: the plugin's own parser on goldilocks-core's native input, for pw.x inputs without a Hubbard U or a band path only (S3), bands, DOS, phonons and +U held until the pin moves; removed in M20 |
| 3 | `/ready` that tells installing from failed, with progress | D21 | M17 | 503 as "installing", with a timeout |
| 4 | spinforge (as in goldilocks-core's #310), per-site spins in ordering records | D15, D52, hook 2 | M9 (D52 live), M16 | D52 reads "not checked" |
| 5 | LLM values for the functional and pseudopotential table (as in goldilocks-core's #258) | D22, D37 | M6 | the model sets no values; the user edits as human values |
| 6 | structured per-parameter reasons with rule ID and version | D26, hooks 8, 9 | M6 | show `source` and `source_note` |
| 7 | a settings catalogue marking physics vs numerical-stability settings | D9.7 | M8, M9 | plugin handlers, then the user |
| 8 | an LLM channel for every setting goldilocks-dft knows | D22, D37, D9.7 | M8, M9 | as rows 5 and 7 |
| 9 | a method signature on every result | hook 1 | M9, M21 | the Workbench assembles code and version, functional, pseudopotential checksums |
| 10 | intended per-site moments in µB with per-code conversion | D52, D15 | M16, M21 | — |
| 11 | Hubbard U keyed by code and projector | D22 | M21 (warning in M9) | the card warns when U came from another code |
| 12 | per-element pseudopotential manifests for POTCAR, CP2K, CASTEP | D22 | M21–M23 | — |
| 13 | VASP settings, rules and plugin-shaped tables; POTCAR substitution for approval | D22 | M21 | — |
| 14 | VASP phonon settings for finite displacements (supercell, displacement amplitude) and Born-charge/dielectric settings per code | D53, owner's decision 4 | M21 (M23 if CASTEP phonons are built) | "LO-TO correction not applied" |
| 15 | a polar-insulator rule (gap and non-zero Born charges) | D53 | M9, M21 | the Workbench's proposal in "Spec items resolved here" |
| 16 | CP2K settings, rules and plugin-shaped tables | D22 | M22 | — |
| 17 | CASTEP settings, rules and plugin-shaped tables | D22 | M23 | — |
| 18 | finding codes for each code's input rule checks | Concern list | M21–M23 | — |
| 19 | total-charge setting reserved and refused; cost class on method recommendations | hook 8 | the pin move (owner's decision 27), or M20 | — |
| 20 | spin space group in ordering records | hook 2 | M16 | field left empty |
| 21 | goldilocks-dft 0.1.0 on PyPI, a new package written anew beside the frozen goldilocks-core (dft D4, D7), and the pin moved to it | D18 | before M9, in a PR of its own (dft D9; the step is Claude's reading, owner's decision 27) | keep the goldilocks-core pin; rows 2 to 20 take their "If late" column; the owner decides (dft D9's Revisit-if) |
| 22 | MCP streamable HTTP and publish root (as in goldilocks-core's #302–#304); #300's typed errors come with row 1's new API (dft D16) | roadmap | not needed by the first version | — |
| 23 | ab initio MD settings | D37 | not in the first version | — |

goldilocks-Ada's needs (A-1 to A-3: a bundle, each step's executable and outputs in the manifest, a current SCARF
profile) are listed in `changes/2026-11-26-ada/plan.md`.

## Code-review candidates

Design references only; no code from other projects is copied (D23). Avoid items from VASPilot, MatSciAgent, A3HT
and CACTUS are used only where another system supplies a code pointer (code-review decisions-log row 92).

**The top 15**

| # | Candidate | Used? | Where |
|---|---|---|---|
| 1 | every parameter reaches the builder unchanged (round trip) | yes | M9, with D37's allowlist |
| 2 | one validate-before-execute path; no automatic retry of side-effecting tools | yes | M1 |
| 3 | structured tool status; checks fail closed | yes | M1, check form |
| 4 | robustness suite and routing set for qwen; flat schemas; GENIUS strings fetched at test time | yes | S1, E0 |
| 5 | prompts and skills generated from the registry; CI for unknown and duplicate names | yes | M1, M12 |
| 6 | executor harness with scripted models: nested interrupts, real restart, forced update, crash phases | yes | S4, M7, M8 |
| 7 | requested-versus-produced check after every step | yes | check form |
| 8 | a concrete DFT check list | yes | M9 |
| 9 | a phonon route and phonon checks | yes | QE DFPT; VASP finite displacements; CP2K none |
| 10 | validated submission seam (builder validation, dry run, nothing stored before approval) | yes | M6, M9 |
| 11 | one AiiDA owner thread; state holds only references | yes | M5 |
| 12 | matched protocols and MLIP admission rules for task 3 | yes | M11 |
| 13 | MLIP sanity checks that fail the step | yes | M11 |
| 14 | write-ahead record for turns; process-group kills | process groups only | checkpoints with pending next nodes show cut-off turns; D33 rejects a third store and D17.5 a ledger |
| 15 | doctor with a broadcast round trip and daemon diagnosis | yes | M5, M17 |

**Conflicts, resolved**

| Conflict | Resolution |
|---|---|
| slips: reject with a reason, or alias silently? | reject with a reason and a "did you mean" (D10); JSON-type conversion only; no aliasing of names, paths or IDs |
| structure IDs: content hash or AiiDA UUID? | the UUID links everything (D43); the content hash is an attribute for de-duplication and identity checks |
| stopping a run | a user action, confirmed each time; stops new submissions; killing running jobs is a separate destructive confirmation; nothing killed automatically (D10, D17.6) |
| steering on resume | only as a revised plan (D42); text typed at a card is a rejection with feedback |
| resident MLIP service or aiida-mlip? | aiida-mlip with batched CalcJobs (D43) |
| canary runs | later; the dry run and the wizard's test job stay |
| unavailable tools | left out of the catalogue; shown disabled with the reason in the GUI |
| network in the sandbox | allowed by default (owner's decision 6) |
| approval for local MLIP CalcJobs | none; counted against the card's caps (owner's decision 7) |
| reverting a task | later |

**By component** ("no" means not used, with the reason)
- *Registry, tools, small-model robustness.* Used: ChemGraph's availability checks binding only chosen tools;
  aiida-agents' declared write access with the strictest default; ToolUniverse's descriptor split, validation layer
  (fixed as above) and error envelope; CatMaster's wrapper hygiene; LLaMP's typed database tools (units re-checked);
  Masgent's precondition validators; matsim-agents' registry and AST boundary test; IDs plus summaries (VASPilot,
  Paimon, MDCrow, El Agente); ChatMOF's one source for allowed values and the check; MatBrain's validation before
  dispatch; Masgent's history truncation keeping calls with results; ToolUniverse's valid-JSON truncation; Paimon's
  per-role token audit; aiida-agents' explicit `num_ctx`; matsim-agents' prompt saved before sending and staged
  qualification on the real structured-output path. No: ChemGraph's worker search (D27 keeps the catalogue in
  view); MatBrain's lower-temperature retry (D9.9: one rewrite); query plans before lookups (D50); an MCP adapter
  (D10).
- *Cards and approvals.* Used: CatMaster's strict validator (strict path only) and interrupt-safe error middleware;
  ChemGraph's required reasons (LLM values, destructive calls), skipping answered calls, free text as rejection;
  DFT Agent's digest-bound approval re-checked at launch; aiida-agents' triage (one rewrite); Aitomia's typed
  interrupt payloads; DFT AutoPilot's seven-part card with sources and reasons; resolved inputs shown; GENIUS's
  live step timeline; Masgent's one tool layer for GUI and agent. No: Paimon's interaction profiles (D25's caps);
  ChemGraph's automatic-approval cap (no automatic mode); "supply the result myself" (later).
- *Planner and executor.* Used: El Agente's constrained router, explicit routing failure, skip when inputs are
  determined; A3HT's typed single decision; matsim-agents' bounded LLM role with raw reply saved; Paimon's typed
  contracts; MatOS's closed set of check kinds with codes and hints; AutoDFT's plan validation (unknown fields
  rejected); GENIUS's repair budget in state; aiida-agents' IDs only from tool outputs; CatMaster's child thread IDs
  and one turn at a time; AtomisticSkills' funnel stage contracts; DREAMS's decision on every result before
  advancing. No: running plans through Deep Agents' subagent mechanism (D34 rejected it); MatOS's per-run version
  pin (D24); MASTER's selection loop (not in the first version); self-applying patches (D42).
- *AiiDA, watcher, recovery.* Used: aiida-agents' submission seam, UUID references (round-trip tested), thread
  discipline, failure diagnosis (without private attributes), daemon diagnosis and doctor; CatMaster's resume only
  on a matching pause, delivery once, crash test; MatOS's side-effect classes and run/node keys; ChemGraph's session
  driver with a real OS restart; matsim-agents' versioned recovery policy as recorded events; DREAMS's follow-up
  list on wake; Paimon's submit-stop-wait in code. No: ChemGraph's journal and a "submitting" marker (no ledger,
  D17); QUASAR's write-ahead file (see row 14); job packing (T08-04, S9); custodian handlers (aiida-vasp's).
- *DFT routes and checks.* Used: aiida-agents' `Process.spec()` validation for CP2K and CASTEP inputs and protocol
  introspection for QE and VASP; parser flags read from plugin outputs; DREAMS's convergence decision that refuses to
  guess; matsim-agents' method signature and replay tier; validation before submission as the dry run; POTCARs from a
  local library path the user sets (owner's decision 11; was "on the HPC side through goldilocks-dft"); MDCrow's round
  trip with non-default values. No: keyword validation against installed versions, parameter bases, INCAR patching and
  accuracy floors (all goldilocks-dft's; it holds the one input writer); in-flight monitors of our own (D17.6; the
  plugins' own are used, owner's decision 13).
- *MLIP.* Used: matsim-agents' bootstrap gate; OpenClaw's admission rules; El Agente's hull with references relaxed
  by the same MLIP; MatBrain's sanity checks made to fail and its one-functional-family hull; model cards; device
  selection as a design. No: committee gates (T04-01); a resident service (D43).
- *Structure Builder.* Used: CatMaster's versioned operation union and contact check; a sanity check after each step
  that fails; Scientific Agent Skills' symmetry tolerance sweep; pymatgen's ZSL builder (dependency) for interfaces;
  matsim-agents' magnetism contract keyed by atom ID; DFT Agent's typed operations with a source site index. No:
  pymatgen's enumerator and Masgent's matcher (spinforge through goldilocks-dft, D15); adsorbate rules (surfaces
  line is later).
- *Skills, sandbox, shell.* Used: AtomisticSkills and Scientific Agent Skills lints (in goldilocks-skills and our
  loader); CatMaster's per-run snapshot; ChemGraph's read-only bundled skills and source precedence; triggers
  evaluated in code; promotion statuses for D44; skills offered only when their requirements are present. No:
  workspace discovery (D5); vendoring (D40's record); a network deny-by-default (owner's decision 6).
- *Literature and databases.* Used: CatMaster's legal acquisition, expected-paper check, FTS5 index and DOI check;
  metadata never presented as full text; database text as untrusted data. No: browser fallback (D49).
- *Reports and numbers.* Used: DFT Agent's evidence gate; aiida-agents' grounding (with the identifier lesson);
  DREAMS's cited numbers; CatMaster's closing gate; one ID function (AiiDA UUIDs plus D36 names).
- *Evaluation.* Used: MASTER's replay oracle and bootstrap; DFT-Agent Bench's scores re-derived from raw outputs,
  void runs and paired frozen subsets; CompMat-Bench packages fetched at test time; VASP Agent's ablation and
  responder; MatBrain's leakage audit; LLaMP's normalised self-consistency; AutoDFT's ablation flags; MDForge's
  stratified split. No: A3HT's replicate stop rule (T01-43).
- *Server, app, container.* Used: ToolUniverse's server security and uv launch protocol; AtomisticSkills' readiness
  marker keyed by the lock hash; numbered doctor checks; ChemGraph's saver discipline and headless receipts; DREAMS's
  WAL with full sync and atomic writes; container discipline (no moving-head pre-cache, no `.env` pass-through). No:
  engine installs (D47).
- *DFT AutoPilot session* (presented, never answered). Used: sources and reasons on the card with a reason required
  for overrides; VASP-calibrated U not used under QE's ortho-atomic projectors without approval; slips rejected; the
  seven-part card; moment checks before inputs are written. No: a goldilocks-dft package for other hosts (T10-02).

## Hooks checklist

Data fields and interface shapes only; anything needing new UI, a new parser, a new dependency or HPC time waits.

| # | Hook | First version implements | Milestone | Waits |
|---|---|---|---|---|
| 1 | method signature on every value | all fields (SOC and dispersion off/none), the comparison rule (same signature: values; different: trends and differences, never values), a production/rehearsal label | M9 | full signature from goldilocks-dft (9) |
| 2 | every magnetic ordering kept | energy per formula unit, label, initial and final moments with unit and integration method, D52 mark, symmetry, same settings for all orderings | M9, M16 | cell mapping, spin space group (4, 20) |
| 3 | expensive outputs kept | force constants, dielectric tensor and Born charges, stress tensors, ionic steps, DOS arrays as typed outputs; remote folders kept; an energy-volume field shape | M5, M9 | equations of state (T01-08) |
| 4 | research record ready for export | header fields, UUIDs, licensed/private flags | M7 | — (owner's decision 12: POTCAR files never exported; records with VASP outputs flagged "licensed", a warning at export) |
| 5 | usage accounting; HPC only through AiiDA | model counters, job tags, requested beside used resources, empty estimate field, limits as data, templates with a per-user part, open transport options, resumable "cannot authenticate", CalcJob import as the only route in | M2, M5 | accounting confirmed on the target cluster (owner, live) |
| 6 | generic D16 harness | named versioned rules, any number of arms, fixed labels, pre-registered metric, pluggable reference, comparator | M15 | — |
| 7 | one value record | evidence kind, empty uncertainty, accuracy target | M1 | — |
| 8 | goldilocks-dft recommendation records | consumes them and the plugin-shaped tables; a computed U entered as a human value pointing to its process | M3, M9, M20 | goldilocks-dft (2, 6, 7, 19) |
| 9 | event entries written by code | failures and repairs, card edits, unknown settings, D27 picks, relaxation start and step counts | M7 | — |
| 10 | funnel as per-candidate state | identity, selector step, routing categories, recorded cuts, objectives, stop condition, candidate caps | M13 | seeded random selector is a slot |
| 11 | Structure Builder with a full record | occupancies with "needs ordering", seeds, mappings, identity checks, generator records, ranked substitutions with who chose each, typed strain/defect/slab parameters | M3 | — |
| 12 | MLIP layer ready for several models | list of model IDs, model cards, per-structure errors by model, device and hardware records, reserved MD block, room for GPU hours and "adopt model" | M11, M6 | other models (D41) |
| 13 | evaluation and model-layer plumbing | labels, generic package runner, prompt levels, step counts, dry-run export with reason codes, recorded replies, planning logs, self-refreshing credentials | M2, M9, M16 | — |
| 14 | registry as data | IDs, versions, hashes, typed I/O, classes, caps, origin, tags; recipes as plans with open slots; source-prefixed names; stateless AiiDA queries; waiting never a tool; MCP export off; one-command module template; typed evidence on drafts | M1, M6, M12 | the MCP decision (Open) |
| 15 | executor entry without a model | plan in, record and UUIDs out, answers file, plan hash on approval, headless typed endpoints | M6, M7 | — |
| 16 | Post Analysis as a registry | named calcfunctions with units, one spectrum type, plots from a typed spec with data saved, renderer Python API, a viewer that plays frames | M4, M9 | trajectory player (T06-01) |
| 17 | owner and project keys; queryable results | identity only from the session; keyed records; one group per task; key results as AiiDA values; read-only diagnosis; live reads only in the job's folder | M2, M5, M8, M9, M18 | project workspaces (X-01) |
| 18 | one notifier and one status | typed events; one status for the status command, GUI and self-check; system notifications in the macOS app, T06-05's desktop notice brought forward by owner's decision 10, as typed events of the one notifier, with no task or material name unless the user turns on the D51 preference that adds the task's name (off by default) | M2, M7, M8, M12, M17 | T06-05's email and team-chat messages |
| 19 | literature and database records | citation update status, measured/computed marks, method context in goldilocks-dft's names, tagged index, reusable indexer, origin of user PDFs, Materials Project records by code, typed structure requests | M3, M14 | — |
| 20 | DFT codes as registry entries | rule set, plugin and workchain, parser, version, licence note, route status, non-collinear executable allowed, reader interface, reusable D26 comparison | M9, M21–M23 | — |

## Spec items resolved here

| Item | Resolution | Owner to confirm? |
|---|---|---|
| D1 layout | uv workspace with four packages (ada D8), npm workspace, `desktop/`, `deploy/`; light modules in the shared package, AiiDA and MLIP in the agent, Post Analysis functions shared and wrapped as calcfunctions in the agent (ada D11); AST and environment boundary tests | no |
| goldilocks-Ada (ada spec) | order of work, spike S10, Structure Builder's limits on the shared chat instance, Ada's caps, the reader of fetched results: `changes/2026-11-26-ada/plan.md` | decided (owner, 2026-11-26) |
| D9.8 qwen first | S1 before M2 and M6; if `tool_choice` is ignored, forced choices use a schema-constrained `format` | no |
| D9 known costs | typed interfaces (M1), checker (M6), executor (M7) | no |
| D9 "registered as CompiledSubAgent", read with D34 | D34 rejected running the executor through Deep Agents' `task` and a shared state key; approved plans start from `start_run` on their own background thread. No CompiledSubAgent in the first version unless S4 shows a need; S4 showed none: the executor ran on a thread of its own, started by a tool, and its pauses reached the user through our server (`spikes/S4-interrupts-resume.md`) | no (settled by D34) |
| D10 output caps | 1,200 tokens of valid JSON per tool result, with a pointer to the full result. S1b kept it: the 15 predecessor cases whose history carries a review result of about 2,900 tokens passed 128 of 135 calls (95%; the other 21 cases 188 of 189), and no failure stated a value of its own, so the cap is kept for the history budget, not for accuracy: a larger one would fill the verbatim history after four results (`spikes/S1b-qwen-routing.md`) | no; calibrated by S1 |
| D11 size budgets | `num_ctx` 32,768; reply reserve 4,096; system prompt ≤ 1,500; catalogue ≤ 1,200 (≤ 40 per line; S1b measured tool recall up to an 81-line, 1,221-token catalogue, so a longer one needs a new measurement first); skill descriptions ≤ 1,500 total (≤ 60 each); one official SKILL.md ≤ 2,000 (third-party bodies over 4,000 refused at load); step-2 prompt ≤ 4,000; router prompt ≤ 3,000; verbatim history ≤ 12,000, then code-written summaries; checkpoint ≤ 16 KB per step; chat keeps 6 calls a turn; all in `budgets.toml`, checked with the Qwen tokenizer. S1a and S1b support the other values they measured (`num_ctx`, reply reserve, system prompt, step-2 prompt, verbatim history); the rest stand untested | no; calibrated by S1 |
| D13 carry-over | as in the carry-over list; all five UI languages carried (owner's decision 8) | no |
| D32 tolerances and weights | weights in the owner's order: final picks 0.30, funnel decisions 0.22, key values 0.18, magnetic ground state 0.14, structure and symmetry 0.10, interventions 0.06; tolerances per field in the private file, fixed before any arm runs, none tighter than the reference workflow's measured spread or, for MLIP values, the MLIP's validated error; k = 3 | yes (numbers kept in ddmms/goldilocks) |
| D32 rule 6 leak check in CI | salted hashes of the reference picks and key values as a repository secret managed by the owner; CI fails on a match; full check run privately by the owner | no |
| D33.1 continue or retry | cut off in a conversation model call or tool: the user is offered a retry; in `start_run`: reconcile using the derived ID; executor in a "run again" or "skip if done" node: continue; in a submit node: rerun with the key; in a router call: continue, or wait out an outage; unclear: "needs check"; found from checkpoints' pending next nodes | no |
| D39 caching pitfalls | version in the Code's `prepend_text`, one Code per version; "reused from" on cards and in the record; retries after environmental failures turn caching off for themselves; S2 lists invalidating exit codes | no |
| D41 MACE per platform | CPU float64 default on macOS; MPS float32 only if S5 shows agreement within the check tolerances (S5 measured the differences, but M11's check tolerances do not exist yet, so this stays open; MPS also needs a float32 copy of the checkpoint); CPU wheels in the container (S5: PyTorch's CPU index); isolated janus environment if S5 allows (S5: it works if the Code clears `PYTHONPATH`); weights checksummed at first launch (S5: the downloaded checkpoints can be; a float32 copy made on the user's machine is the same file each time on one platform, so its digest would be pinned per platform) (`spikes/S5-aiida-mlip-mace.md`). S5 measured aiida-mlip 0.3.0 with janus-core 0.7.6; since 2026-11-29 aiida-mlip comes from its main branch with janus-core 0.9.9, and M11 rechecks these facts on the version pinned then ("aiida-core and aiida-mlip versions") | no |
| D43 how checks are written | check kinds in code, tested, with ID and version, reading AiiDA data only; thresholds as registry data with units and sources; outcomes passed, failed, not checked, insufficient data, check error (the last three of failed/insufficient/error block the step); derived values from calcfunctions | no |
| D52 tolerances | a site collapsed if \|m\| < max(0.1 µB, 0.1·\|m₀\|); flipped if its sign differs after one allowed global flip; "kept" if none collapsed or flipped; an ending matching another ordering is named but still left out; "not checked" when the plugin gives no per-site moments; rule and values recorded with each check; S6a/S6b calibrate. S6a, a desk check, gave QE's reading: µB per site, integrated over a sphere of radius R per species, to 1e-4 µB, from aiida-quantumespresso's `output_trajectory`, with no unit stored; it could not calibrate; the owner chose (2026-11-29) to calibrate on real QE runs in M9 (`spikes/S6a-S9-desk-checks.md`) | no (category 1 PR) |
| D53 polar detection and VASP hand-over | goldilocks-dft's rule decides (dependency 15); Workbench proposal: a gap, at least two elements, largest \|Z*\| > 0.1 e; VASP: a calcfunction builds aiida-phonopy's NAC parameters (units, cell frame, atom order, neutrality sum rule, symmetrised), tested against QE's LO-TO splitting on the same structure as a difference. S7: no unit conversion and no transpose; vasprun.xml's `epsilon`, never `epsilon_ion`; the Born-charge run on the StructureData of aiida-phonopy's `get_primitive_cell()`, checked against it, since aiida-phonopy checks only the atom count; aiida-phonopy 1.8.0 does not install beside aiida-mlip 0.3.0 (1.2.1 does, with the same contract) but resolves beside aiida-mlip's main, which the owner chose on 2026-11-29 until a release supports aiida-core 2.9, a change made in its own PR, junwen94/goldilocks-workbench#18 ("aiida-core and aiida-mlip versions") (`spikes/S6a-S9-desk-checks.md`) | threshold: in goldilocks-dft's records |
| Phonon route for task 1 | QE DFPT; VASP finite displacements through aiida-phonopy with settings from goldilocks-dft; CP2K none; CASTEP decided when built | decided (owner's decision 4) |
| Where parameters become plugin inputs | goldilocks-dft returns plugin-shaped plain data; the Workbench only builds builders from it (owner's decision 5); interim QE parse route only if dependency 2 is late | decided |
| Resuming a composed plan | one fixed interpreter graph reading the hash-checked plan from its state | no |
| Key at job creation | reserved prefix in `metadata.label`, set at node creation, on the work chain only; extras cannot be set at creation, and the label stays editable afterwards (S3, `spikes/S3-submission-key.md`) | no |
| ZeroMQ broadcasts | S2, before M5 and M8 | no |
| aiida-core and aiida-mlip versions | aiida-core 2.9 for SQLite with the ZeroMQ broker; aiida-mlip from its main branch at commit `0a7becb`, as GitHub's archive of it, until a release supports aiida-core 2.9, then from PyPI again; a goldilocks-agent release before then keeps the source; replacing the 2026-11-26 choice of 0.3.0 from PyPI ("aiida-core and aiida-mlip versions", under "Files that change") | decided (owner, 2026-11-26; aiida-mlip changed by the owner on 2026-11-29) |
| LangSmith data | an EU-region organisation; the owner holds the key; public tasks fully traced; private datasets carry inputs only, evaluators run locally, traces hide inputs and outputs; arm 4 runs private tasks only with a provider the owner approves | yes |
| D7 comparison with private data | evaluators run locally from ddmms/goldilocks; the public repository has the schema, runner and hashed leak check | no |
| Reading CatMaster's code | done in code-review memo 01; each PR re-reads the cited files, design only | no |
| Code-review README section 5 checks | broadcasts and monitors: S2; handlers: S3; Deep Agents skills and interrupts: S4 (`spikes/S4-interrupts-resume.md`; M12 uses a flat snapshot, since Deep Agents keeps a thread's skill list in its checkpoint but reads each `SKILL.md` from disk when the model opens it); Ollama with qwen: S1; SSSP checksums: goldilocks-core's per-file manifest, verified in M5; ToolNode threads: made irrelevant by the owner thread; CP2K/CASTEP builders: S9, none in either (`spikes/S6a-S9-desk-checks.md`) | no |
| `start_run`'s argument | a plan ID; code loads the approved document and checks its hash ("never retold as text") | no |
| Network in the sandbox | allowed by default | decided (owner's decision 6) |
| UI languages | all five kept in `i18n/`, the one exception to English only | decided (owner's decision 8) |
| DFT GUI | settings forms from capabilities; structure, magnetic-orderings and bundle cards ported from goldilocks-core | decided (owner's decision 9) |
| Chat history at the switch | no migration; the old database stays until its retention lapses | yes (category 5) |
| Scheduler options (hook 5) | goldilocks-dft estimates resources; the computer template holds site options and limits; the Workbench clamps; caps count requested resources | no |
| Official skills in builds | a pinned snapshot is bundled into the app and container | yes, in D40's record |
| Release channel | our wheels to PyPI; the app follows the release lock | yes (names) |
| Default MACE checkpoint | recorded with its model card | yes |
| aiida-hyperqueue (T08-04) | S9's written evaluation (`spikes/S6a-S9-desk-checks.md`): 0.4.0, early by its own README, Slurm only, a HyperQueue server on a login node; T08-04 stays out of the first version | no |
| Developer skill | `docs/developer/adding-a-tool.md` and the skill `docs/developer/skills/goldilocks-module/`, pointed to from `AGENTS.md`'s rule 3; the scaffold `tools/new_module.py` writes a module from the template, adds it to its package's list and runs its examples offline (hook 14) | no |
| D27 catalogue (M1) | one line per recipe, then one per tool, `name: summary` as S1b measured; a tool named as the model calls it (`source_name`), a recipe `recipe_...`; unavailable tools left out at run time; every form's full catalogue held to 1,200 tokens and 40 a line, and every tool's step-two interface (name, ID, summary, input and return schemas) to step two's budget, by the tokenizer check | no |
| Per-form offering and limits (D6, D10; ada D6) | declared on the module, so that adding a module changes no form: the forms that offer it, fewer for a tool that names its own; limits per form as JSON values, handed to each call in `ToolContext.limits`; a module in a package chat or Ada imports (goldilocks-workbench, goldilocks-ada) holds no sandbox or local-MLIP tool, whichever forms it names, since they import every module of it. A form's profile is generated from these; chat's and Ada's profile files (M18, A2) add the prompt and the model. chat's profile in the ada plan is that generated profile | yes |
| D10 offline examples gate (M1) | every example through the dispatch path in a tool node, sync and async, each run in a scratch folder of its own (working directory, `HOME`, temporary and cache locations) with its module's stand-ins set up there; the network, loopback included, and starting programs blocked, except programs the stand-ins name (`StandIns`); a change to the repository's files fails it, on a tree already changed too (the content of every path `git status` lists); it ends in a result or in the error kind it names, never the dispatch path's own failures, its pauses answered from the example, and every tool has an example that ends in a result; a module with a tool that submits, deletes, runs a script or has no declared class must bring stand-ins (`tools/checks/examples_offline.py`) | no |
| "A tool importing the model layer fails" (M1) | `tools/checks/registry_sync.py` reads every file of the tool's module folder and of every first-party module its code touches or imports, to the end, with the `__init__.py` of every package above each, without running them, for litellm, LangChain chat models and agent builders, Deep Agents, provider clients and `goldilocks_workbench.models` (D11) | no |
| Model layer (M2; D11) | one ChatLiteLLM per role (driver, router, planner), each qwen3.8 27B on the user's Ollama by default, with `num_ctx` 32,768 and the reply reserve 4,096 from `budgets.toml`; thinking off (`reasoning_effort: "none"` on Ollama; for qwen3.8 on a vLLM server, `chat_template_kwargs` with `enable_thinking: false`, where the predecessor relied on its server's flag) and qwen's non-thinking sampling, with `top_p` also in `model_kwargs` (S1a); the driver streams its replies, the router and the planner do not; nothing written onto the litellm module (ChatLiteLLM's `_client_params` set its address and keys before every request, and litellm prefers that address for Ollama, so one role's request could reach another role's server); a request with tools and a response format refused (S1a, answer 4); every attempt counted by role, retries and replays included, streamed replies asking for their usage, with a 0600 JSON Lines event log of counts only, which the server kit opens in the form's data folder (`model-calls.jsonl`) unless the form gives one (`packages/workbench/src/goldilocks_workbench/models/`) | no |
| Parallel tool-call split in the model layer (M2) | M2 lists the split among "the carried fixes as middleware"; it runs in the role's chat model instead (`models/split.py`), since LangChain joins a streamed reply's pieces inside the chat model, before any middleware sees the message. langchain-core 1.8.5 keeps pieces with different ids apart, but joins a piece without an id to the first call at its index, not the latest, so the fix is still needed: its new test case fails without it. The other two carried fixes are middleware (`middleware/carried.py`), as planned. D3's Revisit-if ("a behaviour the chat needs cannot be expressed in middleware without working around `create_agent`"): read literally, its first half is met, since the split cannot be middleware; Claude's reading is that the clause is not met, since the split lives in the chat model that `create_agent` is given and nothing works around `create_agent`. The owner decides | decided (owner, 2026-11-30; decision 30: in the model layer; D3's Revisit-if not met) |
| Model outage (D33.4; M2) | an outage is a server that cannot be reached, does not answer within the role's timeout (600 s by default), or answers with a server error (500, 502, 503, 504), read from the `httpx` error in litellm's exception chain, since litellm's `ollama_chat` raises one error type for every HTTP failure, 404 included; a refused key is fetched again once; any other error is raised at once, an address whose scheme is not `http` or `https` included, which the settings already refuse. An outage is tried three times, waiting 1 s and 4 s, then the model is marked down and the turn ends with the outage card; every 5 s the server probes, at once, the roles its waiting threads need (Ollama: `/api/version`, not a model call; any other model: a one-token call, one attempt with a 5 s timeout, counted) and resumes each waiting run from its checkpoint when its own role's model answers, its frames going to the owner's events; a thread that starts waiting for another role while the probes run is probed at the next round. The probe marks no model up, nor down, and keeps no recording; the resumed run's model call marks it up if it succeeds. If it fails again, as when Ollama answers but cannot load the model, nothing is announced again and that run's next resume waits twice as long, up to 300 s. Which threads wait is kept in memory: after a restart, the start-up catch-up of turns cut off part-way finds them (D33.1, M8). The waits, the interval and the 300 s are Claude's choice, not measured on a real outage | no |
| Recorded replies (hook 13; M2) | `record` mode keeps each reply (text, tool calls, usage) under the digest of every request field but where and how it is sent; `replay` mode answers from the recordings, reaching no model, and fails on a request with none; a reply is given whole or streamed as asked; a recording holds its request, and recordings are made on public cases only | no |
| Self-refreshing credentials (hook 13; M2) | a role's key may be a `RefreshingCredential`: a fetch function the form's configuration gives, called again shortly before the key expires and once when the provider refuses it; the model layer starts no program for it, and no key reaches a `repr`, a log or the event log | no |
| Pause and card protocol (D3, D31; M2) | a pause is `interrupt()` with a typed value, `{"kind", "payload"}`, and the answer's JSON Schema, and `pause()` returns the answer as the kind's model, checked strictly again on its JSON (LangGraph would check a model `response_schema` in Python mode, where a JSON array does not fit a tuple); a pause another library makes, such as LangChain's human-in-the-loop, is shown by a kind that recognises its value and turns the checked answer into what that library expects (`PauseKind.recognise`, `PauseKind.resume`; A1 adds the kind for human-in-the-loop); a card holds every pending pause of a thread with its ID (LangGraph's interrupt ID), kind, payload and answer schema; a pause no kind knows is refused, never shown, and a thread stuck on one can only be deleted; an answer is checked strictly on its JSON, every problem at once (feedback up to 32,000 characters, as much as a turn's text, never cut), then against its payload by its kind (a choice among the options offered, an edit only of an editable step), before anything resumes; a pause ID that is not pending is refused under the thread's lock; text typed at a pending card answers every pending pause with its kind's rejection carrying the text, and becomes no message, and is refused if a pending pause cannot be rejected; two kinds come with the kit, `confirm` (approve, edit, reject) and `choose` (`pauses/protocol.py`, `server/conversations.py`) | no |
| Local server security (D21.6; M2) | loopback addresses only; a token per launch, sent as `Authorization: Bearer`, given to the page in the launch URL's fragment and to the shell in a 0600 launch file, never in a cookie; every request's `Host` must name this server by a loopback name and its port, a request with an `Origin` must come from it, and a cross-site one is refused; a content security policy of this server's own assets only, with no inline scripts, frames or plugins, on every response, a 500 included; the server sends model output as text inside JSON frames, never as HTML, and the Markdown renderer that sanitises it is M4's, in `frontend/packages/ui` as the layout has it; the launch file is written once the data folder's server lock is held and the port is bound, so that a second server refused on the same folder neither overwrites nor removes it, and removed when the server stops; one server per data folder (a lock file), since the thread locks are per process; a fixed port, 0 refused, since the Host check and the launch file need it before the socket is bound; the launch URL names the loopback address the server listens on; the container's binding is M10's (`server/security.py`, `server/app.py`) | decided (owner, 2026-11-30; decision 30) |
| Store (M2; hook 17) | one SQLite file for the index and the checkpoints, as in the predecessor, each through its own connection; folder 0700, files 0600, an existing folder, file or SQLite side file narrowed if wider; the index's writes one explicit transaction each, taking turns, rolled back on failure or cancellation; foreign keys that restrict deletes, so no conversation goes with its project; the schema version in the store's own table, each migration once in one transaction, with foreign keys off and checked before it commits, and the version read again inside it; a file from newer code refused; every project and conversation keyed by owner, one default owner (`local`, a local form's user) and one default project per owner; thread IDs made by the store; a deleted project's conversations move to the default project, which cannot be deleted; the owner of every request from the session, never from the request; the checkpoints' serializer strict, never pickle and no module's function named by a checkpoint, only LangGraph's safe types and those a graph's state declares (`store/`, `server/app.py`). Premise: D24's "Rolling back" (Claude's proposal; owner: "no objection") keeps the previous lock so that an update rolls back in one step, but a previous backend refuses a store migrated by a newer one; so a copy of the file is kept before each migration of an existing store (`<file>.before-v<version>`, 0600), for the rollback (M17) to put back, losing what changed after it. D24's rollback part still holds, on Claude's proposal, to which the owner did not object (its stated purpose, that an update can be rolled back in one step; no further reason recorded), with this copy. D24's container part ("they can go back to the previous image") rests on the same premise, and still holds on Claude's reason, chosen by the owner (it is the decision's "tell the user, who may update anyway" in the form a container allows), if the copy is put back with the previous image; M10's notes for the operator must say so (Claude's reading). The copy is taken when the store's own schema migrates; a langgraph-checkpoint update that changes the checkpoint tables is outside it, and the PR that moves that pin checks it (risk 5) | no |
| Notifier and status (hooks 5, 18; M2) | one notifier of typed events (a model's health, a run's state, a run's frames outside a request), by owner; the model's health and a run's state carry no task or material names, and notifications (owner's decision 10) are built from them alone, while a run's frames, which hold the model's text and cards, are for the page only; one status (each role's model, whether it answers, its counters, the store's schema version, the threads waiting for a model) at `GET /api/status`, with a text form for each form's `status` command, which comes with its `serve` command | no |
| The shared package's new dependencies (M2) | langchain 1.5.2, langgraph-checkpoint-sqlite 3.1.3, aiosqlite 0.22.1, uvicorn 0.54.0, httpx 0.27.2 and litellm 1.83.0 declared; all were in the lock already. Chat's and Ada's environments gain five packages, langchain, langgraph-checkpoint-sqlite, aiosqlite, uvicorn and sqlite-vec (about 2.5 MB installed; httpx and litellm were there already); the agent's gains the four other than langchain, which deepagents brought (about 1.1 MB). Premises: D20 still holds, on the owner's call ("a container as well, and an app as well"; no further reason recorded): the image and the app install the locked environment as before. D21 still holds, on Claude's reasons, chosen by the owner (the app stays small; the backend updates without a new app download): the additions are small, and nothing is installed or shipped differently. `light_env.py` still passes for chat and Ada | no |
| Retry list (code-review decisions-log row 81) | SCF: handler, then mixing, steps or diagonalisation; ionic step limit: more steps; wall time and memory: more resources within caps; imaginary modes and orderings not kept: always the user; MLIP: more steps within range, else the step fails; at most two options per step, as LLM values (dependency 8) | no |
| Monitoring available (code-review decisions-log row 90) | S2 and S9 list it. S9: every monitor AiiDA and the plugins provide stops the job (`spikes/S6a-S9-desk-checks.md`). The plugins' own are used and may stop jobs (owner's decision 13, overturning part of D17.6): `quantumespresso.accuracy_stuck` on pw.x jobs (M9) and `VaspWorkChain`'s two defaults (M21); none of our own | decided (owner, 2026-11-29) |
| If 27B falls short | not decided; the owner decides after E2 | yes |
