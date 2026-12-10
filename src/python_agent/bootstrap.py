"""组装入口：明确创建对象和传入依赖，不修改模块全局变量。"""

from dataclasses import dataclass
from functools import partial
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
from .llm.attachment_input import materialize_attachments
from .llm.recovery import RecoveryPolicy
from .mechanisms.background import BackgroundManager
from .mechanisms.repetition import RepeatedTools
from .mechanisms.verification import ProjectVerification
from .mechanisms.context import ContextManager
from .mechanisms.goals import GoalController, PromptGoalEvaluator
from .mechanisms.hooks import HookRegistry
from .mechanisms.mcp import MCPManager
from .mechanisms.mcp.preferences import MCPPreferences
from .mechanisms.memory import MemoryStore, MemoryRetriever, MemoryConsolidator
from .mechanisms.permissions import GlobalFullAccess, PermissionPolicy
from .mechanisms.project_overview import ProjectOverviewReader
from .mechanisms.scheduler import Scheduler
from .mechanisms.skills import SkillCatalog
from .mechanisms.subagents import SubagentRunner
from .mechanisms.tasks import TaskStore, TaskService, build_tools as task_tools
from .mechanisms.teams import TeamService
from .mechanisms.todos import TodoList
from .mechanisms.trace.history import TraceHistory
from .mechanisms.trace.runtime import TraceRecorder
from .mechanisms.trace.store import TraceStore
from .mechanisms.workflow import WorkflowRuntime, ModelAgentRunner
from .mechanisms.worktrees import WorktreeService
from .mechanisms.usage import UsageRecorder, UsageService, UsageStore, ScopedModel
from .mechanisms.web import WebService, build_tools as web_tools
from .tools.executor import ToolExecutor
from .tools.files import FileTools
from .tools.registry import ToolRegistry
from .tools.repo_map import RepoMap
from .tools.search import TextSearch
from .tools.shell import ShellRunner


@dataclass
class AgentComponents:
    """依赖图的可读清单；各服务自己拥有状态，这里只保存引用。"""
    settings: Settings
    workspace: Workspace
    client: object
    model: ModelClient
    usage: UsageService
    web: WebService | None
    console: ConsoleBroker
    trace: TraceRecorder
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
    mcp_preferences: MCPPreferences | None
    workflow: WorkflowRuntime
    goal: GoalController
    events: RuntimeEvents
    commands: CommandRouter
    loop: AgentLoop
    stop_event: threading.Event
    owns_client: bool


