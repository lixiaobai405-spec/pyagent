from contextlib import contextmanager
from dataclasses import replace
from io import StringIO
import re
import sys

import pytest
from rich.cells import cell_len
from rich.console import Console

from conftest import FakeClient, response
from python_agent.cli import main, print_result
from python_agent.config import Settings
from python_agent.core.models import TurnResult
from python_agent.infrastructure import console as terminal_console, reply_display
from python_agent.infrastructure.agent_home import AgentHome
from python_agent.llm.providers import PROVIDERS
from python_agent.mechanisms.conversations import ConversationStore
from python_agent.session_cli import model_identity


@pytest.fixture
def cli_session(tmp_path, monkeypatch):
    home = AgentHome(tmp_path / "data")
    dotenv = tmp_path / "launch.env"
    dotenv.write_text("LLM_MODEL=offline-model\nLLM_API_KEY=offline-key\n", encoding="utf-8")
    base = ["--agent-home", str(home.root), "--env-file", str(dotenv), "--no-memory", "--trace", "off"]

    def interact(args, inputs, answers):
        client = FakeClient([response(text) for text in answers])
        client.close = lambda: None
        choices = iter(inputs)
        monkeypatch.setattr("builtins.input", lambda _prompt: next(choices))
        settings_seen = []

        def create(settings):
            settings_seen.append(settings)
            return client

        monkeypatch.setitem(PROVIDERS, "anthropic", replace(PROVIDERS["anthropic"], create_client=create))
        assert main([*base, *args]) == 0
        assert len(settings_seen) == 1
        return client, settings_seen[0]

    return home, dotenv, base, interact


def test_cli_lists_filters_renames_and_offline_history_for_missing_workspace(cli_session, tmp_path, monkeypatch, capsys):
    home, _, base, interact = cli_session
    course, lab, empty = [tmp_path / name for name in ("course", "lab", "empty")]
    for path in (course, lab, empty):
        path.mkdir()
    empty_entry = home.register(empty)
    interact(["--workspace", str(course), "--sessions", "new", "课程"], ["  课程原文  ", "/quit"], ["课程答复"])
    interact(["--sessions", "new", "实验", "--workspace", str(lab)], ["实验原文", "/quit"], ["实验答复"])
    store = ConversationStore(home)
    course_entry, lab_entry = home.lookup(course), home.lookup(lab)
    lab_session = store.latest(lab_entry.id)
    course_session = store.latest(course_entry.id)
    capsys.readouterr()
    lab.rename(tmp_path / "moved-lab")
    monkeypatch.chdir(course)

    def settings_not_needed(*_args):
        pytest.fail("offline sessions command loaded settings")

    monkeypatch.setattr(Settings, "load", settings_not_needed)
    assert main([*base, "--sessions", "list"]) == 0
    listing = capsys.readouterr().out
    assert all(text in listing for text in ("课程", "实验", "0 个会话", "路径不可用", empty_entry.id, lab_session.id))
    assert main([*base, "--sessions", "list", "--workspace", "."]) == 0
    filtered = capsys.readouterr().out
    assert course_session.id in filtered and lab_session.id not in filtered and empty_entry.id not in filtered
    assert main([*base, "--workspace", str(lab), "--sessions", "history", lab_session.id]) == 0
    assert "实验原文\n助手\n实验答复" in capsys.readouterr().out
    assert main([*base, "--sessions", "open", lab_session.id]) == 2
    assert "路径不可用" in capsys.readouterr().err
    assert main([*base, "--sessions", "history", course_session.id]) == 0
    assert "  课程原文  \n助手\n课程答复" in capsys.readouterr().out
    assert main([*base, "--sessions", "rename-session", lab_session.id, "改后的会话"]) == 0
    assert main([*base, "--sessions", "rename-workspace", lab_entry.id, "改后的工作区"]) == 0
    assert store.locate(lab_session.id)[1].name == "改后的会话"
    assert home.by_id(lab_entry.id).name == "改后的工作区"
    assert main([*base, "--workspace", str(course), "--sessions", "rename-session", lab_session.id, "无效"]) == 2
    assert "--workspace" in capsys.readouterr().err
    assert main([*base, "--sessions", "continue", "--workspace", str(empty)]) == 2
    assert "没有完整的已保存轮次" in capsys.readouterr().err
    assert main([*base, "--sessions", "new", "  "]) == 2
    assert "会话名称" in capsys.readouterr().err


