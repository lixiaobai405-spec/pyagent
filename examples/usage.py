"""离线演示：将模拟用量写入临时账本，查看轮次摘要和查询明细。"""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from python_agent.mechanisms.usage import UsageRecorder, UsageService, UsageStore


def main():
    with TemporaryDirectory(prefix="python-agent-usage-") as directory:
        recorder = UsageRecorder(UsageStore(Path(directory)), "https://api.xiaomimimo.com/anthropic")
        with recorder.turn(), recorder.scope(purpose="main"):
            recorder.request(lambda: NS(model="mimo-v2.6-flash", usage=NS(
                input_tokens=2000, cache_read_input_tokens=8000, output_tokens=2000)),
                "anthropic", "mimo-v2.6-flash")
        service = UsageService(recorder.store, recorder)
        print(service.report_turn_summary())
        print()
        print(service.report("turn", details=True))
        assert service.records("turn")[0]["estimated_cost"] == "0.00616"


if __name__ == "__main__":
    main()
