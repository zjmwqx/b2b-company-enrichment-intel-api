"""Normalize requests before opening a socket or a dataset."""
from dataclasses import dataclass
from urllib.parse import urlsplit

from .web import SourceError, corporate_url, domain

LIMIT = 100


@dataclass
class Target:
    url: str = ""
    name: str = ""
    provided: dict = None


def site(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected a company domain or HTTP(S) URL")
    value = value.strip()
    url = corporate_url(value if "://" in value else "https://" + value)
    if urlsplit(url).query:
        raise SourceError("company_urls_must_omit_queries")
    return url


def parse(value):
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError("Actor input must be an object")
    for flag in ("demoMode", "checkDns"):
        if flag in value and type(value[flag]) is not bool:
            raise ValueError(f"{flag} must be a boolean")
    if value.get("demoMode"):
        return True, [], False
    if set(value) - {"domains", "urls", "companies", "providedRecords", "demoMode", "checkDns"}:
        raise ValueError("Unknown input field")
    targets = {}
    count = 0
    aliases = {}
    pending = []
    for key in ("providedRecords", "domains", "urls", "companies"):
        rows = value.get(key, [])
        if not isinstance(rows, list):
            raise ValueError(f"{key} must be an array")
        count += len(rows)
        if count > LIMIT:
            raise ValueError(f"Select at most {LIMIT} inputs per run")
        for row in rows:
            record = row if key == "providedRecords" else None
            name = ""
            if isinstance(row, dict) and key in ("providedRecords", "companies"):
                name = row.get("company_name", row.get("name", ""))
                if not isinstance(name, str):
                    raise ValueError("Company name must be text")
                raw = row.get("url") or row.get("domain")
                if row.get("url") and row.get("domain") and domain(site(row["url"])) != domain(site(row["domain"])):
                    raise ValueError("Domain and URL must identify the same site")
            elif isinstance(row, str) and key != "providedRecords":
                raw = row.strip()
                if key == "companies" and (("." not in raw and "://" not in raw) or
                                           any(ch.isspace() for ch in raw)):
                    name, raw = raw, None
            else:
                raise ValueError(f"Invalid entry in {key}")
            name = " ".join(name.split())
            if len(name) > 200:
                raise ValueError("Company name exceeds 200 characters")
            if not raw:
                if key == "companies" and name:
                    pending.append(name)
                    continue
                raise ValueError(f"{key} requires a domain or URL")
            url = site(raw)
            owner = domain(url)
            if record is not None and owner in targets:
                raise ValueError("Duplicate providedRecords domain")
            targets.setdefault(owner, Target(url, name, record))
            if name:
                aliases.setdefault(name.casefold(), set()).add(owner)
                if not targets[owner].name:
                    targets[owner].name = name
    for name in pending:
        if name.casefold() not in aliases:
            targets.setdefault("name:" + name.casefold(), Target(name=name))
    return not targets, list(targets.values()), value.get("checkDns", False)
