"""离线观察 Responses 工具请求、推理项目及工具结果回传。"""

import json

from python_agent.llm.responses_translate import from_responses, to_responses_input


def main():
    tool_call = {"type": "function_call", "id": "fc_example", "call_id": "call_example", "name": "read_file",
                 "status": "completed", "arguments": '{"path":"README.md"}'}
    response = from_responses({"status": "completed", "output": [
        {"type": "reasoning", "id": "rs_example", "summary": [], "encrypted_content": "opaque-example"},
        tool_call,
    ], "usage": {"input_tokens": 100, "output_tokens": 20}})
    history = [{"role": "user", "content": "阅读 README"},
               {"role": "assistant", "content": response.content},
               {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_example", "content": "项目介绍"}]}]
    items = to_responses_input(history)
    assert items[-2] == tool_call
    assert items[-1]["call_id"] == response.tool_calls[0].id
    print(json.dumps(items, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