def test_cli_opens_owning_workspace_and_continue_uses_last_completed_turn(cli_session, tmp_path, monkeypatch, capsys):
    home, dotenv, base, interact = cli_session
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(tmp_path)
    workspace = ["--workspace", str(project)]
    interact([*workspace, "--sessions", "new", "同名"], ["第一问", "/quit"], ["第一答"])
    entry = home.lookup(project)
    store = ConversationStore(home)
    first = store.latest(entry.id)
    interact([*workspace, "--sessions", "new", "同名"], ["第二问", "/quit"], ["第二答"])
    second = store.latest(entry.id)
    assert second.id != first.id and second.name == first.name
    interact([*workspace, "--sessions", "new"], ["/quit"], [])
    assert len(store.sessions(entry.id)) == 3
    assert store.latest(entry.id) == second

    dotenv.write_text("LLM_MODEL=offline-model\nLLM_API_KEY=rotated-offline-key\n", encoding="utf-8")
    reopened, loaded = interact(["--sessions", "open", first.id], ["跟进第一段", "/quit"], ["有第一段"])
    assert loaded.workspace == project.resolve() and loaded.api_key == "rotated-offline-key"
    assert "第一答" in str(reopened.calls[0]["messages"]) and "第二答" not in str(reopened.calls[0]["messages"])
    continued, _ = interact([*workspace, "--sessions", "continue"], ["再跟进", "/quit"], ["仍是第一段"])
    assert "有第一段" in str(continued.calls[0]["messages"])
    assert [row["answer"] for row in store.history(entry.id, first.id)] == ["第一答", "有第一段", "仍是第一段"]
    assert [row["answer"] for row in store.history(entry.id, second.id)] == ["第二答"]

    with store.writer(entry.id, first.id):
        assert main([*base, "--sessions", "history", first.id]) == 0
        assert main([*base, "--sessions", "open", first.id]) == 2
        assert "另一个终端" in capsys.readouterr().err
    assert main([*base, "--workspace", str(tmp_path), "--sessions", "open", first.id]) == 2
    assert "与会话所属工作区不一致" in capsys.readouterr().err


