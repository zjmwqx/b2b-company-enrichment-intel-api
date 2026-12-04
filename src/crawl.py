"""Origin-scoped robots policy, redirect checks and serial request scheduling."""
import math
import re
import time
from urllib.parse import quote, unquote, urlsplit

from .web import AGENT, REDIRECTS, SourceError, clean_url, domain, redirect, request


def normalized(value):
    def escape(match):
        char = chr(int(match[0][1:], 16))
        if char.isascii() and (char.isalnum() or char in "-._~"):
            return char
        return match[0].upper()
    return re.sub(r"%[0-9a-fA-F]{2}", escape, quote(value, safe="/%?=&;,$*:@!'+()~-._"))


def matches(pattern, path):
    """Prefix/glob matching without user-controlled regular expressions."""
    anchored = pattern.endswith("$")
    pieces = pattern.removesuffix("$").split("*")
    if len(pieces) == 1:
        return path == pieces[0] if anchored else path.startswith(pieces[0])
    if not path.startswith(pieces[0]):
        return False
    pos = len(pieces[0])
    end = len(path)
    if anchored:
        if not path.endswith(pieces[-1]):
            return False
        end -= len(pieces[-1])
        if end < pos:
            return False
    for piece in pieces[1:-1] if anchored else pieces[1:]:
        start = path.find(piece, pos, end)
        if start == -1:
            return False
        pos = start + len(piece)
    return True


class Policy:
    def __init__(self, body=""):
        groups = []
        agents, entries = [], []
        for line in body.lstrip("\ufeff").splitlines():
            key, sep, value = line.split("#", 1)[0].partition(":")
            if not sep:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if entries:
                    groups.append((agents, entries))
                    agents, entries = [], []
                agents.append(value.lower())
            elif agents:
                entries.append((key, value))
        groups.append((agents, entries))
        exact = any(AGENT.lower() in names for names, _ in groups)
        wanted = AGENT.lower() if exact else "*"
        self.rules = []
        self.delay = 1.0
        for names, directives in groups:
            if wanted not in names:
                continue
            for key, value in directives:
                if key in {"allow", "disallow"} and value:
                    self.rules.append((normalized(value), key == "allow"))
                if key == "crawl-delay":
                    try:
                        delay = float(value)
                        if math.isfinite(delay):
                            self.delay = max(self.delay, delay)
                    except ValueError:
                        pass

    def allows(self, url):
        parts = urlsplit(url)
        path = normalized(parts.path + ("?" + parts.query if parts.query else ""))
        return max(((len(pattern.rstrip("$").replace("*", "")), allow)
                    for pattern, allow in self.rules if matches(pattern, path)), default=(0, True))[1]


def public_path(url):
    parts = urlsplit(url)
    return not re.search(r"(?:^|/)(?:login|log-in|signin|sign-in|signup|sign-up|auth|oauth|sso|"
                         r"account|admin|private|wp-admin|logout|checkout|\.\w+)(?:[/.;_-]|$)",
                         unquote(parts.path).lower())


class Crawler:
    def __init__(self, transport=request, clock=time.monotonic, sleep=time.sleep):
        self.transport, self.clock, self.sleep = transport, clock, sleep
        self.policies = {}
        self.last = {}
        self.paused = set()

    def _get(self, url, delay):
        owner = domain(url)
        if owner in self.paused or delay > 10:
            raise SourceError("origin_deferred")
        if owner in self.last:
            self.sleep(max(0, self.last[owner] + delay - self.clock()))
        self.last[owner] = self.clock()
        response = self.transport(url)
        if response.status in {429, 503}:
            self.paused.add(owner)
            raise SourceError("origin_deferred")
        return response

    def _policy(self, origin):
        if origin not in self.policies:
            url = origin + "/robots.txt"
            for _ in range(4):
                response = self._get(url, 1)
                if response.status in REDIRECTS:
                    url = redirect(url, response.headers.get("location"), domain(origin))
                    if urlsplit(url).path != "/robots.txt" or urlsplit(url).query:
                        raise SourceError("robots_redirect_outside_policy_file")
                    continue
                if response.status in {404, 410}:
                    policy = Policy()
                elif response.status == 200 and not response.body.lstrip().startswith(b"<"):
                    policy = Policy(response.body.decode("utf-8", "replace"))
                else:
                    raise SourceError("robots_unavailable")
                self.policies[origin] = policy
                break
            else:
                raise SourceError("robots_redirect_limit")
        return self.policies[origin]

    def fetch(self, url, *, metadata=False):
        url = clean_url(url)
        owner = domain(url)
        for _ in range(5):
            parts = urlsplit(url)
            if not public_path(url) or (parts.query and not metadata):
                raise SourceError("restricted_path")
            policy = self._policy(f"{parts.scheme}://{parts.netloc}")
            if not policy.allows(url):
                raise SourceError("robots_disallowed")
            response = self._get(url, policy.delay)
            if response.status in REDIRECTS:
                url = redirect(url, response.headers.get("location"), owner)
                continue
            if response.status != 200:
                raise SourceError(f"http_{response.status}")
            return response
        raise SourceError("redirect_limit")
