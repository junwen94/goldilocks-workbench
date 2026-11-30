"""goldilocks-agent's own tool modules, AiiDA and MLIP as their milestones add them (plan, M5, M11), and the agent's
registry and profile (D6, D10).

Adding a module means adding its folder and its entry here: no dispatcher or form changes (plan, M1).
"""

from goldilocks_workbench.modules import MODULES as SHARED
from goldilocks_workbench.registry import Form, Registry, ToolModule
from goldilocks_workbench.registry.profile import Profile

MODULES: tuple[ToolModule, ...] = ()


def registry() -> Registry:
    """Every module the agent can import: the shared package's and its own."""
    return Registry([*SHARED, *MODULES])


def profile() -> Profile:
    return Profile(Form.AGENT, registry())
