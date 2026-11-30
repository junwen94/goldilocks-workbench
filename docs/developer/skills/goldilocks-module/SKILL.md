---
name: goldilocks-module
description: Add a tool or a tool module to goldilocks-workbench from the template, then make it pass the registry, the offline examples gate and the check.
---

# Adding a Goldilocks tool module

Use this skill when asked to add a tool, or a group of tools, to goldilocks-workbench. The full rules are in
`docs/developer/adding-a-tool.md`; read it first.

1. Pick the package: `workbench` if chat or Ada may offer the tool, `agent` if it needs AiiDA, an MLIP or a sandbox,
   `ada` for Ada's own tools. A sandbox or local-MLIP tool goes only in `agent`: chat and Ada import every module of
   their packages, whichever forms it names.
2. Write the module from the template, which also adds it to the package's list and runs its examples:
   `uv run python tools/new_module.py PACKAGE NAME "Title" [--forms ...]`.
3. Replace the template tool in `tools.py`:
   - an input model with `extra="forbid"`, every field typed and described, a unit on every number;
   - a return model that is a JSON object; every physical number a `Value` with its unit and evidence kind;
   - the side-effect class that matches what the tool does;
   - examples that show what the tool handles, including the refusals it must give (`error=`), its pauses
     (`answers=`) and its form's limits (`form=`).
4. Give the module stand-ins (`offline=`) for anything the tool reaches: a service, AiiDA, an MLIP, a scheduler. They
   work in process; programs they provide are named with `StandIns(programs=...)`. Never let an example reach the
   network or perform an effect.
5. Never call an LLM from a tool, and never import the model layer.
6. Run `uv run python tools/checks/examples_offline.py --module NAME`, then `bash tools/check.sh`, and fix the cause of
   any failure, never the check.
