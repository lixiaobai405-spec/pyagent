"""工作区边界集中在此处；路径校验不代表操作系统沙箱。"""

from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class Workspace:
    root: Path
    excluded_root: Path | None = None

    def __post_init__(self):
        object.__setattr__(self, "root", self.root.resolve())
        if self.excluded_root is not None:
            object.__setattr__(self, "excluded_root", self.excluded_root.resolve())

    def is_excluded(self, path: Path) -> bool:
        """Check a resolved path against the central data directory."""
        return self.excluded_root is not None and path.is_relative_to(self.excluded_root)

    def resolve(self, path: str, cwd: Path | None = None, *, allow_outside=False, include_agent_home=False) -> Path:
        base = (cwd or self.root).resolve()
        if not base.is_relative_to(self.root):
            raise ValueError("Working directory escapes workspace")
        target = base / path
        result = target.resolve()
        if not allow_outside and not result.is_relative_to(base):
            raise ValueError(f"Path escapes workspace: {path}")
        if not include_agent_home and (self.is_excluded(Path(os.path.abspath(target))) or self.is_excluded(result)):
            raise ValueError("项目文件工具不能访问用户数据目录。")
        return result
