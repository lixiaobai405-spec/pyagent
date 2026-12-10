"""一次性子 Agent：独立 messages，只向调用者返回最终摘要。"""

from ..core.prompts import skill_catalog_prompt
from ..tools.base import Tool, object_schema


class SubagentRunner:
    def __init__(self, model, registry=None, executor=None, workspace=None, max_turns=40, stop_event=None,
                 *, skill_context=None):
        self.model = model
        self.registry = registry
        self.executor = executor
        self.workspace = workspace
        self.max_turns = max_turns
        self.stop_event = stop_event
        self.skill_context = skill_context

    def run(self, description):
        registry, executor, skills = self.registry, self.executor, None
        if self.skill_context is not None:
            executor, skills = self.skill_context()
            registry = executor.registry
        messages = [{"role": "user", "content": description}]
        system = (f"You are a coding subagent at {self.workspace.root}. Complete the supplied task "
                  "and return a concise evidence-based summary. Do not spawn agents.")
        for _ in range(self.max_turns):
            if self.stop_event is not None and self.stop_event.is_set():
                return "Subagent stopped by host."
            current_system = system if skills is None else system + "\n\n" + skill_catalog_prompt(skills.catalog())
            response = self.model.complete(messages, system=current_system, tools=registry.schemas())
            messages.append({"role": "assistant", "content": response.content})
            if self.stop_event is not None and self.stop_event.is_set():
                return "Subagent stopped by host."
            if not response.tool_calls:
                return response.text or "Subagent finished without a text summary."
            results = []
            for call in response.tool_calls:
                stopped = self.stop_event is not None and self.stop_event.is_set()
                output = "Error: Tool cancelled because the host stopped before execution." if stopped else executor.execute(call)
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": output})
            messages.append({"role": "user", "content": results})
            if self.stop_event is not None and self.stop_event.is_set():
                return "Subagent stopped by host."
        return "Subagent reached its turn limit without a final summary."

    def tools(self):
        return [Tool("task", "Run a one-off isolated subagent and return its summary.", object_schema({"description": {"type": "string"}}, ["description"]), self.run)]
