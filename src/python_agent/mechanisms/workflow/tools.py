# Adapted from s16_workflow_runtime/code.py; MIT, shareAI Lab.
from ...tools.base import Tool


def workflow_tools(runtime):
    return [Tool(
        name="Workflow",
        description="Run a trusted registered workflow by name. Pass input in args.",
        input_schema={
            "type": "object",
            "properties": {"name": {"type": "string"}, "args": {"type": "object"}, "resume_from_run_id": {"type": "string"}},
            "required": ["name"], "additionalProperties": False,
        },
        handler=runtime.run_workflow_sync,
    )]
