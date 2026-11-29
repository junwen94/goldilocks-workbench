"""goldilocks-chat's registry and profile (D6, D10). Chat has no tool modules of its own: it offers the shared
package's, as their modules allow (``ToolModule.forms``, ``ToolSpec.forms``).
"""

from goldilocks_workbench.modules import MODULES as SHARED
from goldilocks_workbench.registry import Form, Registry
from goldilocks_workbench.registry.profile import Profile


def registry() -> Registry:
    """Every module chat can import: the shared package's."""
    return Registry(SHARED)


def profile() -> Profile:
    return Profile(Form.CHAT, registry())
