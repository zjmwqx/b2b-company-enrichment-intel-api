# B2B Company & Domain Enrichment Intel API

Give the Actor an official company domain to find published business contacts, pricing and careers pages, hiring platforms, web technology and optional email DNS signals. Each default dataset item represents one company and carries source evidence and a SHA-256 change hash.

## Quickstart

1. **Live test.** Click **Try for free**, keep the prefilled domains and DNS check, then click **Start**. The Actor checks Stripe, Linear, Vercel, Supabase and PostHog and writes one record per successful enrichment to the **Default Dataset**. Five rows cost **$0.010** at the list price.
2. **Free synthetic preview.** Set `demoMode` to `true` or submit `{}` as JSON. The Actor makes zero company-site requests and puts five fictional company records in **OUTPUT**, with coverage in **SUMMARY**. It writes zero dataset items and costs **$0.000** with the stated pricing.

## Pricing

**$2.00 / 1,000 enriched company records** ($0.002/record). Configure Pay Per Event in the Apify Store with the single billable event `apify-default-dataset-item`, zero start fee, and **User pays platform usage = No**. The platform meters each default dataset insert. Source failures are reported in the key-value store.

## Inputs

```json
{
  "domains": ["stripe.com"],
  "urls": ["https://linear.app/pricing"],
  "companies": [{"name": "Example Company", "domain": "example.com"}],
  "checkDns": true
}
```

Supply up to 100 entries across these arrays. Domain duplicates, including the matching `www` host, produce one row. The homepage is always the starting point. A URL can supply an additional public page. URL queries, credentials, IP literals and nonstandard ports are rejected. For a bare name, the Actor searches the public OpenAlex company directory for an exact display name or alias, including names with a location suffix. A unique match with a published homepage supplies both the website and its directory citation. Directory coverage and availability vary. Use a domain for ambiguous or unlisted companies. Unresolved names appear in `SUMMARY.failures`.

### Normalize your own records

```json
{
  "providedRecords": [{
    "domain": "ledgerfinch.example",
    "company_name": "Ledger Finch",
    "description": "Payment reconciliation for marketplaces.",
    "tech_stack": ["Stripe", "Next.js"],
    "industry_hints": ["Financial technology"],
    "hiring_signals": ["Greenhouse"],
    "emails": ["sales@ledgerfinch.example"],
    "social_links": ["https://github.com/ledgerfinch"],
    "pricing_url": "https://ledgerfinch.example/pricing"
  }]
}
```

Each supplied record needs a domain or URL and a usable company fact. Accepted facts include `name` or `company_name`, `tagline`, `description`, the six discovered page URL fields, and the five arrays in the example. Supply recognized technology and ATS names with the capitalization shown below. BYO email input accepts company role mailboxes. The Actor marks these facts as `providedRecords` and normalizes them offline, including when `checkDns` is enabled. A supplied record takes precedence over a live request for the same domain. Successful BYO rows use the same dataset event.

## Data and interpretation

| Field | Contents |
| --- | --- |
| `company_name`, `domain`, `homepage_url` | Organization metadata, site name or page title, plus the official site. A last-resort domain name is labeled in provenance. |
| `tagline`, `description`, `industry_hints` | Heading, metadata description and keyword-based industry hints. |
| `contact_url`, `about_url`, `pricing_url`, `careers_url`, `docs_url`, `status_page_url` | Links published on the company site. External ATS, docs and status links can be reported without visiting them. |
| `emails`, `phones` | Each item carries its source page. Published company-domain role addresses include sales, support, press, security, careers, hello and contact. Other company mailboxes are labeled `named_public_contact` only on official contact pages. Phone numbers also require a contact page. |
| `social_links` | Company-linked GitHub, X/Twitter, LinkedIn company, YouTube and Discord profiles. |
| `hiring_signals` | Greenhouse, Lever, Ashby, Workable and BambooHR identified from published ATS links. |
| `tech_stack` | Static signatures for Next.js, React, Cloudflare, Vercel, Stripe, Paddle, Intercom, HubSpot, Segment, PostHog, Sentry, Datadog, AWS and GCP. |
| `dns` | MX hosts and provider, SPF and DMARC presence and a configuration score. Google Workspace, Microsoft 365, Proton and Fastmail have named classifications. Other hosts are Custom. |
| `record_hash`, `provenance` | SHA-256 of canonical JSON over normalized fields and evidence. Page order within evidence lists and fetch times do not affect the hash. |

DNS uses public MX and TXT records. A usable MX contributes 50 points, SPF and DMARC contribute 25 each. Missing or null MX yields 0. A lookup failure yields an unknown value and a null score. The Actor does not send mail or verify individual mailboxes.

**SUMMARY** counts delivered companies, technology and hiring signals, and companies with an email, role email or phone. It includes per-company failures, page warnings and the number of inputs skipped when the run budget was exhausted. Sparse results retain nulls and empty lists. **OUTPUT** contains the live delivery count or the five full demo samples.

## Collection policy

Use official company sites you are authorized to access. The collector identifies itself as `CompanyEnrichmentBot`, checks robots rules, observes crawl delays and spaces requests by at least one second per domain. It skips an origin when its requested delay exceeds ten seconds, or it returns HTTP 429 or 503. It stops on unavailable robots policies apart from an explicit 404 or 410. Company collection visits the homepage, an optional supplied URL and up to four linked same-company sections. It does not execute JavaScript, log in, accept cookies, visit social profiles, follow external ATS links, guess email addresses, decode obfuscation or query private databases.

Each network connection validates the full DNS answer set and pins the selected numeric address for the connection. HTTPS verifies the original hostname and uses it for SNI. Redirects stay on the same host or its matching apex/www form and preserve HTTPS. The collector reads up to 3 MiB of HTML per page and flags truncated evidence in SUMMARY. Robots and metadata responses have a 1 MiB hard limit. Dynamic sites, robots exclusions and temporary failures can reduce coverage.

## Local verification

```powershell
$py = 'C:\Users\Administrator\AppData\Local\Programs\Python\Python310\python.exe'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
& $py -X utf8=0 -m pytest -v
& $py -X utf8=0 tools/validate_schemas.py
& $py -X utf8=0 -m src.cli --demo --out-dir work/demo-check
& $py -X utf8=0 -m src.package_actor
```

The CLI writes `OUTPUT.json`, `SUMMARY.json` and `dataset.json`. Use `--input path/to/input.json` for live or BYO mode. Live optional DNS requires dnspython. The Actor image installs the pinned SDK and DNS dependencies. Development verification uses pytest and the bundled official Apify schema snapshots and validator wheels.

Packaging validates the four manifests offline, writes the explicit release allowlist, compares every archived file with its source bytes and prints the SHA-256 of `dist/b2b-company-enrichment-intel-api.zip`. On a live run, a delivery journal protects paid inserts across restarts. An ambiguous insert stops delivery and identifies the pending domain in SUMMARY.
