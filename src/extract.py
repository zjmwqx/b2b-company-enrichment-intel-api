"""Extract published company facts from static HTML and response headers."""
import json
import re
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from .crawl import public_path
from .web import SourceError, below, clean_url, domain

ATS = {"Greenhouse": ("boards.greenhouse.io", "job-boards.greenhouse.io", "job-boards.eu.greenhouse.io"),
       "Lever": ("jobs.lever.co", "jobs.eu.lever.co"), "Ashby": ("jobs.ashbyhq.com",),
       "Workable": ("apply.workable.com", "jobs.workable.com"), "BambooHR": ("bamboohr.com",)}
PLATFORMS = {
    "GitHub": (("github.com",), r"/[\w.-]+/?"),
    "X": (("twitter.com", "x.com"), r"/(?!share\b|intent\b|home\b|search\b|i/)[\w]+/?"),
    "LinkedIn": (("linkedin.com",), r"/company/[\w%-]+/?"),
    "YouTube": (("youtube.com",), r"/(?:@[\w.%-]+|(?:c|channel|user)/[\w.%-]+)/?"),
    "Discord": (("discord.gg",), r"/[\w-]+/?"),
}
PAGES = {"contact_url": r"contact(?:-us)?|contact-sales", "about_url": r"about(?:-us)?|our-company",
         "pricing_url": r"pricing|plans", "careers_url": r"careers?|jobs|join-us",
         "docs_url": r"docs|documentation|developers", "status_page_url": r"status|system-status"}
TECH = {
    "Next.js": r"/_next/|__next(?:_data__)?\b|next\.js",
    "React": r"react(?:-dom|\.production|\.development|\.min\.js)|data-react(?:root|id)|__react",
    "Cloudflare": r"cloudflare|cf-ray", "Vercel": r"x-vercel-|\bvercel\b",
    "Stripe": r"(?:js|checkout|buy)\.stripe\.com", "Paddle": r"(?:cdn|checkout)\.paddle\.com|paddle\.initialize\(",
    "Intercom": r"widget\.intercom\.io|intercomcdn\.com|window\.intercomsettings\b",
    "HubSpot": r"hs-scripts\.com|hsforms\.net|js\.hubspot\.com|\bhbspt\.forms\.create\(",
    "Segment": r"cdn\.segment\.com|api\.segment\.io",
    "PostHog": r"posthog(?:-js|\.com)|posthog\.init", "Sentry": r"sentry(?:-cdn\.com|\.io|\.browser|\.init\()",
    "Datadog": r"datadoghq(?:-browser-agent)?\.com|browser-intake-datadoghq",
    "AWS": r"amazonaws\.com|x-amz-|cloudfront(?:\.net)?|amazons3",
    "GCP": r"googleapis\.com/storage|storage\.googleapis\.com|x-goog-|google frontend|appspot\.com",
}
INDUSTRIES = {"Financial technology": r"payments?|fintech|banking|financial",
              "Developer tools": r"developer|observability|\bapis?\b|code review",
              "Cybersecurity": r"cybersecurity|threat detection|identity security",
              "HR technology": r"recruiting|talent acquisition|payroll|human resources",
              "Data & analytics": r"analytics|data warehouse|business intelligence",
              "Logistics": r"freight|logistics|supply chain", "Healthcare": r"clinical|healthcare|health tech"}
ROLE = set(("sales support press security careers hello contact info jobs media recruiting partnerships "
            "billing marketing hr legal privacy abuse help team finance accounts webmaster enquiries").split())
EMAIL = re.compile(r"(?<![\w.+%-])[\w.+%-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", re.ASCII)
PHONE = re.compile(r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)|\d{2,4})[ .-]\d{3,4}[ .-]\d{3,4}(?!\w)")
VOID = set("area base br col embed hr img input link meta param source track wbr".split())
HIDDEN = set("script style template noscript textarea svg iframe head title".split())


def tidy(value, limit=500):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


