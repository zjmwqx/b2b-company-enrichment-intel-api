"""Resolve a name, read an official site and assemble its evidence."""
import json
import re
from urllib.parse import urlencode, urlsplit

from .dns_signals import observe
from .extract import classify_link, extract
from .records import add, blank, evidence, finish, provided
from .settings import site
from .web import SourceError, domain

def resolve(name, crawler):
    params = {"search": name, "filter": "type:company", "per_page": 25,
              "select": "id,display_name,display_name_alternatives,homepage_url"}
    url = "https://api.openalex.org/institutions?" + urlencode(params)
    response = crawler.fetch(url, metadata=True)
    try:
        body = json.loads(response.body)
    except (ValueError, RecursionError):
        raise SourceError("directory_invalid_response") from None
    if not isinstance(body, dict) or not isinstance(body.get("results"), list):
        raise SourceError("directory_unavailable")
    key = " ".join(name.casefold().split())
    matches = []
    for item in body["results"]:
        if not isinstance(item, dict):
            continue
        labels = [item.get("display_name"), *(item.get("display_name_alternatives") or [])]
        names = {" ".join(label.casefold().split()) for label in labels if isinstance(label, str)}
        # OpenAlex appends a parenthetical location to many organization display names.
        if key in names or any(re.sub(r" \([^()]+\)$", "", label) == key for label in names):
            matches.append(item)
    if len(matches) != 1:
        raise SourceError("company_name_unresolved_or_ambiguous")
    item = matches[0]
    if not item.get("homepage_url") or not re.fullmatch(r"https://openalex\.org/I\d+", str(item.get("id"))):
        raise SourceError("no_published_company_website")
    return site(item["homepage_url"]), item["id"]


def read_page(crawler, url):
    response = crawler.fetch(url)
    content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type not in ("text/html", "application/xhtml+xml") or not response.body.strip():
        raise SourceError("expected_company_html")
    return response


def enrich(target, dns_enabled, crawler, dns_reader=observe):
    if target.provided is not None:
        return provided(target), []
    url, discovery = (target.url, "input") if target.url else resolve(target.name, crawler)
    parsed = urlsplit(url)
    root = parsed._replace(path="/", query="", fragment="").geturl()
    home = read_page(crawler, root)
    owner = domain(home.url)
    row = blank(owner)
    evidence(row, "domain", discovery)
    row["homepage_url"] = home.url
    evidence(row, "homepage_url", home.url)
    home_field, _ = classify_link(home.url, "", owner)
    add(row, extract(home, is_contact=home_field == "contact_url"), home.url)
    visited = {home.url, root}
    warnings = [{"url": home.url, "reason": "html_prefix_only"}] if home.truncated else []
    # Preserve a supplied public company subpage, then sample each published section once.
    for field in ("input", "contact_url", "about_url", "careers_url", "pricing_url"):
        link = url if field == "input" else row[field]
        if not link or link in visited or domain(link) != owner:
            continue
        visited.add(link)
        try:
            page = read_page(crawler, link)
            if page.url in visited and page.url != link:
                continue
            visited.add(page.url)
            dest_field, _ = classify_link(page.url, "", owner)
            official_contact = (dest_field == "contact_url" or
                                field == "contact_url" and page.url == link)
            add(row, extract(page, is_contact=official_contact), page.url)
            if page.truncated:
                warnings.append({"url": page.url, "reason": "html_prefix_only"})
        except SourceError as exc:
            warnings.append({"url": link, "reason": str(exc)})
    if not any(row[k] for k in ("company_name", "tagline", "description", "emails", "social_links",
                                "careers_url", "contact_url", "tech_stack")):
        raise SourceError("no_company_facts")
    if not row["company_name"] and target.name:
        row["company_name"] = target.name
        evidence(row, "company_name", discovery)
    if dns_enabled:
        row["dns"] = dns_reader(owner)
        evidence(row, "dns", "dns:" + owner + " MX, TXT; _dmarc." + owner + " TXT")
        if row["dns"]["email_readiness_score"] is None:
            warnings.append({"domain": owner, "reason": "incomplete_dns_answers"})
    return finish(row), warnings
