"""工作区边界集中在此处；路径校验不代表操作系统沙箱。"""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Workspace:
    root: Path

    def __post_init__(self):
        object.__setattr__(self, "root", self.root.resolve())

    def resolve(self, path: str, cwd: Path | None = None) -> Path:
        base = (cwd or self.root).resolve()
        if not base.is_relative_to(self.root):
            raise ValueError("Working directory escapes workspace")
        result = (base / path).resolve()
        if not result.is_relative_to(base):
            raise ValueError(f"Path escapes workspace: {path}")
        return result
