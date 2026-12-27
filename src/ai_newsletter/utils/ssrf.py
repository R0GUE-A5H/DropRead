"""Fail closed on ambiguous DNS. Pin the connection while preserving TLS identity."""

import ipaddress
import socket
from urllib.parse import urlsplit

import urllib3

LIMIT = 2_000_000


def resolve(url):
    parsed = urlsplit(url)
    host = parsed.hostname
    if (
        parsed.scheme not in ("https", "http")
        or not host
        or parsed.username is not None
        or parsed.port not in (None, 443 if parsed.scheme == "https" else 80)
        or not host.isascii()
        or "%" in host
        or "\\" in url
        or any(ord(ch) <= 32 for ch in url)
    ):
        raise ValueError("Invalid URL")
    ips = [
        ipaddress.ip_address(r[4][0])
        for r in socket.getaddrinfo(host, parsed.port, 0, socket.SOCK_STREAM)
    ]
    if not ips or any(
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or getattr(ip, "ipv4_mapped", None)
        for ip in ips
    ):
        raise ValueError("Unsafe address")
    return parsed, str(ips[0])


def is_safe_url(url):
    try:
        resolve(url)
        return True
    except (ValueError, OSError, UnicodeError):
        return False


def fetch_html(url, timeout):
    parsed, ip = resolve(url)
    host = parsed.hostname
    if parsed.scheme == "https":
        pool = urllib3.HTTPSConnectionPool(
            ip, server_hostname=host, assert_hostname=host, cert_reqs="CERT_REQUIRED"
        )
    else:
        pool = urllib3.HTTPConnectionPool(ip)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    with (
        pool,
        pool.urlopen(
            "GET",
            path,
            headers={
                "Host": parsed.netloc,
                "User-Agent": "DropRead/1.0",
                "Accept-Encoding": "identity",
            },
            preload_content=False,
            redirect=False,
            retries=False,
            timeout=urllib3.Timeout(total=timeout, read=5),
        ) as response,
    ):
        if (
            response.status != 200
            or response.headers.get("Content-Encoding", "identity") != "identity"
            or response.headers.get("Content-Type", "").split(";")[0].lower()
            not in ("text/html", "application/xhtml+xml")
        ):
            raise ValueError("Unsupported response")
        body = response.read(LIMIT + 1, decode_content=False)
        if len(body) > LIMIT:
            raise ValueError("Response too large")
        return body
