"""会话内清单是整体替换，不是持久任务图。"""

from python_agent.core.models import ToolCall
from python_agent.mechanisms.hooks import HookRegistry
from python_agent.mechanisms.todos import TodoList
from python_agent.tools.executor import ToolExecutor
from python_agent.tools.registry import ToolRegistry


def main():
    todos = TodoList()
    assert todos.items == []
    executor = ToolExecutor(ToolRegistry(todos.tools()), HookRegistry())
    items = [{"content": "阅读工具边界", "status": "in_progress"}, {"content": "运行示例", "status": "pending"}]
    print(executor.execute(ToolCall("todo-1", "todo_write", {"todos": items})))
    items[0]["status"] = "completed"
    items[1]["status"] = "completed"
    print(todos.write(items))
    assert all(item["status"] == "completed" for item in todos.items)


if __name__ == "__main__":
    main()
