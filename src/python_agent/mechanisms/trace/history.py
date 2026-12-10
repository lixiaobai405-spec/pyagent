"""Read saved execution steps and their existing usage records."""

from datetime import datetime, timedelta, timezone

from .privacy import visible_text
from .runtime import APPROVAL_LABELS, FAILED, format_round_elapsed, status_label
from .store import RUN_ID


USAGE = "用法：/trace [list | <轮次 ID> [步骤] | <步骤>] [--failed]"
BEIJING = timezone(timedelta(hours=8))


def display_time(value):
    try:
        timestamp = datetime.fromisoformat(value)
        if timestamp.tzinfo is not None:
            return f"{timestamp.astimezone(BEIJING).isoformat(sep=' ')}（北京时间）"
    except (ValueError, OverflowError):
        pass
    return value


class TraceHistory:
    def __init__(self, store, usage):
        self.store, self.usage = store, usage

    def query(self, args=(), *, latest=None):
        try:
            return visible_text(self._query(list(args), latest))
        except OSError:
            raise ValueError("读取执行记录失败。请检查当前工作区执行记录的目录和访问权限。") from None
        except (TypeError, KeyError, AttributeError):
            raise ValueError("执行记录格式不完整。") from None

    def _query(self, args, latest):
        if args == ["list"]:
            lines = []
            for run_id in self.store.recent():
                events, _ = self.store.read(run_id)
                end = next((e for e in reversed(events) if e["event"] == "run_end"), {})
                started = next((e for e in events if e["event"] == "run_start"), {})
                lines.append(f"{run_id} | {display_time(started.get('time', '?'))} | "
                             f"{status_label(end.get('status', 'interrupted'))}")
            return "\n".join(lines) or "没有执行记录。"
        failed_only = "--failed" in args
        args = [arg for arg in args if arg != "--failed"]
        run_id = args.pop(0) if args and RUN_ID.fullmatch(args[0]) else latest
        if len(args) > 1 or (args and not (args[0].isascii() and args[0].isdigit())):
            raise ValueError(USAGE)
        if run_id is None:
            recent = self.store.recent(1)
            if not recent:
                return "没有执行记录。"
            run_id = recent[0]
        step = int(args[0]) if args else None
        return self.render_run(run_id, *self.store.read(run_id), step=step, failed_only=failed_only)

    def render_run(self, run_id, events, skipped, *, step=None, failed_only=False):
        steps, requests, end = {}, {}, {}
        for event in events:
            kind = event["event"]
            if kind == "run_end":
                end = event
            elif kind == "tool_start":
                steps[event["step"]] = {"start": event, "events": []}
            elif kind == "request_start":
                requests[event["request"]] = {"start": event}
            elif kind == "request_end" and event["request"] in requests:
                requests[event["request"]]["end"] = event
            elif kind in {"approval", "process_start", "background_start", "tool_output", "output_truncated",
                          "tool_end"} and event.get("step") in steps:
                record = steps[event["step"]]
                record["events"].append(event)
                if kind == "tool_end":
                    record["end"] = event
        lines = [f"执行记录 {run_id} | {status_label(end.get('status', 'interrupted'))}"]
        if "elapsed" in end:
            lines[0] += f" · {format_round_elapsed(end['elapsed'])}"
        if skipped:
            lines.append(f"已跳过 {skipped} 条损坏或不兼容的记录。")
        if step is not None:
            if failed_only:
                raise ValueError("查询单个步骤时无需指定 --failed。")
            if step not in steps:
                raise ValueError("找不到该步骤。")
            lines.extend(self._step_summary(steps[step], detail=True))
            lines.extend(self._request_summary(request) for request in requests.values()
                         if request["start"].get("step") == step)
        else:
            before_steps = len(lines)
            for record in steps.values():
                if not failed_only or record.get("end", {}).get("status") in FAILED:
                    lines.extend(self._step_summary(record))
            if len(lines) == before_steps:
                lines.append("没有失败工具步骤。" if failed_only else "没有工具步骤。")
            lines.extend(self._request_summary(request) for request in requests.values()
                         if not failed_only or request.get("end", {}).get("status") in FAILED)
            try:
                lines.append(self.usage.report_for_turn(run_id))
            except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
                lines.append("用量账本读取失败。")
        return "\n".join(lines)

    @staticmethod
    def _request_summary(request):
        start, end = request["start"], request.get("end", {})
        category = "模型" if start["category"] == "model" else "搜索服务"
        status = status_label(end.get("status", "interrupted"))
        duration = f" · {end['elapsed']:.2f}s" if "elapsed" in end else ""
        step = f" · 工具 {start['step']:02d}" if isinstance(start.get("step"), int) else ""
        result = f"请求 {start['request']:02d} | {category} {start['name']} | {start['purpose']} | {status}{duration}{step}"
        if evidence := start.get("input"):
            notes = ", ".join(note["task_id"] for note in evidence.get("notifications", ()))
            result += f" · 输入 {evidence['items']} 项 · 工具结果 {len(evidence['tool_results'])} 条"
            if notes:
                result += f" · 通知 {notes}"
        if payload_file := start.get("payload_file"):
            result += f" · 诊断 {payload_file}"
        return result

    @staticmethod
    def _step_summary(step, detail=False):
        start, end, events = step["start"], step.get("end", {}), step["events"]
        task_id = next((e["task_id"] for e in events if e["event"] == "background_start"), None)
        actor = task_id or start.get("actor")
        tag = f" · {actor}" if actor else ""
        elapsed = f" · {end['elapsed']:.2f}s" if "elapsed" in end else ""
        code = f" · 退出码 {end['exit_code']}" if end.get("exit_code") is not None else ""
        summary = f" · {end['summary']}" if end.get("summary") else ""
        lines = [f"{start['step']:02d} | {start['tool']}{tag} | "
                 f"{status_label(end.get('status', 'interrupted'))}{elapsed}{code}{summary} | {start['target']}"]
        if (model_tool := start.get("model_tool")) and model_tool != start["tool"]:
            lines[0] += f" · 模型调用 {model_tool}"
        if not detail:
            return lines
        lines.append(f"开始时间 {display_time(start['time'])}")
        if start.get("request") is not None:
            lines.append(f"模型请求 {start['request']:02d} · 调用 {start['call_id']}")
        if end.get("result_chars") is not None:
            lines.append(f"工具返回 {end['result_chars']} 字符")
        if end.get("artifact"):
            lines.append(f"输出归档 {end['artifact']}")
        if start.get("parent"):
            lines.append(f"父步骤 {start['parent']:02d}")
        for event in events:
            if event["event"] == "process_start":
                lines.append(f"执行目录 {event['cwd']}")
            elif event["event"] == "approval":
                lines.append(APPROVAL_LABELS.get(event["status"], "审批状态未知"))
            elif event["event"] == "tool_output":
                prefix = "[stderr] " if event["stream"] == "stderr" else ""
                lines.append(prefix + event["text"].rstrip("\n"))
            elif event["event"] == "output_truncated":
                lines.append(f"[部分命令输出已省略，保存上限 {event['limit']} 字符、{event['lines']} 行]")
        return lines
