"""Opt-in DNS observations. Null and unknown are distinct from a negative answer."""
import re
import ipaddress
import sys

from .web import below

PROVIDERS = {
    "Google Workspace": ("google.com", "googlemail.com"),
    "Microsoft 365": ("protection.outlook.com",),
    "Proton": ("protonmail.ch",),
    "Fastmail": ("messagingengine.com",),
}


def query(name, kind):
    import dns.exception
    import dns.resolver
    try:
        options = {"lifetime": 4, "search": False}
        try:
            answers = dns.resolver.resolve(name + ".", kind, **options)
        except ValueError:
            if sys.platform != "win32":
                raise
            # Some Windows adapters return standalone separators among server addresses.
            # Keep only numeric servers from the OS, never introduce a public fallback.
            import dns.win32util
            servers = []
            for value in dns.win32util.get_dns_info().nameservers:
                try:
                    servers.append(str(ipaddress.ip_address(value)))
                except ValueError:
                    continue
            if not servers:
                return None
            resolver = dns.resolver.Resolver(configure=False)
            resolver.nameservers = servers
            answers = resolver.resolve(name + ".", kind, **options)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []
    except (dns.exception.DNSException, OSError, ValueError, NotImplementedError):
        return None
    if kind == "MX":
        return [str(rr.exchange) for rr in answers]
    return [b"".join(rr.strings).decode("ascii", "replace") for rr in answers]


def observe(domain, lookup=query):
    mx = lookup(domain, "MX")
    txt = lookup(domain, "TXT")
    policy = lookup("_dmarc." + domain, "TXT")
    hosts = sorted({v.rstrip(".").lower() for v in mx or [] if v.rstrip(".")})
    accepts = None if mx is None else bool(hosts) and "." not in mx
    providers = sorted({next((p for p, suffixes in PROVIDERS.items() if any(below(h, s) for s in suffixes)),
                             "Custom") for h in hosts})
    spf = None if txt is None else any(re.match(r"^v=spf1(?:\s|$)", s, re.I) for s in txt)
    dmarc = None if policy is None else any(re.match(r"^v=DMARC1\s*;", s, re.I) for s in policy)
    score = None if None in (accepts, spf, dmarc) else (50 + 25 * spf + 25 * dmarc if accepts else 0)
    return {"mx_hosts": hosts if mx is not None else None, "mx_provider": ", ".join(providers) or None,
            "accepts_mail": accepts, "spf_present": spf, "dmarc_present": dmarc,
            "email_readiness_score": score}
