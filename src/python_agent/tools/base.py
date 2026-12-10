"""一个工具将模型可见的 schema 与 Python 执行函数放在一起。"""

from dataclasses import dataclass
import re
from typing import Callable


_FIELD_TYPES = {"string": str, "boolean": bool, "integer": int, "array": list}


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict
    handler: Callable
    strict_input: bool = False

    def schema(self) -> dict:
        schema = self.input_schema | {"additionalProperties": False} if self.strict_input else self.input_schema
        return {"name": self.name, "description": self.description, "input_schema": schema}

    def input_error(self, arguments: dict) -> str | None:
        """Check the flat field declarations of tools that opt in to strict input."""
        if not self.strict_input:
            return None
        fields = self.input_schema["properties"]
        for name in self.input_schema["required"]:
            if name not in arguments:
                return f"missing required field: {name}"
        if arguments.keys() - fields.keys():
            return f"unexpected fields; allowed fields: {', '.join(fields)}"
        for name, value in arguments.items():
            error = _field_error(value, fields[name])
            if error:
                return f"{name}: {error}"
        return None


def _field_error(value, schema: dict) -> str | None:
    kind = schema["type"]
    if type(value) is not _FIELD_TYPES[kind]:
        return f"expected {kind}"
    if "enum" in schema and value not in schema["enum"]:
        return f"expected one of: {', '.join(schema['enum'])}"
    if kind == "array":
        for index, item in enumerate(value):
            if error := _field_error(item, schema["items"]):
                return f"item {index}: {error}"
    if kind == "string":
        minimum = schema.get("minLength", 0)
        if len(value) < minimum:
            return f"expected at least {minimum} character(s)"
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            return f"expected at most {schema['maxLength']} character(s)"
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            return schema.get("description", "expected the declared text format")
    if kind == "integer":
        if "minimum" in schema and value < schema["minimum"]:
            return f"expected a value of at least {schema['minimum']}"
        if "maximum" in schema and value > schema["maximum"]:
            return f"expected a value of at most {schema['maximum']}"
    return None


def object_schema(properties=None, required=()) -> dict:
    return {"type": "object", "properties": properties or {}, "required": list(required)}
