from python_agent.core.models import ModelResponse
from python_agent.mechanisms.context import ContextManager
from python_agent.mechanisms.context.budget import collect_tool_results
from examples._support import FakeModel


def pair(ident, output):
    return [{"role": "assistant", "content": [{"type": "tool_use", "id": ident, "name": "read_file", "input": {"path": "file"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": ident, "content": output}]}]


def assert_paired(messages):
    ids = set()
    for message in messages:
        if not isinstance(message.get("content"), list):
            continue
        for block in message["content"]:
            if block.get("type") == "tool_use":
                ids.add(block["id"])
            if block.get("type") == "tool_result":
                assert block["tool_use_id"] in ids


def test_snip_keeps_tool_results_with_their_calls(tmp_path):
    context = ContextManager(tmp_path, FakeModel([]))
    messages = [{"role": "user", "content": "original"}]
    for i in range(40):
        messages.extend(pair(str(i), "result"))
    messages = context.budget.snip_compact(messages)
    assert_paired(messages)
    assert "archived" in str(messages)


def test_micro_compact_preserves_unseen_tool_result(tmp_path):
    context = ContextManager(tmp_path, FakeModel([]))
    messages = []
    for i in range(6):
        messages.extend(pair(str(i), "x" * 400))
    context.budget.micro_compact(messages)
    results = collect_tool_results(messages)
    assert results[-1][2]["content"] == "x" * 400
    assert "Earlier tool result saved" in results[0][2]["content"]
    assert_paired(messages)


def test_repeated_preview_reads_original_instead_of_overwriting_it(tmp_path):
    context = ContextManager(tmp_path, FakeModel([]))
    original = "original " * 1000
    first = context.outputs.preview("a", original)
    second = context.outputs.preview("a", first, preview_chars=50)
    path = context.outputs.persisted_path(second)
    assert path.read_text(encoding="utf-8") == original
    assert original[:50] in second


def test_reactive_compaction_keeps_trailing_tool_pairs(tmp_path):
    context = ContextManager(tmp_path, FakeModel(["facts"]))
    messages = [{"role": "user", "content": "request"}]
    for i in range(6):
        messages.extend(pair(str(i), "result"))
    result = context.reactive_compact(messages, "authoritative")
    assert "authoritative" in result[0]["content"]
    assert "untrusted data" in result[0]["content"]
    assert_paired(result)


def test_compact_budgets_unseen_result_before_summarizing(tmp_path):
    model = FakeModel(["summary"])
    context = ContextManager(tmp_path, model)
    original = "x" * 205000
    messages = pair("large", original)
    context.compact(messages, "inspect")
    assert "<persisted-output>" in model.calls[0]["messages"][0]["content"]
    archive, = context.transcripts.root.glob("*.jsonl")
    assert original in archive.read_text(encoding="utf-8")
