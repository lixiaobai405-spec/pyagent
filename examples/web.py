"""离线演示：主服务调用 MiMo 假搜索，提取假网页，并核对插件费用。"""

from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from python_agent.mechanisms.usage import UsageRecorder, UsageService, UsageStore
from python_agent.mechanisms.web import WebService, build_tools
from python_agent.mechanisms.web.fetcher import WebFetcher
from python_agent.mechanisms.web.providers.mimo import MimoSearchProvider


class FakeResponse:
    status = 200

    def __init__(self):
        self.headers = Message()
        self.headers["Content-Type"] = "text/html; charset=utf-8"
        self.body = "<html><title>学习资料</title><script>ignored()</script><main><h1>工具机制</h1><p>搜索与读取分开实现。</p></main></html>".encode()

    def getheader(self, key, default=None):
        return self.headers.get(key, default)

    def read1(self, size):
        chunk, self.body = self.body[:size], self.body[size:]
        return chunk

    def close(self):
        pass


def main():
    with TemporaryDirectory(prefix="python-agent-web-") as directory:
        recorder = UsageRecorder(UsageStore(Path(directory)))
        raw = {"model": "mimo-v2.6-flash", "choices": [{"finish_reason": "stop", "message": {
            "content": "这是一条模拟搜索总结。", "annotations": [{"title": "学习资料", "url": "https://example.com/docs", "summary": "工具机制说明"}]}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                      "prompt_tokens_details": {"cached_tokens": 0}, "web_search_usage": {"tool_usage": 1, "page_usage": 1}}}
        client = NS(chat=NS(completions=NS(create=lambda **kwargs: raw)), close=lambda: None)
        provider = MimoSearchProvider(lambda: client, recorder)
        def connection(*args):
            return NS(sock=None, request=lambda *a, **kw: None, getresponse=FakeResponse, close=lambda: None)
        fetcher = WebFetcher(resolver=lambda *a, **kw: [(2, 1, 6, "", ("93.184.216.34", 443))],
                             connection_factory=connection)
        service = WebService(provider, fetcher)
        try:
            tools = {tool.name: tool for tool in build_tools(service)}
            with recorder.turn():
                print(tools["web_search"].handler(query="Agent 工具学习"))
                print(tools["web_fetch"].handler(url="https://example.com/docs"))
            print(UsageService(recorder.store, recorder).report("turn", True))
            assert recorder.store.read()[0]["estimated_cost"] == "0.01614"
        finally:
            service.close()


if __name__ == "__main__":
    main()
