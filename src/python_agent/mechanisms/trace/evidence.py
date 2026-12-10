"""Summarize provider-ready input without storing its text by default."""

from hashlib import sha256
import re

from .privacy import SENSITIVE_ENV


_ARTIFACT = re.compile(r"(?:tool-result|transcript):[a-f0-9]{32}\b")
_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
                          re.DOTALL)
_OMIT = {"authorization", "api_key", "auth_token", "reasoning_content", "thinking", "signature",
         "encrypted_content"}


def text_fields(text):
    return {"chars": len(text), "sha256": sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()}


def request_evidence(payload, known_notifications, privacy):
    items = payload.get("messages", payload.get("input", ()))
    results, notifications, roles = [], [], {}

    def record_result(call_id, content, index):
        text = _content_text(content)
        results.append({"call_id": privacy.text(call_id, 180), "item": index, **text_fields(text),
                        "artifacts": list(dict.fromkeys(_ARTIFACT.findall(text)))})

    def record_user(text, index):
        if text.startswith("<task_notification>\n"):
            note = known_notifications.get(text_fields(text)["sha256"])
            if note is not None:
                notifications.append({"item": index, **note})

    for index, item in enumerate(items):
        role = item.get("role", item.get("type", "other"))
        roles[role] = roles.get(role, 0) + 1
        content = item.get("content")
        if role == "tool":
            record_result(item.get("tool_call_id"), content, index)
        elif role == "function_call_output":
            record_result(item.get("call_id"), item.get("output"), index)
        elif role == "user":
            if isinstance(content, str):
                record_user(content, index)
            for block in content if isinstance(content, list) else ():
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_result":
                    record_result(block.get("tool_use_id"), block.get("content"), index)
                elif block.get("type") in {"text", "input_text"}:
                    record_user(_content_text([block]), index)
    return {"items": len(items), "roles": roles, "tool_results": results, "notifications": notifications}


def _content_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(block["text"] for block in content if isinstance(block, dict)
                       and isinstance(block.get("text"), str))
    return ""


def diagnostic_payload(value, privacy):
    if isinstance(value, str):
        return privacy.text(_PRIVATE_KEY.sub("[已隐藏私钥]", value), limit=None)
    if isinstance(value, list):
        return [diagnostic_payload(item, privacy) for item in value]
    if isinstance(value, dict):
        if value.get("type") in {"reasoning", "thinking", "redacted_thinking"}:
            return {"type": value["type"], "content": "[已隐藏内部推理]"}
        return {key: ("[已脱敏]" if key in _OMIT or SENSITIVE_ENV.search(key)
                      else diagnostic_payload(item, privacy)) for key, item in value.items()}
    return value
