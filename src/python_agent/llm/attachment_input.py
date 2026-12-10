"""Resolve session attachment references at the model request boundary."""

from base64 import b64encode
from urllib.parse import urlsplit

from ..mechanisms.attachments import AttachmentError, AttachmentRef


_IMAGE_MODELS = {
    ("openai_responses", "api.openai.com", "/v1"): {"gpt-6.2-sol", "gpt-6.1-terra"},
    ("anthropic", "api.xiaomimimo.com", "/anthropic"): {"mimo-v2.6-flash"},
    ("openai", "api.deepseek.com", ""): {"deepseek-flash"},
    ("openai", "api.deepseek.com", "/v1"): {"deepseek-flash"},
}


def supports_image_input(protocol, base_url, model):
    try:
        endpoint = urlsplit(base_url or "")
        if (endpoint.scheme != "https" or endpoint.port not in (None, 443)
                or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment):
            return False
    except ValueError:
        return False
    key = (protocol, endpoint.hostname, endpoint.path.rstrip("/"))
    return model in _IMAGE_MODELS.get(key, ())


def _render_references(messages, render):
    output = []
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list) or not any(
                isinstance(block, dict) and block.get("type") == "attachment" for block in content):
            output.append(message)
            continue
        blocks = []
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "attachment":
                blocks.append(block)
            else:
                blocks.append(render(AttachmentRef.from_dict(block["ref"])))
        output.append({**message, "content": blocks})
    return output


def _label(ref):
    return f"[附件：{ref.name}（{ref.media_type}）]"


def project_attachment_references(messages):
    return _render_references(messages, lambda ref: {"type": "text", "text": _label(ref)})


def materialize_attachments(messages, *, store, purpose, protocol, base_url, model):
    if purpose != "main":
        return project_attachment_references(messages), ()
    redactions = []

    def render(ref):
        label = _label(ref)
        if store.is_skipped(ref):
            return {"type": "text", "text": f"{label}（本轮跳过）"}
        data = store.read(ref)
        if ref.kind == "image":
            if not supports_image_input(protocol, base_url, model):
                raise AttachmentError("当前请求模型不支持图片，请选择支持图片的模型或移除图片。")
            encoded = b64encode(data).decode("ascii")
            redactions.append((f"data:{ref.media_type};base64,{encoded}", label))
            redactions.append((encoded, label))
            return {"type": "image", "source": {"type": "base64", "media_type": ref.media_type, "data": encoded}}
        selected = ""
        if ref.selected_range:
            first, last = ref.selected_range
            unit = "页" if ref.kind == "pdf" else "行"
            selected = f" · 第 {first}–{last} {unit}"
        text = f"\n{label}（参考资料{selected}）\n{data.decode('utf-8')}\n[/附件]\n"
        redactions.append((text, label))
        return {"type": "text", "text": text}

    return _render_references(messages, render), tuple(redactions)


def redact_attachment_payload(value, redactions):
    if isinstance(value, str):
        for private, display in redactions:
            value = value.replace(private, display)
        return value
    if isinstance(value, list):
        return [redact_attachment_payload(item, redactions) for item in value]
    if isinstance(value, dict):
        return {name: redact_attachment_payload(item, redactions) for name, item in value.items()}
    return value


def inline_image_url(block):
    source = block.get("source", {})
    media_type, data = source.get("media_type"), source.get("data")
    if source.get("type") != "base64" or media_type not in {"image/png", "image/jpeg"} or not data:
        raise AttachmentError("无法转换图片附件。")
    return f"data:{media_type};base64,{data}"


def assert_resolved_attachments(messages):
    for message in messages:
        content = message.get("content")
        if isinstance(content, list) and any(
                isinstance(block, dict) and block.get("type") == "attachment" for block in content):
            raise AttachmentError("附件引用尚未解析，无法发送。")
