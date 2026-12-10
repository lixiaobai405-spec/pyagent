"""Tavily 独立搜索；固定官方接口，不需要聊天模型或 MiMo 凭据。"""

import http.client
import json
from urllib.parse import urlsplit

from ..models import SearchResult, SearchSource


class TavilyClient:
    """每次请求独立连接、finally关闭；不跟随重定向、不自动重试。"""
    def __init__(self, api_key, timeout=30, connection_factory=None):
        if not api_key or api_key.lower() in {"your-api-key", "tvly-your-api-key"}:
            raise ValueError("请在本地配置 TAVILY_API_KEY")
        self._api_key, self.timeout = api_key, timeout
        self.connection_factory = connection_factory or http.client.HTTPSConnection

    def search(self, params):
        connection = self.connection_factory("api.tavily.com", timeout=self.timeout)
        response = None
        try:
            connection.request("POST", "/search", body=json.dumps(params, ensure_ascii=False).encode("utf-8"),
                headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json",
                         "Accept": "application/json", "Accept-Encoding": "identity"})
            response = connection.getresponse()
            if response.status != 200:
                raise RuntimeError(f"Tavily HTTP {response.status}")
            raw = response.read(1000001)
            if len(raw) > 1000000:
                raise ValueError("Tavily 响应大小超过限制")
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Tavily 响应不是 JSON 对象")
            return payload
        finally:
            if response is not None:
                response.close()
            connection.close()


class TavilySearchProvider:
    def __init__(self, client_factory, recorder, depth="basic", usd_per_credit=None):
        self.client_factory, self.recorder = client_factory, recorder
        self.depth, self.usd_per_credit = depth, usd_per_credit

    def search(self, query, max_results):
        client = self.client_factory()
        params = {"query": query, "max_results": max_results, "topic": "general", "search_depth": self.depth,
                  "include_answer": False, "include_raw_content": False, "include_images": False,
                  "auto_parameters": False, "include_usage": True}
        with self.recorder.scope(purpose="web_search"):
            raw = self.recorder.service_request(lambda: client.search(params), "tavily", usd_per_credit=self.usd_per_credit)
        results = raw.get("results")
        if not isinstance(results, list):
            raise ValueError("Tavily 响应缺少结果列表")
        sources, seen = [], set()
        for item in results:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            if not isinstance(url, str) or len(url) > 4096 or any(ord(c) <= 32 for c in url):
                continue
            try:
                parsed = urlsplit(url)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
                    continue
            except ValueError:
                continue
            if url in seen:
                continue
            seen.add(url)
            date = item.get("published_date")
            sources.append(SearchSource(str(item.get("title") or "")[:500], url,
                str(item.get("content") or "")[:2000], date[:100] if isinstance(date, str) else None))
        return SearchResult("tavily", query, "", sources[:max_results], len(sources) > max_results,
                            "没有返回可用来源。" if not sources else "")

    def close(self):
        # TavilyClient不持有跨请求连接，每个HTTP连接已在请求结束时关闭。
        pass
