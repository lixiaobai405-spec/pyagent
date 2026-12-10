"""公开网页地址校验；解析全部地址并固定连接IP，避免检查后重新解析。"""

from dataclasses import dataclass
import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit


@dataclass(frozen=True)
class PublicTarget:
    url: str
    scheme: str
    host: str
    port: int
    ip: str
    path: str


def is_public_ip(address):
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        return is_public_ip(str(ip.ipv4_mapped))
    if isinstance(ip, ipaddress.IPv6Address) and any(ip in network for network in (
        ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"),
        ipaddress.ip_network("2002::/16"), ipaddress.ip_network("2001::/32"))):
        return False  # 转换/隧道地址可能映射到私网，不作为公开网页目标。
    return ip.is_global and not ip.is_multicast and not ip.is_unspecified


def public_target(url, resolver=None):
    if not isinstance(url, str) or not url or len(url) > 4096 or any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise ValueError("URL 无效或包含控制字符")
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("只允许公开 HTTP/HTTPS 网页")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("网页 URL 不允许携带凭据")
    host = parsed.hostname.encode("idna").decode("ascii").lower()
    if host.rstrip(".") == "localhost" or host.rstrip(".").endswith((".localhost", ".local", ".internal")):
        raise ValueError("不允许访问本机或内网主机")
    port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    if port != (443 if parsed.scheme == "https" else 80):
        raise ValueError("只允许 HTTP 80 / HTTPS 443 端口")
    addresses = (resolver or socket.getaddrinfo)(host, port, type=socket.SOCK_STREAM)
    if not addresses or any(not is_public_ip(item[4][0]) for item in addresses):
        raise ValueError("目标包含非公网地址，已阻止访问")
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    canonical = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))
    return PublicTarget(canonical, parsed.scheme, host, port, addresses[0][4][0], path)
