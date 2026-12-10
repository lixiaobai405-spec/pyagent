from email.message import Message
from types import SimpleNamespace as NS
import socket
import threading

import pytest

from python_agent.mechanisms.web.security import public_target
from python_agent.mechanisms.web.fetcher import WebFetcher, PinnedConnection
from python_agent.mechanisms.web.extraction import extract_html


def resolve(host, port, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


class Reply:
    def __init__(self, body=b"", mime="text/html; charset=utf-8", status=200, headers=None):
        self.body, self.status, self.closed = body, status, False
        self.headers = Message()
        self.headers["Content-Type"] = mime
        for key, val in (headers or {}).items():
            self.headers[key] = val

    def getheader(self, key, default=None):
        return self.headers.get(key, default)

    def read1(self, size):
        chunk, self.body = self.body[:size], self.body[size:]
        return chunk

    def close(self):
        self.closed = True


class Connection:
    def __init__(self, reply):
        self.reply, self.sock, self.closed, self.request_args = reply, None, False, None

    def request(self, *args, **kwargs):
        self.request_args = (args, kwargs)

    def getresponse(self):
        return self.reply

    def close(self):
        self.closed = True


def test_fetch_html_and_headers_no_model_credentials():
    reply = Reply('<html><title>标题</title><script>evil()</script><nav>菜单</nav><main><h1>内容</h1><p>正文 &amp; 示例</p></main></html>'.encode())
    connection = Connection(reply)
    seen = []
    def factory(target, timeout):
        seen.append(target)
        return connection
    result = WebFetcher(resolver=resolve, connection_factory=factory).fetch("https://example.com/doc#part")
    assert result.title == "标题" and result.text == "内容\n正文 & 示例"
    assert result.url == "https://example.com/doc"
    assert seen[0].ip == "93.184.216.34"
    headers = connection.request_args[1]["headers"]
    assert not {"Authorization", "Cookie", "api-key", "x-api-key"} & headers.keys()
    assert connection.closed and reply.closed


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com", "http://localhost/",
    "https://a.local/", "https://user:pass@example.com/", "http://example.com:8080/",
    "https://example.com\r\nX-Header:secret", "https://example.com:0/"])
def test_reject_unsafe_url_before_connection(url):
    with pytest.raises(ValueError):
        public_target(url, resolve)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "192.168.1.1", "169.254.169.254",
    "::1", "fe80::1", "::ffff:127.0.0.1", "0.0.0.0", "224.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::"])
def test_reject_nonpublic_dns_results(address):
    def resolver(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))]
    with pytest.raises(ValueError, match="非公网"):
        public_target("https://example.com/", resolver)


def test_redirect_target_revalidated_and_connections_closed():
    connection = Connection(Reply(status=302, headers={"Location": "http://localhost/private"}))
    fetcher = WebFetcher(resolver=resolve, connection_factory=lambda *_: connection)
    with pytest.raises(ValueError, match="本机"):
        fetcher.fetch("https://example.com/")
    assert connection.closed


def test_redirect_chain_limit():
    connections = []
    def factory(*args):
        result = Connection(Reply(status=302, headers={"Location": "/again"}))
        connections.append(result)
        return result
    with pytest.raises(ValueError, match="重定向"):
        WebFetcher(resolver=resolve, connection_factory=factory, max_redirects=2).fetch("https://example.com/")
    assert len(connections) == 3 and all(c.closed for c in connections)


def test_body_byte_limit_and_text_truncation():
    def factory(*args):
        return Connection(Reply(b"x" * 2000, mime="text/plain"))
    result = WebFetcher(resolver=resolve, connection_factory=factory, max_bytes=500).fetch("https://example.com", 100)
    assert result.truncated and result.text == "x" * 100


@pytest.mark.parametrize("mime,headers", [("application/pdf", {}), ("image/png", {}),
    ("text/html", {"Content-Encoding": "gzip"})])
def test_reject_unsupported_response(mime, headers):
    conn = Connection(Reply(mime=mime, headers=headers))
    with pytest.raises(ValueError):
        WebFetcher(resolver=resolve, connection_factory=lambda *_: conn).fetch("https://example.com/")
    assert conn.closed


def test_tls_connection_uses_pinned_ip_and_original_hostname(monkeypatch):
    calls = []
    sock = object()
    monkeypatch.setattr("python_agent.mechanisms.web.fetcher.socket.create_connection",
                        lambda address, timeout: calls.append(address) or sock)
    monkeypatch.setattr("python_agent.mechanisms.web.fetcher.ssl.create_default_context",
                        lambda: NS(wrap_socket=lambda raw, server_hostname: calls.append((raw, server_hostname)) or sock))
    connection = PinnedConnection(public_target("https://example.com/", resolve), 3)
    connection.connect()
    assert calls == [(('93.184.216.34', 443)), (sock, 'example.com')]


def test_html_nested_ignored_content():
    title, text = extract_html("<title>Example</title><nav>hidden<nav>also hidden</nav>hidden</nav><p>read me</p>")
    assert title == "Example" and text == "read me"


def test_watchdog_interrupts_slow_response_headers():
    interrupted = threading.Event()
    connection = Connection(Reply(b"body", mime="text/plain"))
    connection.sock = NS(shutdown=lambda _: interrupted.set())
    def headers():
        assert interrupted.wait(1), "response header read was not interrupted"
        return connection.reply
    connection.getresponse = headers
    with pytest.raises(TimeoutError):
        WebFetcher(timeout=0.02, resolver=resolve, connection_factory=lambda *_: connection).fetch("https://example.com/")
    assert connection.closed


def test_watchdog_keeps_original_socket_for_close_delimited_response():
    interrupted = threading.Event()
    connection = Connection(Reply(mime="text/plain"))
    connection.sock = NS(shutdown=lambda _: interrupted.set())
    def getresponse():
        connection.sock = None
        return connection.reply
    def slow_read(size):
        assert interrupted.wait(1), "closed connection lost its original socket"
        return b""
    connection.getresponse, connection.reply.read1 = getresponse, slow_read
    with pytest.raises(TimeoutError):
        WebFetcher(timeout=0.02, resolver=resolve, connection_factory=lambda *_: connection).fetch("https://example.com/")
    assert connection.closed
