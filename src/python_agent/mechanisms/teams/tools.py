"""Lead 使用的团队工具定义；执行交给统一 ToolExecutor。"""
from ...tools.base import Tool, object_schema


def build_tools(team):
    string = {"type": "string"}
    def tool(name, props, required, handler):
        return Tool(name, name.replace("_", " "), object_schema(props, required), handler)
    return [
        tool("spawn_teammate", {"name": string, "role": string, "prompt": string, "task_id": string, "require_plan": {"type": "boolean"}}, ["name", "role", "prompt"], team.spawn_teammate),
        tool("list_teammates", {}, [], team.list_teammates),
        tool("send_message", {"to": string, "content": string}, ["to", "content"], team.send_message),
        tool("request_shutdown", {"teammate": string}, ["teammate"], lambda teammate: team.request_shutdown(teammate)),
        tool("request_plan", {"teammate": string, "task": string}, ["teammate", "task"], lambda teammate, task: team.request_plan(teammate, task)),
        tool("review_plan", {"request_id": string, "approve": {"type": "boolean"}, "feedback": string}, ["request_id", "approve"], team.review_plan),
    ]