def test_cli_requires_same_protocol_service_and_model_before_constructing_sdk(cli_session, tmp_path, monkeypatch, capsys):
    home, dotenv, base, interact = cli_session
    query = "route=alpha&query-secret=yes"
    base_url = f"https://url-user:url-password@EXAMPLE.test:443/path-secret?{query}#fragment-secret"
    dotenv.write_text(f"LLM_MODEL=offline-model\nLLM_API_KEY=key-secret\nLLM_BASE_URL={base_url}\n", encoding="utf-8")
    interact(["--workspace", str(tmp_path), "--sessions", "new"], ["问题", "/quit"], ["最终回复"])
    entry = home.lookup(tmp_path)
    store = ConversationStore(home)
    meta = store.latest(entry.id)
    record = (home.directory(entry) / "sessions" / meta.id / "meta.json").read_text(encoding="utf-8")
    assert all(secret not in record for secret in ("-secret", "url-user", "url-password", "EXAMPLE.test", query))

    dotenv.write_text(f"LLM_MODEL=offline-model\nLLM_API_KEY=new-key\nLLM_BASE_URL=https://example.test/path-secret?{query}\n",
                      encoding="utf-8")
    interact(["--sessions", "open", meta.id], ["/quit"], [])

    def sdk_not_needed(*_args):
        pytest.fail("mismatched session constructed the model SDK")

    for protocol, provider in PROVIDERS.items():
        monkeypatch.setitem(PROVIDERS, protocol, replace(provider, create_client=sdk_not_needed))
    for model, url, protocol in (
        ("other-model", base_url, "anthropic"),
        ("offline-model", f"https://another.example.test/path-secret?{query}", "anthropic"),
        ("offline-model", f"https://example.test/other-path?{query}", "anthropic"),
        ("offline-model", f"https://example.test/path-secret/?{query}", "anthropic"),
        ("offline-model", "https://example.test/path-secret?route=beta&query-secret=yes", "anthropic"),
        ("offline-model", "https://example.test/path-secret", "anthropic"),
        ("offline-model", base_url, "openai_responses"),
    ):
        dotenv.write_text(f"LLM_MODEL={model}\nLLM_API_KEY=local-key\nLLM_BASE_URL={url}\nMODEL_PROTOCOL={protocol}\n",
                          encoding="utf-8")
        assert main([*base, "--sessions", "open", meta.id]) == 2
        assert "模型协议、服务或模型与本次配置不一致" in capsys.readouterr().err


def test_default_service_identity_matches_its_explicit_url(tmp_path):
    for protocol, url in (("anthropic", "https://api.anthropic.com/"),
                          ("openai", "https://api.openai.com/v1/"),
                          ("openai_responses", "https://api.openai.com/v1/")):
        settings = Settings(tmp_path, protocol=protocol, model="offline-model")
        assert model_identity(settings) == model_identity(replace(settings, base_url=url))


def test_bare_interactive_and_raw_single_prompt_remain_transient(cli_session, tmp_path, monkeypatch, capsys):
    home, _, base, interact = cli_session
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    interact([], ["临时对话", "/quit"], ["# 临时答复"])
    assert "# 临时答复\n" in capsys.readouterr().out
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    interact(["单次任务"], [], ["# 单次答复"])
    assert "# 单次答复\n" in capsys.readouterr().out
    entry = home.lookup(tmp_path)
    assert entry is not None and ConversationStore(home).sessions(entry.id) == []
    assert not (home.directory(entry) / "sessions").exists()
    assert main([*base, "--demo"]) == 0
    assert main([*base, "--resume"]) == 0
    assert "OFFLINE DEMO" in capsys.readouterr().out


def test_permissions_menu_switches_locally_and_resume_resets(cli_session, tmp_path, capsys):
    _, _, base, interact = cli_session
    workspace = ["--workspace", str(tmp_path)]
    client, _ = interact([*workspace, "--sessions", "new"],
                         ["/permissions", "3", "/permissions", "", "你好", "/permissions ask",
                          "/permissions no-prompt", "/quit"],
                         ["已收到"])
    output = capsys.readouterr().out
    assert "ask  [当前]" in output and "no-prompt  [当前]" in output
    assert "审批方式 · no-prompt" in output and "审批方式 · ask" in output
    assert len(client.calls) == 1
    assert all("/permissions" not in str(message) for message in client.calls[0]["messages"])

    interact([*workspace, "--sessions", "continue"], ["/permissions", "", "/quit"], [])
    assert "ask  [当前]" in capsys.readouterr().out
    assert main([*base, *workspace, "/permissions no-prompt"]) == 2
    assert "终端交互命令" in capsys.readouterr().err


def test_full_access_menu_applies_to_a_reopened_cli_session(cli_session, tmp_path, capsys):
    _, _, _, interact = cli_session
    workspace = ["--workspace", str(tmp_path)]
    client, _ = interact([*workspace, "--sessions", "new"],
                         ["/permissions", "4", "保存一轮", "/quit"], ["已收到"])
    assert len(client.calls) == 1
    assert "审批方式 · full-access" in capsys.readouterr().out

    interact([*workspace, "--sessions", "continue"],
             ["/permissions", "", "/permissions ask", "/quit"], [])
    output = capsys.readouterr().out
    assert "full-access  [当前]" in output
    assert "已为所有会话关闭完全访问" in output

    interact([*workspace, "--sessions", "continue"], ["/permissions", "", "/quit"], [])
    assert "ask  [当前]" in capsys.readouterr().out


