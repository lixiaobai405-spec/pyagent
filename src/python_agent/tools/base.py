"""一个工具将模型可见的 schema 与 Python 执行函数放在一起。"""

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict
    handler: Callable

    def schema(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


def object_schema(properties=None, required=()) -> dict:
    return {"type": "object", "properties": properties or {}, "required": list(required)}
