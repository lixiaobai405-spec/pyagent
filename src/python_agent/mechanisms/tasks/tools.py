"""任务工具描述和状态机的适配层。"""
import json
from dataclasses import asdict
from ...tools.base import Tool, object_schema


def build_tools(service, owner="agent", lead=True):
    string = {"type": "string"}
    def tool(name, properties, required, handler):
        return Tool(name, name.replace("_", " "), object_schema(properties, required), handler)
    tools = [
        tool("list_tasks", {}, [], lambda: json.dumps([asdict(t) for t in service.list_tasks()])),
        tool("get_task", {"task_id": string}, ["task_id"], lambda task_id: json.dumps(asdict(service.load_task(task_id)))),
        tool("claim_task", {"task_id": string}, ["task_id"], lambda task_id: service.claim_task(task_id, owner)),
        tool("complete_task", {"task_id": string}, ["task_id"], lambda task_id: service.complete_task(task_id, owner)),
    ]
    if lead:
        tools.extend([
            tool("create_task", {"subject": string, "description": string}, ["subject"], lambda subject, description="": json.dumps(asdict(service.create_task(subject, description)))),
            tool("update_task", {"task_id": string, "addBlockedBy": {"type": "array", "items": string}}, ["task_id", "addBlockedBy"], lambda task_id, addBlockedBy: json.dumps(asdict(service.update_task(task_id, addBlockedBy)))),
        ])
    return tools