def create_components(settings, *, client=None, model=None, evaluator=None,
                      trace_enabled=False, trace_display=False, trace_actions=False, storage=None, session_trace=None,
                      console=None, attachment_store=None):
    settings.validate(require_credentials=client is None and model is None)
    owns_client = client is None and model is None
    root = settings.workspace.resolve()
    if storage is not None and storage.workspace != root:
        raise ValueError("Workspace storage must belong to the configured working directory")
    usage_store = UsageStore(root, storage=storage)
    recorder = UsageRecorder(usage_store, settings.base_url)
    usage = UsageService(usage_store, recorder)
    web = WebService.from_settings(settings, recorder) if settings.enable_web else None
    if model is None:
        provider = provider_for(settings)
        if client is None:
            client = provider.create_client(settings)
        model = provider.create_model(client, settings)
        model.recorder = recorder
    def for_purpose(name):
        prepare = None if attachment_store is None else partial(
            materialize_attachments, store=attachment_store, purpose=name,
            protocol=settings.protocol, base_url=settings.base_url)
        return ScopedModel(model, recorder, name, prepare=prepare, default_model=settings.model)
    workspace = Workspace(root, excluded_root=storage.home.root if storage else None)
    verification = ProjectVerification.load(workspace)
    skills = SkillCatalog.for_workspace(root, Path(__file__).parent / "builtin_skills", storage)
    stop_event = threading.Event()
    console, hooks = (ConsoleBroker() if console is None else console), HookRegistry()
    trace_store = TraceStore(root, storage=storage)
    trace = TraceRecorder(trace_store, enabled=trace_enabled,
                          payloads=settings.trace_payloads,
                          display=console.print_trace if trace_display else None, show_actions=trace_actions,
                          event_sink=getattr(console, "trace_event", None),
                          conversation_id=session_trace.conversation_id if session_trace is not None else None,
                          secrets=(settings.api_key, settings.auth_token, settings.mimo_search_api_key,
                                   settings.tavily_api_key, settings.amap_maps_api_key, settings.context7_api_key))
    recorder.trace = trace
    full_access = GlobalFullAccess(storage.home) if storage is not None else None
    permissions = PermissionPolicy(workspace, console, trace, full_access=full_access)
    if not trace_display:
        hooks.register("PreToolUse", lambda call: console.print(f"> {call.name}"))
    registry = ToolRegistry()
    shell = ShellRunner(root, trace=trace)
    tasks = TaskService(TaskStore(root, storage=storage))
    worktrees = WorktreeService(root, tasks)
    def agent_cwd():
        return worktrees.cwd_for_owner("agent")
    def base_tools_factory(cwd):
        return (FileTools(workspace, cwd, full_access=permissions.allows_full_access).tools()
                + [RepoMap(workspace, cwd).tool(),
                   TextSearch(workspace, cwd, full_access=permissions.allows_full_access).tool(),
                   shell.tool(cwd)]
                + (web_tools(web) if web else []))
    def executor_factory(tools):
        return ToolExecutor(ToolRegistry(tools), hooks, stop_event=stop_event, trace=trace,
                            permissions=permissions)
    def bind_shell():
        cwd = agent_cwd()
        return cwd, shell.tool(lambda: cwd).handler
    repetition = RepeatedTools()
    background = BackgroundManager(shell, hooks, agent_cwd, repetition=repetition)
    worktrees.background_busy = background.is_busy
    executor = ToolExecutor(registry, hooks, background, stop_event, trace,
                            permissions=permissions, bind_shell=bind_shell, verification=verification,
                            repetition=repetition)
    scheduler = Scheduler(root)
    teams = TeamService(root, tasks, worktrees, for_purpose("team"), base_tools_factory, executor_factory,
                        stop_event, settings.max_turns, skills=skills)
    context = ContextManager(root, for_purpose("context_summary"), storage=storage)
    if context.artifacts is not None:
        shell.archive_output = context.outputs.save
    todos = TodoList()
    memory_store = MemoryStore(root / ".memory", storage=storage)
    memory_retriever = MemoryRetriever(memory_store, for_purpose("memory_retrieval"))
    memory_consolidator = MemoryConsolidator(
        memory_store, for_purpose("memory_consolidation"),
        notify=console.print, privacy=trace.privacy, should_stop=stop_event.is_set,
    )
    workflow = WorkflowRuntime(root / ".runtime", runner_factory=lambda: ModelAgentRunner(for_purpose("workflow")))
    goal = GoalController(evaluator if evaluator is not None else PromptGoalEvaluator(for_purpose("goal_evaluation"), settings.evaluator_model or settings.model), block_cap=settings.goal_block_cap)
    mcp = MCPManager(registry, permissions, workspace=workspace,
                     amap_key=settings.amap_maps_api_key, context7_key=settings.context7_api_key)
    mcp_preferences = MCPPreferences(storage) if storage is not None else None
    def subagent_skill_context():
        view = skills.view()
        return executor_factory(base_tools_factory(lambda: root) + view.tools()), view
    subagent = SubagentRunner(for_purpose("subagent"), workspace=workspace, max_turns=settings.max_turns,
                             stop_event=stop_event, skill_context=subagent_skill_context)
    for tools in (base_tools_factory(agent_cwd), todos.tools(), skills.tools(),
                  context.tools(), background.tools(stop_event), task_tools(tasks), worktrees.tools(),
                  scheduler.tools(), teams.tools(),
                  subagent.tools(), mcp.tools(), workflow.tools()):
        registry.register_many(tools)
    if verification is not None:
        registry.register_many(verification.tools(archive_available=shell.archive_output is not None))
    events = RuntimeEvents(background, scheduler, teams, trace)
    prompts = PromptBuilder(workspace, registry, skills, memory_store, memory_retriever, goal, mcp,
                            settings.enable_memory, agent_cwd=agent_cwd)
    def remember(messages, *, user_request):
        if (settings.enable_memory and not stop_event.is_set()
                and memory_consolidator.extract(messages, user_request=user_request) and not stop_event.is_set()):
            memory_consolidator.consolidate()
    loop = AgentLoop(model=for_purpose("main"), model_name=settings.model, registry=registry, executor=executor,
                     prompts=prompts, context=context, hooks=hooks, goal=goal, events=events,
                     after_turn=remember, release_assignment=lambda: tasks.release_completed_assignment("agent"),
                     recovery=RecoveryPolicy(settings.fallback_model), stop_event=stop_event,
                     max_turns=settings.max_turns, trace=trace, verification=verification,
                     require_verification=settings.require_verification, repetition=repetition)
    commands = CommandRouter(goal, tasks, teams, context, usage, TraceHistory(trace_store, usage), trace, mcp,
                             mcp_preferences=mcp_preferences, project_reader=ProjectOverviewReader(workspace),
                             agent_cwd=agent_cwd, session_trace=session_trace, skills=skills)
    return AgentComponents(
        settings=settings, workspace=workspace, client=client, model=model, usage=usage, web=web,
        console=console, trace=trace, hooks=hooks,
        permissions=permissions, registry=registry, executor=executor, context=context, shell=shell,
        todos=todos, skills=skills, memory_store=memory_store, memory_retriever=memory_retriever,
        memory_consolidator=memory_consolidator, tasks=tasks, worktrees=worktrees, background=background,
        scheduler=scheduler, teams=teams, mcp=mcp, mcp_preferences=mcp_preferences, workflow=workflow,
        goal=goal, events=events,
        commands=commands, loop=loop, stop_event=stop_event, owns_client=owns_client,
    )
