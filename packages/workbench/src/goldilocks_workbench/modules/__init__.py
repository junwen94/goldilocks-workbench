"""The shared package's tool modules (D6, D10): Find in Databases, DFT and Structure Builder from M3, Literature and
Post Analysis as their milestones add them (plan, "Files that change").

Every form can import them. Adding a module means adding its folder and its entry here: no dispatcher or form
changes (plan, M1; ``tools/checks/registry_sync.py`` checks the lists).
"""

from goldilocks_workbench.registry import ToolModule

MODULES: tuple[ToolModule, ...] = ()

__all__ = ["MODULES"]
