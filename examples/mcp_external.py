"""Try external MCP services with a simulated model and a temporary workspace."""

import argparse
from importlib.util import find_spec
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from examples._support import FakeModel, tool_response
from python_agent.config import Settings
from python_agent.session import AgentSession


WEATHER = "mcp__ibm_weather__"
LEARN = "mcp__microsoft_learn__"
TIMER_DOC = "https://learn.microsoft.com/en-us/azure/azure-functions/functions-bindings-timer"


def connect(session, name):
    result = session.submit(f"/mcp connect {name}")
    if result.status == "error":
        raise SystemExit(result.reason)
    print(result.text, flush=True)


def tool_result(session, model):
    for message in reversed(model.calls[-1]["messages"]):
        content = message["content"]
        if isinstance(content, list):
            for block in reversed(content):
                if block["type"] == "tool_result":
                    result = block["content"]
                    if result.startswith("Error:"):
                        raise SystemExit(result)
                    path = session.components.context.outputs.persisted_path(result)
                    return json.loads(path.read_text(encoding="utf-8") if path else result)
    raise RuntimeError("Expected an MCP tool result in the conversation.")


def live_examples(root):
    def responses():
        yield tool_response(WEATHER + "geocode_location", {"name": "Hangzhou", "count": 1, "language": "zh"},
                            ident="geocode")
        location = tool_result(session, model)["results"][0]
        assert location["country_code"] == "CN" and location["timezone"] == "Asia/Shanghai"
        yield tool_response(WEATHER + "get_weather_forecast", {
            "latitude": location["latitude"], "longitude": location["longitude"],
            "current_weather": True, "forecast_days": 1,
        }, ident="forecast")
        current = tool_result(session, model)["current_weather"]
        print(f"{location['name']} · {current['time']} · {current['temperature']} °C", flush=True)
        yield "已收到实时接口返回的杭州天气。"
        yield tool_response(LEARN + "microsoft_docs_search", {"query": "Azure Functions Python timer trigger"},
                            ident="search-docs")
        docs = tool_result(session, model)["results"]
        assert docs and "timer" in docs[0]["title"].lower()
        print(f"Microsoft Learn 搜索 · {docs[0]['title']}", flush=True)
        yield tool_response(LEARN + "microsoft_docs_fetch", {"url": TIMER_DOC}, ident="fetch-doc")
        article = tool_result(session, model)
        assert "timer trigger" in json.dumps(article).lower()
        print("Microsoft Learn 正文 · Timer trigger for Azure Functions", flush=True)
        yield tool_response(LEARN + "microsoft_code_sample_search", {
            "query": "Azure Functions timer trigger", "language": "python",
        }, ident="search-samples")
        samples = tool_result(session, model)["results"]
        assert samples and "timer" in json.dumps(samples[0]).lower()
        print(f"Microsoft Learn 代码示例 · 返回 {len(samples)} 条", flush=True)
        yield "已收到 Microsoft Learn 的文档、正文和代码示例。"

    model = FakeModel(responses())
    settings = Settings(workspace=root, model="offline-demo", enable_memory=False)
    with AgentSession(settings, model=model, trace_enabled=True, trace_display=True) as session:
        connect(session, "ibm_weather")
        connect(session, "microsoft_learn")
        weather = session.submit("查找杭州坐标和当前天气。")
        print(weather.text, flush=True)
        assert weather.text == "已收到实时接口返回的杭州天气。"
        assert f"{WEATHER}get_weather_forecast | 完成" in session.submit("/trace").text
        docs = session.submit("查找 Azure Functions 的 Python 定时触发器文档、正文和代码示例。")
        print(docs.text, flush=True)
        assert docs.text == "已收到 Microsoft Learn 的文档、正文和代码示例。"
        assert f"{LEARN}microsoft_docs_search | 完成" in session.submit("/trace").text
        clients = tuple(session.components.mcp.connected.values())
        print(session.submit("/mcp disconnect microsoft_learn").text, flush=True)
    assert all(client.is_closed for client in clients)
    assert not any(name.startswith((WEATHER, LEARN)) for name in session.components.registry.names())


def offline_example(root):
    tool = WEATHER + "interpret_weather_code"
    model = FakeModel([tool_response(tool, {"weather_code": 0}), "已解释天气代码。"])
    settings = Settings(workspace=root, model="offline-demo", enable_memory=False)
    with AgentSession(settings, model=model, trace_enabled=True, trace_display=True) as session:
        print(session.submit("/mcp list").text, flush=True)
        if find_spec("chuk_mcp_open_meteo") is None:
            print("安装天气扩展后可运行离线演示：uv sync --locked --extra mcp-weather --extra dev")
            return
        connect(session, "ibm_weather")
        print(session.submit("解释天气代码 0。").text, flush=True)
        print(tool_result(session, model), flush=True)


def live_public_lookup(root, service):
    if service == "context7":
        calls = [tool_response("mcp__context7__resolve-library-id", {
            "libraryName": "Click", "query": "Python Click option decorators",
        }, ident="resolve"), tool_response("mcp__context7__query-docs", {
            "libraryId": "/pallets/click", "query": "Define a boolean flag with click.option", "language": "Python",
        }, ident="docs")]
    else:
        calls = [tool_response("mcp__amap_maps__maps_geo", {
            "address": "西湖景区", "city": "杭州",
        }, ident="geocode")]
    settings = Settings(workspace=root, model="offline-demo", enable_memory=False,
                        amap_maps_api_key=os.getenv("AMAP_MAPS_API_KEY", "").strip() if service == "amap_maps" else "")
    model = FakeModel([item for call in calls for item in (call, "收到工具结果。")])
    with AgentSession(settings, model=model, trace_enabled=True, trace_display=True) as session:
        connect(session, service)
        for _ in calls:
            session.submit("查询公开数据。")
            print(json.dumps(tool_result(session, model), ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    live = parser.add_mutually_exclusive_group()
    live.add_argument("--live", action="store_true", help="Call the public Open-Meteo and Microsoft Learn services")
    live.add_argument("--live-context7", action="store_true", help="Call Context7 anonymously")
    live.add_argument("--live-amap", action="store_true", help="Use AMAP_MAPS_API_KEY from the current process for one query")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="agent-external-mcp-") as directory:
        root = Path(directory)
        if args.live_context7 or args.live_amap:
            live_public_lookup(root, "context7" if args.live_context7 else "amap_maps")
        else:
            (live_examples if args.live else offline_example)(root)


if __name__ == "__main__":
    main()
