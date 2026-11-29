"""The shared package's tool modules (D6, D10): Find in Databases, DFT, Structure Builder, Literature and Post
Analysis, as their milestones add them (plan, M3, M11, M13).

Every form can offer them. Adding a module means adding its folder and its entry here: no dispatcher or form changes
(plan, M1; ``tools/checks/registry_sync.py``). ``tools/new_module.py`` writes both.
"""

from goldilocks_workbench.registry import ToolModule

MODULES: tuple[ToolModule, ...] = ()
