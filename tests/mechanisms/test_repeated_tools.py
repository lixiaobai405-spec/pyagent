from python_agent.core.models import ToolCall
from python_agent.mechanisms.repetition import RepeatedTools
from python_agent.tools.shell import ProcessOutcome


def test_repeat_notice_is_once_per_failure_and_workspace_revision(tmp_path):
    repetition = RepeatedTools()
    call = ToolCall("first", "bash", {"command": "mvn", "arguments": ["test"]})
    failed = ProcessOutcome.exited("compile failed", 1)
    source = tmp_path / "source"
    source.write_text("before")
    for i in range(27):
        repetition.shell(call, tmp_path, failed, repetition.epoch)
        assert bool(repetition.take_notices()) == (i == 1)
    assert "No new process" in repetition.repeated_shell(call, tmp_path)
    source.write_text("after file edit")
    assert repetition.repeated_shell(call, tmp_path) is None
    repetition.shell(call, tmp_path, failed, repetition.epoch)
    assert repetition.take_notices() == []
    repetition.shell(call, tmp_path, failed, repetition.epoch)
    assert len(repetition.take_notices()) == 1


def test_transient_outcomes_success_and_old_epoch_do_not_warn(tmp_path):
    repetition = RepeatedTools()
    call = ToolCall("first", "bash", {"command": "mvn", "arguments": ["test"]})
    before = repetition.epoch
    repetition.begin_query()
    for outcome in (ProcessOutcome.exited("Connection temporarily unavailable", 1),
                    ProcessOutcome("Timeout", "timeout"), ProcessOutcome.exited("ok", 0)):
        for _ in range(2):
            repetition.shell(call, tmp_path, outcome, repetition.epoch)
    repetition.shell(call, tmp_path, ProcessOutcome.exited("compile failed", 1), before)
    repetition.shell(call, tmp_path, ProcessOutcome.exited("compile failed", 1), repetition.epoch)
    assert repetition.take_notices() == []


def test_archive_notice_uses_range_and_result_identity():
    repetition = RepeatedTools()
    for offset in (1900, 4000, 1900):
        call = ToolCall("read", "read_artifact", {"reference": "log", "offset": offset, "limit": 1000})
        repetition.archive(call, str(offset), repetition.epoch)
        if offset == 4000:
            assert repetition.take_notices() == []
    assert len(repetition.take_notices()) == 1
    repetition.archive(call, "changed content", repetition.epoch)
    assert repetition.take_notices() == []
