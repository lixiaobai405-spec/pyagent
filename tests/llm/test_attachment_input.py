from base64 import b64decode, b64encode
from types import SimpleNamespace

import pytest
from PIL import Image

from conftest import FakeClient, response
from python_agent.config import Settings
from python_agent.infrastructure.agent_home import AgentHome, WorkspaceStorage
from python_agent.llm.attachment_input import materialize_attachments
from python_agent.mechanisms.attachments import AttachmentError, load_clipboard_attachment, load_file_attachment
from python_agent.session import AgentSession


ROUTES = [
    ("anthropic", "https://api.xiaomimimo.com/anthropic", "mimo-v2.6-flash", "messages", "text", "image"),
    ("openai_responses", "https://api.openai.com/v1", "gpt-6.2-sol", "input", "input_text", "input_image"),
    ("openai_responses", "https://api.openai.com/v1", "gpt-6.1-terra", "input", "input_text", "input_image"),
    ("openai", "https://api.deepseek.com/v1", "deepseek-flash", "messages", "text", "image_url"),
]


def attachments_for(tmp_path, monkeypatch, workspace):
    logs = tmp_path / "synthetic.log"
    logs.write_text("omitted-line\nsynthetic-log-payload\n", encoding="utf-8")
    pdf = tmp_path / "synthetic.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr("python_agent.mechanisms.attachments.extract_pdf_text",
                        lambda *_: ("[第 3 页]\nsynthetic-pdf-payload".encode(), (3, 3), ()))
    pictures = [load_clipboard_attachment(lambda: Image.new("RGB", (3, 2), color))
                for color in ("red", "blue", "green")]
    return (load_file_attachment(workspace, str(logs), lines=(2, 2)), pictures[0],
            load_file_attachment(workspace, str(pdf), pages=(3, 3)), *pictures[1:])


@pytest.mark.parametrize("protocol,endpoint,model,field,text_type,image_type", ROUTES)
def test_sdk_receives_three_images_and_selected_text_but_diagnostics_keep_only_labels(
        tmp_path, monkeypatch, protocol, endpoint, model, field, text_type, image_type):
    calls = []

    def create(**request):
        calls.append(request)
        if protocol == "anthropic":
            return response("offline answer")
        if protocol == "openai_responses":
            return {"status": "completed", "output": [{"type": "message", "content": [
                {"type": "output_text", "text": "offline answer"}]}]}
        return SimpleNamespace(choices=[
            SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content="offline answer")),
        ])

    sdk = SimpleNamespace(messages=SimpleNamespace(create=create), responses=SimpleNamespace(create=create),
                          chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    storage = WorkspaceStorage(AgentHome(tmp_path / "agent-home"), tmp_path)
    settings = Settings(tmp_path, model=model, protocol=protocol, base_url=endpoint,
                        enable_memory=False, trace_payloads=True)
    with AgentSession(settings, client=sdk, storage=storage, trace_enabled=True) as session:
        items = attachments_for(tmp_path, monkeypatch, session.components.workspace)
        result = session.submit("Analyze these attachments", attachments=items)
        assert result.final_text == "offline answer"
        request, = calls
        assert request["model"] == model
        message, = [item for item in request[field] if item.get("role") == "user"]
        blocks = message["content"]
        assert [block["type"] for block in blocks] == [text_type, text_type, image_type, text_type,
                                                       image_type, image_type]
        assert blocks[0]["text"] == "Analyze these attachments"
        assert "synthetic-log-payload" in blocks[1]["text"] and "omitted-line" not in blocks[1]["text"]
        assert "synthetic-pdf-payload" in blocks[3]["text"]
        for block, index in zip((blocks[i] for i in (2, 4, 5)), (1, 3, 4)):
            if protocol == "anthropic":
                encoded = block["source"]["data"]
                assert block["source"]["type"] == "base64"
            else:
                url = block["image_url"]
                if protocol == "openai":
                    url = url["url"]
                header, encoded = url.split(",", 1)
                assert header == "data:image/png;base64"
            assert b64decode(encoded) == items[index].data
        trace = session.components.trace
        events, _ = trace.store.read(trace.latest_id)
        event, = [event for event in events if event["event"] == "request_start"]
        diagnostic = (trace.store.root / event["payload_file"]).read_text(encoding="utf-8")
        for absent in ("synthetic-log-payload", "synthetic-pdf-payload",
                       b64encode(items[1].data).decode(), str(tmp_path)):
            assert absent not in diagnostic
        assert "synthetic.log" in diagnostic and "synthetic.pdf" in diagnostic
        metadata, _ = materialize_attachments(session.history, store=session.attachment_store, purpose="memory",
                                              protocol=protocol, base_url=endpoint, model=model)
        labels = [block["text"] for block in metadata[0]["content"]]
        assert any("synthetic.pdf" in text and "text/" in text for text in labels)
        assert all("payload" not in text for text in labels)


@pytest.mark.parametrize("endpoint,model", [("https://api.deepseek.com/v1", "deepseek-pro"),
                                           ("https://example.invalid/v1", "deepseek-flash")])
def test_unknown_image_route_leaves_draft_retryable_without_request(tmp_path, endpoint, model):
    calls = []
    sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: calls.append(kw))))
    settings = Settings(tmp_path, model=model, protocol="openai", base_url=endpoint, enable_memory=False)
    image = load_clipboard_attachment(lambda: Image.new("RGB", (3, 2), "black"))
    with AgentSession(settings, client=sdk) as session:
        with pytest.raises(AttachmentError, match="不支持图片"):
            session.submit("image", attachments=(image,))
        assert session.history == []
    assert not calls


def test_recovery_checks_the_fallback_model_before_calling_it(tmp_path):
    class Overload(RuntimeError):
        status_code = 529

    settings = Settings(tmp_path, model="mimo-v2.6-flash", protocol="anthropic",
                        base_url="https://api.xiaomimimo.com/anthropic", fallback_model="text-only",
                        enable_memory=False)
    client = FakeClient([Overload(), Overload(), response("retry success")])
    image = load_clipboard_attachment(lambda: Image.new("RGB", (3, 2), "black"))
    with AgentSession(settings, client=client) as session:
        session.components.loop.recovery.sleep = lambda _: None
        assert "不支持图片" in session.submit("try image", attachments=(image,)).reason
        assert [request["model"] for request in client.calls] == ["mimo-v2.6-flash"] * 2
        assert session.history == [] and not session.last_submission_completed
        assert session.submit("try again", attachments=(image,)).final_text == "retry success"
        assert session.last_submission_completed


def test_goal_and_memory_prompts_receive_attachment_labels_only(tmp_path):
    path = tmp_path / "sample.log"
    path.write_text("sensitive-synthetic-data", encoding="utf-8")
    settings = Settings(tmp_path, model="offline", enable_memory=True)
    client = FakeClient([response("draft answer"), response('{"ok":true,"reason":"complete"}'), response("[]")])
    with AgentSession(settings, client=client) as session:
        item = load_file_attachment(session.components.workspace, path.name)
        session.goal.set_goal("finish the synthetic example", 0)
        assert session.submit("review file", attachments=(item,)).final_text == "draft answer"
    main, goal, memory = client.calls
    assert "sensitive-synthetic-data" in str(main["messages"])
    for auxiliary in (goal, memory):
        assert "sample.log" in str(auxiliary["messages"]) and "text/plain" in str(auxiliary["messages"])
        assert "sensitive-synthetic-data" not in str(auxiliary["messages"])
