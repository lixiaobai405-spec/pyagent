"""保持 tool_use/tool_result 配对的裁剪与预算操作。"""

import json


def estimate_size(messages):
    return len(json.dumps(messages, ensure_ascii=False))


def message_has_tool_use(message):
    return message.get("role") == "assistant" and isinstance(message.get("content"), list) and any(b.get("type") == "tool_use" for b in message["content"])


def is_tool_result_message(message):
    return message.get("role") == "user" and isinstance(message.get("content"), list) and any(b.get("type") == "tool_result" for b in message["content"])


def collect_tool_results(messages):
    return [(mi, bi, block) for mi, message in enumerate(messages)
            if message.get("role") == "user" and isinstance(message.get("content"), list)
            for bi, block in enumerate(message["content"]) if block.get("type") == "tool_result"]


class ContextBudget:
    def __init__(self, outputs, transcripts):
        self.outputs, self.transcripts = outputs, transcripts

    def tool_result_budget(self, messages, max_chars=200000):
        # Scheduled jobs and team/background notifications can follow an unseen result.
        for message in reversed(messages):
            if is_tool_result_message(message):
                break
            if message["role"] == "assistant":
                return messages
        else:
            return messages
        blocks = [block for block in message["content"] if block.get("type") == "tool_result"]
        total = sum(len(str(block.get("content", ""))) for block in blocks)
        if total <= max_chars:
            return messages
        for block in sorted(blocks, key=lambda item: len(str(item.get("content", ""))), reverse=True):
            if total <= max_chars:
                break
            old = str(block.get("content", ""))
            block["content"] = self.outputs.persist_large(block.get("tool_use_id", "unknown"), old)
            total += len(block["content"]) - len(old)
        return messages

    def snip_compact(self, messages, max_messages=50):
        if len(messages) <= max_messages:
            return messages
        head_end = 3
        tail_start = len(messages) - (max_messages - head_end - 1)
        if message_has_tool_use(messages[head_end - 1]):
            while head_end < len(messages) and is_tool_result_message(messages[head_end]):
                head_end += 1
        if tail_start > 0 and is_tool_result_message(messages[tail_start]) and message_has_tool_use(messages[tail_start - 1]):
            tail_start -= 1
        if head_end >= tail_start:
            return messages
        middle = messages[head_end:tail_start]
        if len(middle) == 1 and self.transcripts.is_archive(middle[0]):
            return messages
        archive = self.transcripts.write(messages)
        return messages[:head_end] + [{"role": "user", "content": f"[{tail_start - head_end} messages archived at {archive}]"}] + messages[tail_start:]

    def micro_compact(self, messages, target_chars=None, keep_recent=3):
        last_assistant = next((i for i in range(len(messages) - 1, -1, -1) if messages[i].get("role") == "assistant"), -1)
        consumed = [(mi, bi, block) for mi, bi, block in collect_tool_results(messages) if mi <= last_assistant]
        for _, _, block in consumed[:-keep_recent] if keep_recent else consumed:
            if target_chars is not None and estimate_size(messages) <= target_chars:
                break
            content = str(block.get("content", ""))
            if len(content) <= 120:
                continue
            reference = self.outputs.persisted_reference(content) or self.outputs.save(block.get("tool_use_id", "unknown"), content)
            block["content"] = f"[Earlier tool result saved at {reference}]"
        return messages

    def fit_tool_results(self, messages, target_chars):
        blocks = [block for _, _, block in collect_tool_results(messages)]
        for block in sorted(blocks, key=lambda item: len(str(item.get("content", ""))), reverse=True):
            if estimate_size(messages) <= target_chars:
                break
            content = str(block.get("content", ""))
            replacement = self.outputs.preview(block.get("tool_use_id", "unknown"), content, preview_chars=1000)
            if len(replacement) < len(content):
                block["content"] = replacement
        return messages
