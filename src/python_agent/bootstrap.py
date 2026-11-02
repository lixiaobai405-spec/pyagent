"""组装入口：明确创建对象和传入依赖，不修改模块全局变量。"""

from dataclasses import dataclass
from pathlib import Path
import threading

from .commands import CommandRouter
from .config import Settings
from .core.events import RuntimeEvents
from .core.loop import AgentLoop
from .core.prompts import PromptBuilder
from .infrastructure.console import ConsoleBroker
from .infrastructure.workspace import Workspace
from .llm.providers import provider_for
from .llm.client import ModelClient
from .llm.recovery import RecoveryPolicy
from .mechanisms.background import BackgroundManager
from .mechanisms.context import ContextManager
from .mechanisms.goals import GoalController, PromptGoalEvaluator
from .mechanisms.hooks import HookRegistry
from .mechanisms.mcp import MCPManager
from .mechanisms.memory import MemoryStore, MemoryRetriever, MemoryConsolidator
from .mechanisms.permissions import PermissionPolicy
from .mechanisms.scheduler import Scheduler
from .mechanisms.skills import SkillCatalog
from .mechanisms.subagents import SubagentRunner
from .mechanisms.tasks import TaskStore, TaskService, build_tools as task_tools
from .mechanisms.teams import TeamService
from .mechanisms.todos import TodoList
from .mechanisms.workflow import WorkflowRuntime, ModelAgentRunner
from .mechanisms.worktrees import WorktreeService
from .tools.executor import ToolExecutor
from .tools.files import FileTools
from .tools.registry import ToolRegistry
from .tools.shell import ShellRunner


@dataclass
class AgentComponents:
    """依赖图的可读清单；各服务自己拥有状态，这里只保存引用。"""
    settings: Settings
    workspace: Workspace
    client: object
    model: ModelClient
    console: ConsoleBroker
    hooks: HookRegistry
    permissions: PermissionPolicy
    registry: ToolRegistry
    executor: ToolExecutor
    context: ContextManager
    shell: ShellRunner
    todos: TodoList
    skills: SkillCatalog
    memory_store: MemoryStore
    memory_retriever: MemoryRetriever
    memory_consolidator: MemoryConsolidator
    tasks: TaskService
    worktrees: WorktreeService
    background: BackgroundManager
    scheduler: Scheduler
    teams: TeamService
    mcp: MCPManager
    workflow: WorkflowRuntime
    goal: GoalController
    events: RuntimeEvents
    commands: CommandRouter
    loop: AgentLoop
    stop_event: threading.Event
    owns_client: bool


def create_components(settings, *, client=None, model=None, evaluator=None):
    settings.validate(require_credentials=client is None and model is None)
    owns_client = client is None and model is None
    if model is None:
        provider = provider_for(settings)
        if client is None:
            client = provider.create_client(settings)
        model = provider.create_model(client, settings)
    root = settings.workspace.resolve()
    workspace = Workspace(root)
    stop_event = threading.Event()
    console, hooks = ConsoleBroker(), HookRegistry()
    permissions = PermissionPolicy(workspace, console)
    hooks.register("PreToolUse", permissions.check)
    hooks.register("PreToolUse", lambda call: console.print(f"> {call.name}"))
    registry = ToolRegistry()
    shell = ShellRunner(root)
    tasks = TaskService(TaskStore(root))
    worktrees = WorktreeService(root, tasks)
    def base_tools_factory(cwd):
        return FileTools(workspace, cwd).tools() + [shell.tool(cwd)]
    def executor_factory(tools):
        return ToolExecutor(ToolRegistry(tools), hooks, stop_event=stop_event)
    background = BackgroundManager(shell, hooks, lambda: worktrees.cwd_for_owner("agent"))
    worktrees.background_busy = background.is_busy
    executor = ToolExecutor(registry, hooks, background, stop_event)
    scheduler = Scheduler(root)
    teams = TeamService(root, tasks, worktrees, model, base_tools_factory, executor_factory, stop_event, settings.max_turns)
    context = ContextManager(root, model)
    todos = TodoList()
    skills = SkillCatalog([Path(__file__).parent / "builtin_skills", root / "skills"])
    memory_store = MemoryStore(root / ".memory")
    memory_retriever = MemoryRetriever(memory_store, model)
    memory_consolidator = MemoryConsolidator(memory_store, model)
    workflow = WorkflowRuntime(root / ".runtime", runner_factory=lambda: ModelAgentRunner(model))
    goal = GoalController(evaluator if evaluator is not None else PromptGoalEvaluator(model, settings.evaluator_model or settings.model), block_cap=settings.goal_block_cap)
    mcp = MCPManager(registry, permissions)
    sub_registry = ToolRegistry(base_tools_factory(lambda: root))
    subagent = SubagentRunner(model, sub_registry, ToolExecutor(sub_registry, hooks, stop_event=stop_event), workspace, settings.max_turns, stop_event)
    for tools in (base_tools_factory(lambda: worktrees.cwd_for_owner("agent")), todos.tools(), skills.tools(),
                  context.tools(), task_tools(tasks), worktrees.tools(), scheduler.tools(), teams.tools(),
                  subagent.tools(), mcp.tools(), workflow.tools()):
        registry.register_many(tools)
    events = RuntimeEvents(background, scheduler, teams)
    prompts = PromptBuilder(workspace, registry, skills, memory_store, memory_retriever, goal, mcp, settings.enable_memory)
    def remember(messages):
        if settings.enable_memory and not stop_event.is_set() and memory_consolidator.extract(messages) and not stop_event.is_set():
            memory_consolidator.consolidate()
    loop = AgentLoop(model=model, model_name=settings.model, registry=registry, executor=executor,
                     prompts=prompts, context=context, hooks=hooks, goal=goal, events=events,
                     after_turn=remember, release_assignment=lambda: tasks.release_completed_assignment("agent"),
                     recovery=RecoveryPolicy(settings.fallback_model), stop_event=stop_event, max_turns=settings.max_turns)
    commands = CommandRouter(goal, tasks, teams, context)
    return AgentComponents(
        settings=settings, workspace=workspace, client=client, model=model, console=console, hooks=hooks,
        permissions=permissions, registry=registry, executor=executor, context=context, shell=shell,
        todos=todos, skills=skills, memory_store=memory_store, memory_retriever=memory_retriever,
        memory_consolidator=memory_consolidator, tasks=tasks, worktrees=worktrees, background=background,
        scheduler=scheduler, teams=teams, mcp=mcp, workflow=workflow, goal=goal, events=events,
        commands=commands, loop=loop, stop_event=stop_event, owns_client=owns_client,
    )
