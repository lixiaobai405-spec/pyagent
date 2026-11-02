"""会话内 Todo，不与持久任务图混为一谈。"""

import ast
import json
from ..tools.base import Tool, object_schema


class TodoList:
    def __init__(self):
        self.items = []

    def write(self, todos):
        if isinstance(todos, str):
            try:
                todos = json.loads(todos)
            except json.JSONDecodeError:
                try:
                    todos = ast.literal_eval(todos)
                except (ValueError, SyntaxError):
                    return "Error: todos must be a list or JSON array string"
        if not isinstance(todos, list):
            return "Error: todos must be a list"
        for i, item in enumerate(todos):
            if not isinstance(item, dict) or "content" not in item or "status" not in item:
                return f"Error: todos[{i}] missing 'content' or 'status'"
            if item["status"] not in {"pending", "in_progress", "completed"}:
                return f"Error: todos[{i}] has invalid status"
        self.items = [dict(item) for item in todos]
        return json.dumps(self.items, ensure_ascii=False)

    def tools(self):
        item = object_schema({"content": {"type": "string"}, "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]}}, ["content", "status"])
        return [Tool("todo_write", "Replace the current session's todo list.", object_schema({"todos": {"type": "array", "items": item}}, ["todos"]), self.write)]
