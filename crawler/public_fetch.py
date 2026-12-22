"""Bounded HTTP fetching for public website evidence."""
import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urljoin, urlsplit


def public_destination(url):
    if any(ord(char) < 33 or char == "\\" for char in url):
        raise ValueError("Enter a valid public HTTP(S) URL.")
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None:
        raise ValueError("Enter a public HTTP(S) URL without credentials.")
    port = 443 if parsed.scheme == "https" else 80
    if parsed.port not in (None, port):
        raise ValueError("Use the standard port for the website's protocol.")
    host = parsed.hostname.encode("idna").decode("ascii")
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for entry in addresses:
        ip = ipaddress.ip_address(entry[4][0])
        if not ip.is_global or ip.is_multicast or getattr(ip, "ipv4_mapped", None):
            raise ValueError("Website addresses must resolve to public IPs.")
    return parsed, host, port, addresses[0][4][0]


def fetch_public_text(url, *, timeout=10, max_bytes=200_000):
    for _ in range(5):
        parsed, host, port, address = public_destination(url)
        connection = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            connection.sock = socket.create_connection((address, port), timeout=timeout)
            if parsed.scheme == "https":
                connection.sock = ssl.create_default_context().wrap_socket(connection.sock, server_hostname=host)
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            connection.request("GET", path, headers={"User-Agent": "AEO Radar Website Audit", "Accept": "text/html,text/plain"})
            with connection.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
                    url = urljoin(url, response.getheader("Location"))
                    continue
                if response.status != 200:
                    raise ValueError(f"Website returned HTTP {response.status}.")
                charset = response.headers.get_content_charset() or "utf-8"
                return response.read(max_bytes).decode(charset, errors="replace")
        finally:
            connection.close()
    raise ValueError("Website redirected too many times.")
