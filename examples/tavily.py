"""离线 Tavily 搜索与服务账本；临时数据，使用假客户端，不读取密钥。"""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import json

from python_agent.mechanisms.usage import UsageRecorder, UsageService, UsageStore
from python_agent.mechanisms.web.service import WebService
from python_agent.mechanisms.web.providers.tavily import TavilySearchProvider


def main():
    with TemporaryDirectory(prefix="python-agent-tavily-") as directory:
        recorder = UsageRecorder(UsageStore(Path(directory)))
        payload = {"request_id": "offline-example-1", "usage": {"credits": 1}, "results": [
            {"title": "Python pathlib 文档", "url": "https://docs.python.org/3/library/pathlib.html",
             "content": "这是模拟搜索摘要，不是真实联网内容。"}]}
        provider = TavilySearchProvider(lambda: NS(search=lambda params: payload), recorder, usd_per_credit="0.008")
        service = WebService(provider)
        try:
            with recorder.turn():
                print(json.dumps(service.search("Python pathlib docs", 3), ensure_ascii=False, indent=2))
            print(UsageService(recorder.store, recorder).report("turn", True))
            row = recorder.store.read()[0]
            assert row["service_usage"]["credits"] == "1" and row["estimated_cost"] == "0.008"
            assert row["usage"]["input_tokens"] is None  # 不把服务调用假装成模型用量。
        finally:
            service.close()


if __name__ == "__main__":
    main()
