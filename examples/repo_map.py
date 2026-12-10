"""Use the real repo_map tool without a model or credentials."""

from pathlib import Path
from tempfile import TemporaryDirectory

from python_agent.core.models import ToolCall
from python_agent.infrastructure.workspace import Workspace
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.tools.executor import ToolExecutor
from python_agent.tools.registry import ToolRegistry
from python_agent.tools.repo_map import RepoMap


def main():
    with TemporaryDirectory(prefix="python-agent-map-") as directory:
        workspace = Workspace(Path(directory))
        source = workspace.root / "src"
        source.mkdir()
        (source / "config.py").write_text(
            '"""Project configuration."""\n\nclass Settings:\n'
            '    def load(self):\n        """Load application settings."""\n        return {}\n',
            encoding="utf-8",
        )
        registry = ToolRegistry([RepoMap(workspace).tool()])
        result = ToolExecutor(registry, HookRegistry()).execute(
            ToolCall("map-1", "repo_map", {"path": "src", "max_chars": 500})
        )
        assert "src/config.py" in result and "L4 def Settings.load" in result
        print(result)


if __name__ == "__main__":
    main()
