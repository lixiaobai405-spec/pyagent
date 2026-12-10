"""离线查询和终端汇总；未知费用单独计数，不以 0 元代替。"""

from datetime import datetime, timezone, timedelta
from decimal import Decimal
from .services import service_report

SHANGHAI = timezone(timedelta(hours=8))


class UsageService:
    def __init__(self, store, recorder=None):
        self.store, self.recorder = store, recorder

    def records(self, scope="session"):
        records = self.store.read()
        if scope == "all":
            return records
        if scope == "today":
            today = datetime.now(SHANGHAI).date()
            return [r for r in records if datetime.fromisoformat(r["started_at"]).astimezone(SHANGHAI).date() == today]
        if self.recorder is None:
            raise ValueError("session/turn 查询需要活动会话；离线使用 today/all")
        records = [r for r in records if r["session_id"] == self.recorder.session_id]
        if scope == "session":
            return records
        if scope == "turn":
            return [r for r in records if r["turn_id"] == self.recorder.last_turn_id and r["turn_id"]]
        raise ValueError("用法：/usage [turn|session|today|all] [--details]")

    def report(self, scope="session", details=False):
        records = self.records(scope)
        labels = {"turn": "最近一轮", "session": "当前会话", "today": "今日", "all": "全部历史"}
        return self._format(records, labels[scope], details)

    def report_turn_summary(self):
        records = self.records("turn")
        if records or self.recorder.write_failures:
            return self._format(records, "最近一轮", False, compact=True)
        return ""

    def report_for_turn(self, turn_id):
        records = [record for record in self.store.read() if record.get("turn_id") == turn_id]
        if not records:
            return "该轮没有已记录的模型或搜索请求。"
        return self._format(records, "本次执行", False)

    def _format(self, records, label, details, *, compact=False):
        model_records = [r for r in records if r.get("record_type") != "service"]
        service_records = [r for r in records if r.get("record_type") == "service"]
        totals = {k: sum(r["usage"].get(k) or 0 for r in model_records)
                  for k in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens")}
        known = [r for r in model_records if r["estimated_cost"] is not None]
        amount = sum((Decimal(r["estimated_cost"]) for r in known), Decimal(0))
        unknown_costs = len(model_records) - len(known)
        has_estimate = bool(known)
        plugins = [r for r in model_records if r.get("plugin_usage") is not None]
        if plugins:
            model_costs = [r.get("model_estimated_cost", r["estimated_cost"]) for r in model_records]
            plugin_costs = [r.get("plugin_estimated_cost") for r in plugins]
            model_amounts = [Decimal(cost) for cost in model_costs if cost is not None]
            plugin_amounts = [Decimal(cost) for cost in plugin_costs if cost is not None]
            model_amount = sum(model_amounts, Decimal(0))
            plugin_amount = sum(plugin_amounts, Decimal(0))
            # 即使插件计量缺失，也不能漏掉已经明确的模型费用。
            amount = model_amount + plugin_amount
            has_estimate = bool(model_amounts or plugin_amounts)
        failures = sum(r["status"] in {"error", "failed", "cancelled"} for r in records)
        lines = [f"用量 · {label} | 请求 {len(records)} 次 | 失败 {failures} 次"]
        if compact:
            fields = []
            for field, name in (("input_tokens", "输入"), ("output_tokens", "输出")):
                reported = sum(r["usage"][field] is not None for r in model_records)
                value = f"{totals[field]:,}"
                if reported < len(model_records):
                    value = f"{value}（部分已报告）" if reported else "未知"
                fields.append(f"{name} token {value}")
            cost = f"¥{amount:.8f} CNY"
            if unknown_costs:
                cost = f"{cost}（部分已知）" if has_estimate else "未知"
            fields.append(f"预估费用 {cost}")
            lines.append(" | ".join(fields))
        else:
            incomplete = sum(None in (r["usage"]["input_tokens"], r["usage"]["output_tokens"]) for r in model_records)
            lines.extend([
                f"已报告 token：输入 {totals['input_tokens']:,}（缓存命中 {totals['cached_input_tokens']:,}）"
                f" | 输出 {totals['output_tokens']:,}（已报告推理明细 {totals['reasoning_tokens']:,}，已含在输出中）",
                f"已知部分预估费用：¥{amount:.8f} CNY | 费用未知 {unknown_costs} 次 | 用量缺失 {incomplete} 次",
                "费用按请求时公开单价估算，实际扣费以服务商账单为准。",
            ])
        if plugins:
            calls = sum(r["plugin_usage"].get("tool_usage") or 0 for r in plugins)
            pages = sum(r["plugin_usage"].get("page_usage") or 0 for r in plugins)
            unknown = sum(r.get("plugin_estimated_cost") is None for r in plugins)
            lines.append(f"费用拆分：已知模型 ¥{model_amount:.8f} | 已知插件 ¥{plugin_amount:.8f} CNY")
            lines.append(f"联网插件：已报告调用 {calls} 次 | 已报告页面 {pages} 个 | 插件费用未知 {unknown} 次请求")
        if service_records or label == "本次执行":
            lines.append(f"请求分类：模型 {len(model_records)} 次 | 独立搜索服务 {len(service_records)} 次")
        if not compact:
            missing_cache = sum(r["usage"]["cached_input_tokens"] is None for r in model_records)
            missing_reasoning = sum(r["usage"]["reasoning_tokens"] is None for r in model_records)
            if missing_cache or missing_reasoning:
                lines.append(f"未报告明细：缓存 {missing_cache} 次，推理 {missing_reasoning} 次（未报告不代表为零）。")
        if self.recorder and self.recorder.write_failures:
            lines.append(f"警告：账本写入失败 {self.recorder.write_failures} 次，统计不完整。")
        if details:
            lines.append("时间 | 用途 | 模型 | 协议 | 输入/缓存/输出 | 预估 CNY | 状态 | 请求 ID")
            for r in model_records:
                u = r["usage"]
                counts = "/".join("?" if u[k] is None else str(u[k]) for k in ("input_tokens", "cached_input_tokens", "output_tokens"))
                lines.append(f"{r['started_at']} | {r['purpose']} | {r['model']} | {r['protocol']} | {counts} | "
                             f"{r['estimated_cost'] if r['estimated_cost'] is not None else '?'} | {r['status']} | {r['request_id']}")
                if r.get("plugin_usage") is not None:
                    lines.append(f"  插件调用/页面：{r['plugin_usage'].get('tool_usage')}/{r['plugin_usage'].get('page_usage')}"
                                 f" | 模型费用：{r.get('model_estimated_cost')} | 插件费用：{r.get('plugin_estimated_cost')}")
        lines.extend(service_report(service_records, details))
        return "\n".join(lines)
