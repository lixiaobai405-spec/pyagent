"""固定已验证IP的公开网页获取；不使用代理、Cookie、模型密钥或浏览器。"""

import http.client
import socket
import ssl
import time
import threading
from urllib.parse import urljoin

from .security import public_target
from .extraction import extract_html
from .models import FetchResult

ALLOWED_TYPES = {"text/html", "application/xhtml+xml", "text/plain", "text/markdown"}
REDIRECTS = {301, 302, 303, 307, 308}


class PinnedConnection(http.client.HTTPConnection):
    def __init__(self, target, timeout):
        super().__init__(target.host, target.port, timeout=timeout)
        self.target = target

    def connect(self):
        self.sock = socket.create_connection((self.target.ip, self.target.port), self.timeout)
        if self.target.scheme == "https":
            self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=self.target.host)


class WebFetcher:
    def __init__(self, timeout=30, max_bytes=1000000, max_redirects=3, resolver=None, connection_factory=None):
        self.timeout, self.max_bytes, self.max_redirects = timeout, max_bytes, max_redirects
        self.resolver, self.connection_factory = resolver, connection_factory or PinnedConnection

    def fetch(self, url, max_chars=12000):
        if not isinstance(max_chars, int) or isinstance(max_chars, bool) or not 100 <= max_chars <= 20000:
            raise ValueError("max_chars 必须是 100 到 20000 的整数")
        deadline = time.monotonic() + self.timeout
        for hop in range(self.max_redirects + 1):
            target = public_target(url, self.resolver)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("网页获取超时")
            connection = self.connection_factory(target, remaining)
            response = None
            held_socket = [None]
            timed_out = threading.Event()
            def abort(active=connection, held=held_socket, expired=timed_out):
                expired.set()
                # HTTPConnection 在 close-delimited 响应中可能清空 sock，
                # 但 HTTPResponse 的 makefile 仍持有它，因此保留引用并 shutdown。
                sock = held[0] if held[0] is not None else active.sock
                if sock is not None:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
            watchdog = threading.Timer(remaining, abort)
            watchdog.daemon = True
            watchdog.start()
            try:
                connection.request("GET", target.path, headers={
                    "User-Agent": "PythonAgent/0.2 (+public-web-fetch)",
                    "Accept": "text/html,text/plain,text/markdown;q=0.9",
                    "Accept-Encoding": "identity"})
                held_socket[0] = connection.sock
                response = connection.getresponse()
                if response.status in REDIRECTS:
                    if hop == self.max_redirects:
                        raise ValueError("网页重定向次数超限")
                    location = response.getheader("Location")
                    if not location:
                        raise ValueError("重定向缺少 Location")
                    url = urljoin(target.url, location)
                    continue
                if response.status != 200:
                    raise ValueError(f"网页返回 HTTP {response.status}")
                mime = response.headers.get_content_type()
                if mime not in ALLOWED_TYPES:
                    raise ValueError("暂只支持 HTML 和纯文本网页，不支持 PDF/图片/二进制文件")
                if response.getheader("Content-Encoding", "identity").lower() not in {"", "identity"}:
                    raise ValueError("服务端返回压缩内容，初版不支持解压")
                chunks, size = [], 0
                while size <= self.max_bytes:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or timed_out.is_set():
                        raise TimeoutError("网页读取超时")
                    if connection.sock is not None:
                        connection.sock.settimeout(remaining)
                    chunk = response.read1(min(65536, self.max_bytes + 1 - size))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                raw = b"".join(chunks)
                truncated = len(raw) > self.max_bytes
                raw = raw[:self.max_bytes]
                encoding = response.headers.get_content_charset() or "utf-8"
                try:
                    text = raw.decode(encoding, errors="replace")
                except LookupError:
                    text = raw.decode("utf-8", errors="replace")
                title, body = extract_html(text) if mime in {"text/html", "application/xhtml+xml"} else ("", text)
                if timed_out.is_set() or time.monotonic() >= deadline:
                    raise TimeoutError("网页获取超时")
                return FetchResult(target.url, title, body[:max_chars], mime, truncated or len(body) > max_chars)
            finally:
                watchdog.cancel()
                if response is not None:
                    response.close()
                connection.close()
        raise ValueError("网页重定向次数超限")