@pytest.mark.parametrize(("keys", "expected"), [(("3", "\r"), "3"), (("\r",), "")])
def test_permission_menu_clears_after_numeric_selection(monkeypatch, keys, expected):
    monkeypatch.setenv("TERM", "xterm-256color")
    output = StringIO()
    console = Console(file=output, width=72, height=20, force_terminal=True, legacy_windows=False)
    broker = terminal_console.ConsoleBroker()
    monkeypatch.setattr(broker, "can_reveal", lambda: True)
    monkeypatch.setattr("rich.console.Console", lambda: console)

    @contextmanager
    def read_keys():
        yield iter(keys).__next__

    monkeypatch.setattr(terminal_console, "_menu_key_reader", read_keys)
    assert broker.choose_number(["1  逐条询问 [当前]", "2  按规则批准", "3  前台 Shell 免审批"], "123") == expected
    rendered = output.getvalue()
    assert "逐条询问 [当前]" in rendered
    assert "\x1b[?25h" in rendered and rendered.endswith("\x1b[2K")


def simulate_terminal(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(reply_display, "Console", lambda: Console(
        width=46, height=25, force_terminal=True, legacy_windows=False, color_system="standard",
    ))


def test_interactive_terminal_renders_only_final_markdown(cli_session, tmp_path, capsys, monkeypatch):
    simulate_terminal(monkeypatch)
    home, _, _, interact = cli_session
    path = "src/main/resources/templates/fragments/layout.html"
    answer = (
        "# 项目简介\n\n"
        "| 项目 | 内容 |\n| --- | --- |\n"
        "| 模板 | `" + path + "` |\n"
        "| 构建 | Maven / Gradle |\n\n"
        "```python\nreturn 123\n```\n"
    )
    args = ["--workspace", str(tmp_path), "--sessions", "new", "--trace", "on"]
    interact(args, ["介绍项目", "/help", "/usage turn", "/quit"], [answer])
    captured = capsys.readouterr()
    plain = re.sub(r"\x1b\[[0-9;]+m", "", captured.out)
    assert plain.count("╭") == plain.count("╰") == 1 and "# 项目简介" not in plain
    assert plain.index("用量 · 最近一轮") < plain.index("╭")
    assert re.search(r"\x1b\[[0-9;]+mreturn", captured.out)
    assert "等待响应" in captured.err and "╭" not in captured.err
    assert "\n/project 查看或刷新当前目录的项目概览\n" in plain
    assert "已报告 token" in plain

    rows = [line.split("│") for line in plain.splitlines() if line.count("│") == 3]
    assert len({cell_len(row[1]) for row in rows}) == 1
    path_rows = [row[2].strip() for row in rows if row[1].strip() in {"模板", ""}]
    assert len(path_rows) >= 2 and "".join(path_rows) == path

    entry = home.lookup(tmp_path)
    store = ConversationStore(home)
    assert store.history(entry.id, store.latest(entry.id).id)[0]["answer"] == answer


def test_terminal_keeps_visible_tool_preface_outside_reply_panel(capsys, monkeypatch):
    simulate_terminal(monkeypatch)
    reply = "# 最终回复"
    preface = "**工具执行说明**\n\n"
    result = TurnResult("已实时打印的操作\n\n" + preface + reply, "allow",
                        display_text=preface + reply, final_text=reply)
    print_result(result, render_reply=True)
    output = capsys.readouterr().out
    assert output.startswith(preface) and "╭" in output and "已实时打印的操作" not in output
