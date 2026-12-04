"""Five deterministic examples built through the same normalization path as BYO input."""
from .records import finish, provided, summary
from .settings import Target

EXAMPLES = (
    ("Ledger Finch", "ledgerfinch", "Reconcile payments across marketplaces.", "Financial technology",
     "Next.js", "Stripe", "Greenhouse", "sales"),
    ("Trace Harbor", "traceharbor", "Find slow queries across distributed services.", "Developer tools",
     "Datadog", "AWS", "Lever", "support"),
    ("Pallet North", "palletnorth", "Track freight handoffs for regional carriers.", "Logistics",
     "HubSpot", "GCP", "Workable", "contact"),
    ("Roster Field", "rosterfield", "Schedule payroll approvals for distributed teams.", "HR technology",
     "Intercom", "React", "Ashby", "hello"),
    ("Cobalt Archive", "cobaltarchive", "Audit access policies across cloud accounts.", "Cybersecurity",
     "Cloudflare", "Sentry", "BambooHR", "security"),
)


def preview():
    rows = []
    for name, slug, line, industry, tech, vendor, hiring, mailbox in EXAMPLES:
        domain = slug + ".example"
        url = "https://" + domain
        row = provided(Target(url, name, {"description": line, "tagline": line.rstrip("."),
            "industry_hints": [industry], "tech_stack": [tech, vendor], "hiring_signals": [hiring],
            "pricing_url": url + "/pricing", "careers_url": url + "/careers", "contact_url": url + "/contact",
            "emails": [mailbox + "@" + domain]}))
        row["synthetic"] = True
        row["provenance"] = {k: ["synthetic"] for k in row["provenance"]}
        for email in row["emails"]:
            email["source"] = "synthetic"
        rows.append(finish(row))
    return {"demo": True, "datasetItems": 0, "previewCount": len(rows), "estimatedChargeUsd": "0.000",
            "records": rows}, summary(rows, True, [])
