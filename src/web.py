"""Public-company URL policy and a cookie-free, DNS-pinned HTTP transport."""
import http.client
import ipaddress
import re
import socket
import ssl
import time
from dataclasses import dataclass
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

AGENT = "CompanyEnrichmentBot"
USER_AGENT = AGENT + "/1.0 (public corporate metadata)"
PAGE_LIMIT = 1024 * 1024
HTML_LIMIT = 3 * PAGE_LIMIT
REDIRECTS = {301, 302, 303, 307, 308}
SOCIAL_HOSTS = ("linkedin.com", "twitter.com", "x.com", "facebook.com", "github.com",
                "youtube.com", "youtu.be", "discord.com", "discord.gg", "instagram.com")
PRIVATE_SUFFIXES = ("localhost", "local", "internal", "intranet", "lan", "home.arpa",
                    "localdomain", "onion", "arpa")


class SourceError(ValueError):
    """Expected source or policy failure, safe to expose without raw response data."""


def below(host, parent):
    return host == parent or host.endswith("." + parent)


def clean_url(value):
    if not isinstance(value, str) or len(value) > 2048 or re.search(r"[\x00-\x20\x7f\\]", value):
        raise SourceError("invalid_url")
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        port = parts.port
    except (UnicodeError, ValueError):
        raise SourceError("invalid_url") from None
    if (parts.scheme not in {"http", "https"} or parts.username is not None or
            port not in (None, 443 if parts.scheme == "https" else 80) or
            "." not in host or len(host) > 253 or any(below(host, s) for s in PRIVATE_SUFFIXES) or
            not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) for x in host.split(".")) or
            not re.search("[a-z]", host.rsplit(".", 1)[1]) or re.fullmatch(r"(?:0x[\da-f]+|\d+)(?:\.(?:0x[\da-f]+|\d+))*", host)):
        raise SourceError("non_public_company_url")
    path = parts.path or "/"
    if (re.search(r"%(?:2f|5c|25|0[\da-f]|1[\da-f]|7f)", path, re.I) or
            {"..", "."}.intersection(unquote(path).split("/"))):
        raise SourceError("unsafe_path")
    return urlunsplit((parts.scheme, host, quote(path, safe="/%:@!$&'()*+,;=-._~"),
                       quote(parts.query, safe="=&%/:?+,;@-._~"), ""))


def domain(url):
    return urlsplit(url).hostname.removeprefix("www.")


def corporate_url(value):
    url = clean_url(value)
    if any(below(domain(url), h) for h in SOCIAL_HOSTS):
        raise SourceError("social_platform_is_not_a_company_site")
    return url


def public_address(address):
    ip = ipaddress.ip_address(address)
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        return False
    # Exclude transition, protocol-assignment and documentation space even on
    # Python versions with older IANA tables. These are policy ranges, never endpoints.
    if ip.version == 6:
        return (ip in ipaddress.IPv6Network("2000::/3") and
                not any(ip in network for network in SPECIAL_V6))
    return not any(ip in network for network in SPECIAL_V4)


SPECIAL_V6 = tuple(ipaddress.IPv6Network(n) for n in
                   ("2001::/23", "2001:db8::/32", "2002::/16", "3fff::/20"))
# Azure's platform VIP is routable inside guests despite its global classification.
SPECIAL_V4 = tuple(ipaddress.IPv4Network(n) for n in ("192.0.0.0/24", "192.88.99.0/24", "168.63.129.16/32"))


def connect_public(host, port, timeout):
    answers = socket.getaddrinfo(host + ".", port, type=socket.SOCK_STREAM)
    if not answers or any(not public_address(a[4][0]) for a in answers):
        raise SourceError("non_public_dns_answer")
    deadline = time.monotonic() + timeout
    for family, socktype, proto, _, sockaddr in answers:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        sock = socket.socket(family, socktype, proto)
        try:
            sock.settimeout(left)
            sock.connect(sockaddr)
            return sock
        except OSError:
            sock.close()
    raise SourceError("connection_failed")


@dataclass
class Response:
    url: str
    status: int
    headers: dict
    body: bytes
    truncated: bool = False

    def text(self):
        match = re.search(r"charset=[\"']?([\w.-]+)", self.headers.get("content-type", ""), re.I)
        try:
            return self.body.decode(match[1] if match else "utf-8", "replace")
        except LookupError:
            return self.body.decode("utf-8", "replace")


def request(url):
    parts = urlsplit(clean_url(url))
    host = parts.hostname
    tls = parts.scheme == "https"
    conn = http.client.HTTPConnection(host, 443 if tls else 80, timeout=8)
    try:
        conn.sock = connect_public(host, conn.port, 8)
        if tls:
            conn.sock = ssl.create_default_context().wrap_socket(conn.sock, server_hostname=host)
        conn.request("GET", parts.path + ("?" + parts.query if parts.query else ""),
                     headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity", "Connection": "close"})
        response = conn.getresponse()
        headers = {k.lower(): v for k, v in response.getheaders()}
        body = bytearray()
        truncated = False
        if response.status == 200:
            if headers.get("content-encoding", "identity").lower() != "identity":
                raise SourceError("unsupported_content_encoding")
            html = (parts.path != "/robots.txt" and headers.get("content-type", "").lower().split(";")[0]
                    in {"text/html", "application/xhtml+xml"})
            limit = HTML_LIMIT if html else PAGE_LIMIT
            deadline = time.monotonic() + 12
            while len(body) <= limit:
                chunk = response.read1(min(65536, limit + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
                if time.monotonic() > deadline:
                    raise SourceError("body_timeout")
            if len(body) > limit:
                if not html:
                    raise SourceError("body_too_large")
                truncated = True
                # Drop the incomplete trailing token before parsing a large page prefix.
                del body[body.rfind(b">", 0, limit) + 1:]
        return Response(url, response.status, headers, bytes(body), truncated)
    except (OSError, http.client.HTTPException) as exc:
        raise SourceError("http_transport_failed") from exc
    finally:
        conn.close()


def redirect(url, location, owner):
    if not location:
        raise SourceError("redirect_missing_location")
    target = clean_url(urljoin(url, location))
    if domain(target) != owner or (url.startswith("https:") and target.startswith("http:")):
        raise SourceError("redirect_outside_company_or_tls_downgrade")
    return target
