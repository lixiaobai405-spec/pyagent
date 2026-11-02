# Adapted from s16_workflow_runtime/code.py; MIT, shareAI Lab.
from copy import deepcopy
from .models import WorkflowInputError, WORKFLOW_NAME_RE

def validate_meta(meta):
    """Validate name, description, and optional phases before launch."""
    if not isinstance(meta, dict):
        raise WorkflowInputError("meta must be an object literal")
    if not meta.get("name") or not meta.get("description"):
        raise WorkflowInputError("meta requires `name` and `description`")
    if not isinstance(meta["name"], str) or not WORKFLOW_NAME_RE.fullmatch(meta["name"]):
        raise WorkflowInputError(
            "meta.name must be a 1-64 character slug using letters, numbers, '.', '_', or '-'"
        )
    if not isinstance(meta["description"], str):
        raise WorkflowInputError("meta.description must be a string")
    if "phases" in meta:
        if not isinstance(meta["phases"], list) or not all(
            isinstance(phase, str) and phase for phase in meta["phases"]
        ):
            raise WorkflowInputError("meta.phases must be a list of non-empty strings")
    return meta

def check_permission(meta, settings=None):
    """Apply the s03 allow/deny gate before launching a workflow."""
    settings = settings or {}
    if meta["name"] in settings.get("deny", []):
        raise WorkflowInputError(f"workflow '{meta['name']}' denied by settings")
    return "allow"

class WorkflowRegistry:
    """Trusted Python callables only; never imports model-supplied code."""

    def __init__(self):
        self._workflows = {}

    def register(self, meta, script_fn):
        validate_meta(meta)
        if not callable(script_fn):
            raise WorkflowInputError("workflow script must be callable")
        self._workflows[meta["name"]] = (deepcopy(meta), script_fn)

    def resolve(self, name):
        if not isinstance(name, str) or name not in self._workflows:
            raise WorkflowInputError(f"unknown workflow '{name}'")
        meta, script_fn = self._workflows[name]
        return deepcopy(meta), script_fn
