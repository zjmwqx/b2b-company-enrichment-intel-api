"""Canonical records, provenance and run-level coverage."""
import hashlib
import json
from collections import Counter
from urllib.parse import urlsplit

from .extract import ATS, PAGES, TECH, classify_link, contact, platform, tidy
from .web import clean_url, domain

SCALARS = ("company_name", "tagline", "description", *PAGES)
LISTS = ("tech_stack", "industry_hints", "hiring_signals")


def blank(owner):
    return {"domain": owner, **dict.fromkeys(SCALARS), "homepage_url": None, "dns": None,
            **{k: [] for k in LISTS}, "emails": [], "phones": [], "social_links": {},
            "provenance": {}, "synthetic": False}


def evidence(row, field, source):
    sources = row["provenance"].setdefault(field, [])
    if source not in sources:
        sources.append(source)


def add(row, facts, source):
    for key in ("company_name", "tagline", "description"):
        if facts[key] and not row[key]:
            row[key] = facts[key]
            evidence(row, key, source)
    for key, values in facts["pages"].items():
        if not row[key]:
            row[key] = min(values, key=lambda u: (domain(u) != row["domain"], len(u), u))
            evidence(row, key, source)
    for key in LISTS:
        for v in facts[key]:
            row[key].append(v)
            evidence(row, f"{key}.{v}", source)
    for k, urls in facts["social_links"].items():
        row["social_links"].setdefault(k, []).extend(urls)
        evidence(row, "social_links." + k, source)
    for address, kind in facts["emails"].items():
        row["emails"].append({"email": address, "type": kind, "source": source})
    for number in facts["phones"]:
        row["phones"].append({"number": number, "source": source})


def finish(row):
    for key in LISTS:
        row[key] = sorted(set(row[key]))
    for key in ("social_links", "provenance"):
        row[key] = {k: sorted(set(v)) for k, v in sorted(row[key].items())}
    for key, field in (("emails", "email"), ("phones", "number")):
        entries = {(r[field], r["source"]): r for r in row[key]}
        row[key] = [entries[k] for k in sorted(entries)]
    if not row["company_name"]:
        row["company_name"] = row["domain"]
        evidence(row, "company_name", "domain_fallback")
    row.pop("record_hash", None)
    raw = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    if len(raw) > 5_000_000:
        raise ValueError("record_exceeds_delivery_limit")
    row["record_hash"] = hashlib.sha256(raw).hexdigest()
    return row


def strings(obj, key):
    v = obj.get(key, [])
    if not isinstance(v, list) or len(v) > 100 or not all(isinstance(x, str) and 0 < len(x) <= 2048 for x in v):
        raise ValueError(f"{key} must be an array of up to 100 strings")
    return v


def provided(target):
    data = target.provided
    owner = domain(target.url)
    row = blank(owner)
    source = "providedRecords"
    row["homepage_url"] = urlsplit(target.url)._replace(path="/", query="", fragment="").geturl()
    evidence(row, "domain", source)
    evidence(row, "homepage_url", source)
    for field in ("company_name", "tagline", "description"):
        val = data.get(field, target.name if field == "company_name" else "")
        if not isinstance(val, str):
            raise ValueError(f"{field} must be text")
        if tidy(val):
            row[field] = tidy(val, 1500 if field == "description" else 500)
            evidence(row, field, source)
    for key in PAGES:
        if data.get(key):
            url = clean_url(data[key])
            found, ats = classify_link(url, "", owner)
            if domain(url) == owner or found == key:
                row[key] = url.split("?")[0]
                evidence(row, key, source)
                if ats:
                    row["hiring_signals"].append(ats)
                    evidence(row, "hiring_signals." + ats, source)
    for key in LISTS:
        for v in strings(data, key):
            v = tidy(v, 100)
            if v and (key != "tech_stack" or v in TECH) and (key != "hiring_signals" or v in ATS):
                row[key].append(v)
                evidence(row, key + "." + v, source)
    for value in strings(data, "social_links"):
        url = clean_url(value).split("?")[0]
        name = platform(domain(url), urlsplit(url).path)
        if name:
            row["social_links"].setdefault(name, []).append(url)
            evidence(row, "social_links." + name, source)
    for email in strings(data, "emails"):
        email = email.strip().lower()
        kind = contact(email, owner, named=False)
        if kind:
            row["emails"].append({"email": email, "type": kind, "source": source})
    if not any(row[k] for k in (*SCALARS, *LISTS, "social_links", "emails")):
        raise ValueError("providedRecords requires at least one usable company fact")
    return finish(row)


def summary(rows, demo, failures, skipped=0):
    def counts(key):
        return dict(sorted(Counter(x for row in rows for x in row[key]).items()))
    return {"demo": demo, "total_companies": len(rows), "datasetItems": 0 if demo else len(rows),
            "tech_stack_counts": counts("tech_stack"), "hiring_signal_counts": counts("hiring_signals"),
            "contact_coverage": {"companies_with_email": sum(bool(r["emails"]) for r in rows),
                                 "companies_with_phone": sum(bool(r["phones"]) for r in rows),
                                 "companies_with_role_email": sum(any(e["type"] == "role_email" for e in r["emails"])
                                                                  for r in rows)},
            "failures": failures, "skipped_by_budget": skipped}
