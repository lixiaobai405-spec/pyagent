"""任务工具描述和状态机的适配层。"""
import json
from dataclasses import asdict
from ...tools.base import Tool, object_schema


def build_tools(service, owner="agent", lead=True):
    string = {"type": "string"}
    def tool(name, properties, required, handler, description=None):
        return Tool(name, description or name.replace("_", " "), object_schema(properties, required), handler)

    def claim(task_id):
        result = service.claim_task_result(task_id, owner)
        return result.message if result.status == "ok" else json.dumps(asdict(result), ensure_ascii=False)
    tools = [
        tool("list_tasks", {}, [], lambda: json.dumps([asdict(t) for t in service.list_tasks()])),
        tool("get_task", {"task_id": string}, ["task_id"], lambda task_id: json.dumps(asdict(service.load_task(task_id)))),
        tool("claim_task", {"task_id": string}, ["task_id"], claim),
        tool("complete_task", {"task_id": string}, ["task_id"], lambda task_id: service.complete_task(task_id, owner)),
    ]
    if lead:
        tools.extend([
            tool("create_task", {"subject": string, "description": string}, ["subject"], lambda subject, description="": json.dumps(asdict(service.create_task(subject, description)))),
            tool("update_task", {"task_id": string, "addBlockedBy": {"type": "array", "items": string}}, ["task_id", "addBlockedBy"], lambda task_id, addBlockedBy: json.dumps(asdict(service.update_task(task_id, addBlockedBy))),
                 "Lead only: add dependencies to a pending task using IDs returned by create_task."),
        ])
    return tools
