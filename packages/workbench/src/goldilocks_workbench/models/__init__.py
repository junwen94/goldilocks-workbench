"""The model layer (D11; plan, M2): one chat model per role through ChatLiteLLM, counted, recorded or replayed, with
outages told apart. No registry tool may import it (D11: no tool calls a model; tools/checks/registry_sync.py)."""

from goldilocks_workbench.models.chat import RoleChatModel, ToolsWithFormat
from goldilocks_workbench.models.credentials import Credential, CredentialSource, RefreshingCredential, StaticCredential
from goldilocks_workbench.models.layer import ModelLayer
from goldilocks_workbench.models.outage import (
    HealthChange,
    ModelHealth,
    ModelOutage,
    RetryPolicy,
    is_auth_failure,
    is_outage,
)
from goldilocks_workbench.models.recorded import RecordingMissing, Recordings
from goldilocks_workbench.models.settings import DEFAULT_MODEL, LayerSettings, ModelSettings, Role
from goldilocks_workbench.models.usage import EventLog, RoleUsage, UsageMeter

__all__ = [
    "DEFAULT_MODEL",
    "Credential",
    "CredentialSource",
    "EventLog",
    "HealthChange",
    "LayerSettings",
    "ModelHealth",
    "ModelLayer",
    "ModelOutage",
    "ModelSettings",
    "RecordingMissing",
    "Recordings",
    "RefreshingCredential",
    "RetryPolicy",
    "Role",
    "RoleChatModel",
    "RoleUsage",
    "StaticCredential",
    "ToolsWithFormat",
    "UsageMeter",
    "is_auth_failure",
    "is_outage",
]
