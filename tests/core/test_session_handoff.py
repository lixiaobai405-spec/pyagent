"""用离线模型验证完整问答、旧会话回退和运行事件边界。"""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from conftest import response
from python_agent.core.models import ToolCall
from python_agent.core.session import HandoffBlocked
from python_agent.mechanisms.scheduler import service as scheduler_service


def test_temporary_questions_keep_original_text_and_completed_user_replies(make_session):
    tool_reply = response(tools=[("inspected", "list_files", {})])
    tool_reply.content.insert(0, SimpleNamespace(type="text", text="工具前说明"))
    session = make_session([tool_reply, response("  最终答复  "), response("摘要"), response("定时答复"), response(" ")])
    assert session.submit("  原始问题  ").final_text == "  最终答复  "
    turn_id = session.components.usage.recorder.last_turn_id
    assert session.submit("/compact").status == "status"
    scheduler = session.components.scheduler
    scheduler.schedule_job("* * * * *", "定时问题", recurring=False)
    scheduler.tick(datetime(2026, 11, 2, 10, 0))
    assert session.poll_events().final_text == "定时答复"
    assert session.submit("没有完整回答的轮次").final_text is None
    expected = [{"turn_id": turn_id, "question": "  原始问题  ", "answer": "  最终答复  "}]
    snapshot = session.completed_questions()
    assert snapshot == expected
    snapshot[0]["question"] = "外部修改"
    assert session.completed_questions() == expected


def test_active_turn_blocks_confirmation_and_leaves_old_session_in_control(make_session, monkeypatch):
    session = make_session([response("返回旧会话")])
    complete = session.components.model.complete
    started, release = threading.Event(), threading.Event()

    def slow_complete(*args, **kwargs):
        started.set()
        assert release.wait(3)
        return complete(*args, **kwargs)

    monkeypatch.setattr(session.components.model, "complete", slow_complete)
    with ThreadPoolExecutor(max_workers=1) as executor:
        result = executor.submit(session.submit, "在途问题")
        try:
            assert started.wait(3)
            assert session.completed_questions() == []
            with pytest.raises(HandoffBlocked, match="轮次正在执行"):
                with session.prepare_handoff():
                    pytest.fail("active turn permits handoff")
        finally:
            release.set()
        assert result.result().final_text == "返回旧会话"


def test_background_run_and_unprocessed_result_both_block_handoff(make_session, monkeypatch):
    session = make_session([response("旧会话处理后台结果")])
    background = session.components.background
    release = threading.Event()

    def run_process(*_args):
        assert release.wait(3)
        return "offline output", 0

    monkeypatch.setattr(background.shell, "run_process", run_process)
    background.start(ToolCall("synthetic", "bash", {"command": "test-only"}))
    try:
        with pytest.raises(HandoffBlocked, match="后台命令正在运行"):
            with session.prepare_handoff():
                pytest.fail("running background work permits handoff")
    finally:
        release.set()
    background._threads[0].join(timeout=3)
    assert not background._threads[0].is_alive()
    with pytest.raises(HandoffBlocked, match="尚未处理的运行结果"):
        with session.prepare_handoff():
            pytest.fail("unprocessed background result permits handoff")
    assert session.poll_events().final_text == "旧会话处理后台结果"
    with session.prepare_handoff():
        assert session.poll_events() is None


def test_failed_notification_retains_background_and_team_results_without_rapid_retry(make_session, monkeypatch):
    source = make_session([ValueError("offline notification failure"), ValueError("offline user failure"),
                           response("旧会话已处理")])
    background = source.components.background
    monkeypatch.setattr(background.shell, "run_process", lambda *_: ("background result fixture", 0))
    background.start(ToolCall("synthetic", "bash", {"command": "test-only"}))
    background._threads[0].join(timeout=3)
    assert not background._threads[0].is_alive()
    source.components.teams.bus.send("alice", "lead", "team result fixture")

    assert source.poll_events().status == "error"
    assert source.poll_events() is None
    assert len(source.components.client.calls) == 1
    with pytest.raises(HandoffBlocked, match="普通消息以重试"):
        with source.prepare_handoff():
            pytest.fail("failed notification permits handoff")

    assert source.submit("第一次重试").status == "error"
    with pytest.raises(HandoffBlocked, match="尚未处理的运行结果"):
        with source.prepare_handoff():
            pytest.fail("failed retry permits handoff")
    assert source.submit("第二次重试").final_text == "旧会话已处理"
    messages = source.components.client.calls[-1]["messages"]
    assert str(messages).count("background result fixture") == 1
    assert str(messages).count("team result fixture") == 1
    with source.prepare_handoff():
        assert source.poll_events() is None


def test_late_team_event_is_rechecked_before_publication(make_session):
    source = make_session([response("旧会话处理队友消息")])
    target = make_session([])
    with pytest.raises(HandoffBlocked, match="未处理的队友消息"):
        with source.prepare_handoff() as handoff:
            source.components.teams.bus.send("alice", "lead", "交接确认后到达")
            assert source.poll_events() is None
            handoff.finish(target, publish=lambda: pytest.fail("publishing with a late event"))
    assert source.poll_events().final_text == "旧会话处理队友消息"
    assert target.poll_events() is None