class Document(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.skip = 0
        self.meta, self.links, self.signatures = {}, [], []
        self.title, self.h1, self.visible, self.orgs = [], [], [], []
        self.ld = None
        self.javascript = False

    def handle_starttag(self, tag, attrs):
        a = {key: value or "" for key, value in attrs}
        hidden = (tag in HIDDEN or "hidden" in a or a.get("aria-hidden", "").lower() == "true" or
                  re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", a.get("style", ""), re.I))
        if tag not in VOID:
            if len(self.stack) >= 256:
                raise SourceError("html_nesting_limit")
            self.stack.append((tag, bool(hidden)))
            self.skip += bool(hidden)
        if tag == "meta":
            self.meta.setdefault((a.get("property") or a.get("name", "")).lower(), tidy(a.get("content"), 1500))
        if tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self.ld = []
        if tag == "script":
            self.javascript = a.get("type", "").lower() in ("", "module", "text/javascript", "application/javascript")
        if tag == "a" and not self.skip and not hidden and "href" in a and len(self.links) < 5000:
            self.links.append([a["href"], [a.get("aria-label") or a.get("title") or ""]])
        if tag in {"script", "link", "iframe"}:
            self.signatures.append(a.get("src") or a.get("href") or "")
        self.signatures.extend(k for k in ("data-reactroot", "data-reactid") if k in a)
        if "id" in a:
            self.signatures.append(a["id"])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "script":
            self.javascript = False
        if tag == "script" and self.ld is not None:
            try:
                obj = json.loads("".join(self.ld))
                nodes = obj.get("@graph", [obj]) if isinstance(obj, dict) else obj
                if isinstance(nodes, list):
                    for node in nodes:
                        if isinstance(node, dict) and node.get("@type") in ("Organization", "Corporation"):
                            self.orgs.append(node)
            except (ValueError, RecursionError):
                pass
            self.ld = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                self.skip -= sum(hidden for _, hidden in self.stack[i:])
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self.javascript:
            self.signatures.append(data[:65536])
        if self.ld is not None:
            self.ld.append(data)
        if self.stack and self.stack[-1][0] == "title":
            self.title.append(data)
        if not self.skip and data.strip():
            self.visible.append(data)
            for tag, _ in reversed(self.stack):
                if tag == "a" and self.links:
                    self.links[-1][1].append(data)
                    break
                if tag == "h1":
                    self.h1.append(data)
                    break


def platform(host, path):
    if host == "discord.com" and re.fullmatch(r"/invite/[\w-]+/?", path):
        return "Discord"
    return next((name for name, (hosts, pattern) in PLATFORMS.items()
                 if host in hosts and re.fullmatch(pattern, path, re.I)), None)


def classify_link(url, label, owner):
    host, path = domain(url), urlsplit(url).path.lower()
    ats = next((name for name, hosts in ATS.items() if any(below(host, h) for h in hosts)), None)
    if ats:
        return "careers_url", ats
    parts = set(path.strip("/").split("/"))
    label = tidy(label).lower().replace(" ", "-")
    for field, pattern in PAGES.items():
        # A company can publish an external documentation or status site under
        # an unrelated domain. Retain the labeled link without crawling it.
        if field in ("docs_url", "status_page_url") and re.fullmatch(pattern, label):
            return field, None
        if not (below(host, owner) or field == "status_page_url" and host.endswith(".statuspage.io")):
            continue
        if (any(re.fullmatch(pattern, p) for p in parts) or
                re.fullmatch(pattern, label) or
                host != owner and re.fullmatch(pattern, host.split(".")[0])):
            return field, None
    return None, None


def contact(value, owner, named):
    email = value.lower()
    if not EMAIL.fullmatch(email):
        return None
    local, host = email.split("@")
    if not below(host, owner) or local.startswith(("noreply", "no-reply", "donotreply")):
        return None
    if local in ROLE:
        return "role_email"
    if named:
        return "named_public_contact"


def extract(response, is_contact=False):
    parser = Document()
    try:
        parser.feed(response.text())
        parser.close()
    except (AssertionError, ValueError) as exc:
        raise SourceError("invalid_html") from exc
    url, owner = response.url, domain(response.url)
    org = next((o for o in parser.orgs if tidy(o.get("name"))), {})
    meta = parser.meta
    title = tidy(" ".join(parser.title)) or meta.get("og:title", "")
    title_parts = re.split(r"\s+[|–—-]\s+|\s*\|\s*", title, maxsplit=1)
    brand = owner.split(".")[0]
    preferred = next((p for p in title_parts if re.sub(r"\W", "", p.lower()) == brand), title_parts[0])
    name = tidy(org.get("name")) or meta.get("og:site_name") or preferred
    tagline = tidy(" ".join(parser.h1)) or next((p for p in title_parts if p != preferred), "")
    if re.fullmatch(r"(?:just a moment[.!…]*|access denied|attention required.*|sign in|log in|"
                    r"checking your browser.*|(?:403|404|500)(?:\b.*)?|verify you are human[.!]*)", title, re.I):
        raise SourceError("challenge_or_error_page")
    description = meta.get("description") or meta.get("og:description") or tidy(org.get("description"))
    text = " ".join(parser.visible)
    emails, phones, socials, pages, hiring = {}, set(), {}, {}, set()
    candidates = set(EMAIL.findall(text))
    if is_contact:
        phones.update(m[0] for m in PHONE.finditer(text))
    links = list(parser.links)
    same_as = org.get("sameAs", [])
    if isinstance(same_as, list):
        links.extend((v, []) for v in same_as if isinstance(v, str))
    for raw, labels in links:
        if raw.lower().startswith("mailto:"):
            candidates.add(raw[7:].split("?")[0])
            continue
        if raw.lower().startswith("tel:") and is_contact:
            phones.add(unquote(raw[4:]))
            continue
        try:
            linked = clean_url(urljoin(url, raw.strip()))
        except (SourceError, ValueError):
            continue
        if not public_path(linked):
            continue
        linked = linked.split("?")[0]
        host, path = domain(linked), urlsplit(linked).path
        network = platform(host, path)
        if network:
            socials.setdefault(network, set()).add(linked)
        field, ats = classify_link(linked, " ".join(labels), owner)
        if field:
            pages.setdefault(field, set()).add(linked)
        if ats:
            hiring.add(ats)
    for value in candidates:
        kind = contact(value, owner, is_contact)
        if kind:
            emails[value.lower()] = kind
    signatures = "\n".join(parser.signatures + [meta.get("generator", "")] +
                           [f"{k}: {v}" for k, v in response.headers.items()
                            if k in {"server", "via", "x-powered-by"} or
                            k.startswith(("cf-ray", "x-vercel-", "x-amz-", "x-goog-"))])
    tech = {k for k, p in TECH.items() if re.search(p, signatures, re.I)}
    if "Next.js" in tech:
        tech.add("React")
    hints = {k for k, p in INDUSTRIES.items() if re.search(p, f"{tagline} {description}", re.I)}
    phones = {tidy(p) for p in phones if re.fullmatch(r"\+?[\d ().-]+", p) and
              7 <= len(re.sub(r"\D", "", p)) <= 15}
    return {"company_name": tidy(name, 200), "tagline": tagline, "description": tidy(description, 1500),
            "pages": pages, "social_links": socials, "emails": emails, "phones": phones,
            "hiring_signals": hiring, "tech_stack": tech, "industry_hints": hints}