def test_cron_tick_already_in_progress_is_seen_during_confirmation(make_session, monkeypatch):
    source = make_session([response("旧会话处理已入队的定时任务")])
    scheduler = source.components.scheduler
    scheduler.schedule_job("* * * * *", "即将入队的提醒")
    started, release = threading.Event(), threading.Event()
    starting_pause = threading.Event()
    original_match = scheduler_service.cron_matches
    pause = scheduler.pause_dispatch

    def slow_schedule(cron, now):
        started.set()
        assert release.wait(3)
        return original_match(cron, now)

    def pause_dispatch():
        starting_pause.set()
        pause()

    def confirm():
        with source.prepare_handoff():
            pytest.fail("an in-flight scheduler tick permits handoff")

    monkeypatch.setattr(scheduler_service, "cron_matches", slow_schedule)
    monkeypatch.setattr(scheduler, "pause_dispatch", pause_dispatch)
    with ThreadPoolExecutor(max_workers=2) as executor:
        tick = executor.submit(scheduler.tick, datetime(2026, 11, 2, 10, 0))
        try:
            assert started.wait(3)
            handoff = executor.submit(confirm)
            assert starting_pause.wait(3)
        finally:
            release.set()
        tick.result(timeout=3)
        with pytest.raises(HandoffBlocked, match="尚未处理的运行结果"):
            handoff.result(timeout=3)
    assert source.poll_events().final_text == "旧会话处理已入队的定时任务"


def test_preparation_error_unpauses_scheduler_and_user_submission(make_session):
    source = make_session([response("旧会话处理定时任务"), response("旧会话继续接受提问")])
    source.components.scheduler.schedule_job("* * * * *", "临时定时提示")
    target = make_session([])
    now = datetime(2026, 11, 2, 10, 0)

    def fail_publication():
        raise OSError("injected publication failure")

    with pytest.raises(OSError, match="injected publication failure"):
        with source.prepare_handoff() as handoff:
            source.components.scheduler.tick(now)
            assert not source.components.scheduler.has_pending()
            with pytest.raises(HandoffBlocked, match="正在交接"):
                source.submit("准备期间的提问")
            handoff.finish(target, publish=fail_publication)
    source.components.scheduler.tick(now)
    assert source.poll_events().final_text == "旧会话处理定时任务"
    assert source.submit("准备失败后继续提问").final_text == "旧会话继续接受提问"


def test_successful_handoff_keeps_old_dispatch_paused_and_transfers_durable_cron(make_session):
    source = make_session([response("旧会话处理定时任务")])
    scheduler = source.components.scheduler
    job = scheduler.schedule_job("* * * * *", "持久定时提示", durable=True)
    scheduler.schedule_job("* * * * *", "临时定时提示")
    now = datetime(2026, 11, 2, 10, 0)
    next_minute = now + timedelta(minutes=1)
    scheduler.tick(now)
    assert source.poll_events().final_text == "旧会话处理定时任务"
    published = []

    with source.prepare_handoff() as handoff:
        target = make_session([response("新会话处理定时任务")])
        handoff.finish(target, publish=lambda: published.append(True))
    assert published == [True]
    scheduler.tick(next_minute)
    assert not scheduler.has_pending()
    with pytest.raises(HandoffBlocked, match="正在交接"):
        source.submit("旧会话已交出")
    source.close()

    successor = target.components.scheduler
    assert list(successor.jobs) == [job.id]
    successor.tick(now)
    assert target.poll_events() is None
    successor.tick(next_minute)
    assert target.poll_events().final_text == "新会话处理定时任务"


def test_parked_target_holds_notifications_and_scheduler_until_activation(make_session):
    source = make_session([])
    target = make_session([response("新会话处理队友消息")])
    scheduler = target.components.scheduler
    delivered = threading.Event()
    results = []

    def receive(result):
        results.append(result.final_text)
        delivered.set()

    with source.prepare_handoff() as handoff:
        target.start_events(receive, paused=True)
        event_thread = target._event_thread
        scheduler_thread = scheduler._thread
        assert event_thread.is_alive() and scheduler_thread.is_alive()
        job = scheduler.schedule_job("* * * * *", "暂存期间暂停调度")
        scheduler.tick(datetime(2026, 11, 2, 10, 0))
        assert not scheduler.has_pending()
        scheduler.cancel_job(job.id)
        handoff.finish(target)
    source.close()

    target.components.teams.bus.send("alice", "lead", "启用之前到达")
    assert target.poll_events() is None and target.components.teams.bus.peek("lead")
    assert not target.components.client.calls and not delivered.is_set()

    target.start_events(receive)
    target.start_events(receive)
    assert target._event_thread is event_thread and scheduler._thread is scheduler_thread
    assert delivered.wait(3)
    assert results == ["新会话处理队友消息"]


def test_handoff_rejects_target_with_active_event_dispatch(make_session):
    source = make_session([])
    target = make_session([])
    target.start_events(lambda _: None)
    with source.prepare_handoff() as handoff:
        with pytest.raises(ValueError, match="启用事件处理前"):
            handoff.finish(target)
