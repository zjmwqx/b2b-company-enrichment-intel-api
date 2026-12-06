"""Apify delivery. The platform charges default dataset inserts automatically."""
import asyncio
import hashlib
import json
import os
from decimal import Decimal

from .crawl import Crawler
from .enrich import enrich
from .preview import preview
from .records import summary
from .settings import parse

EVENT = "apify-default-dataset-item"
PRICE = Decimal("0.002")
STATE = "DELIVERY"
CONCURRENT_DOMAINS = 5


def budget(actor, count):
    manager = actor.get_charging_manager()
    pricing = manager.get_pricing_info()
    if not pricing.is_pay_per_event:
        if actor.is_at_home():
            raise ValueError("Live cloud runs require Store PPE configuration")
        return count
    prices = pricing.per_event_prices
    price = prices.get(EVENT)
    if not price or price > PRICE or price < 0 or any(v > 0 for k, v in prices.items() if k != EVENT):
        raise ValueError("Configure only the default dataset item fee at USD 0.002 or less")
    remaining = manager.compute_chargeable()[EVENT]
    if remaining is not None:
        count = min(count, remaining)
    limit = os.getenv("ACTOR_MAX_TOTAL_CHARGE_USD")
    if limit:
        available = Decimal(limit) - manager.calculate_total_charged_amount()
        if available.is_finite():
            count = min(count, int(available / price))
    return max(0, count)


def acknowledge(state):
    item = state.pop("pending")
    state["seen"][item["domain"]] = item["hash"]
    totals, increment = state["summary"], item["stats"]
    totals["datasetItems"] += 1
    totals["total_companies"] += 1
    for field in ("tech_stack_counts", "hiring_signal_counts", "contact_coverage"):
        for key, value in increment[field].items():
            totals[field][key] = totals[field].get(key, 0) + value
    state["index"] += 1


async def execute(actor, value, collect=enrich):
    demo, targets, check_dns = parse(value)
    if demo:
        output, report = preview()
        await actor.set_value("SUMMARY", report)
        await actor.set_value("OUTPUT", output)
        return output
    fingerprint = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    state = await actor.get_value(STATE)
    if state is None:
        state = {"index": 0, "seen": {}, "input_hash": fingerprint, "limit": budget(actor, len(targets)),
                 "summary": {**summary([], False, []), "page_warnings": []}}
        await actor.set_value(STATE, state)
    if state["input_hash"] != fingerprint:
        raise ValueError("Input changed for an existing delivery journal")
    if "pending" in state:
        dataset = await actor.open_dataset()
        observed = [(r.get("domain"), r.get("record_hash")) async for r in
                    dataset.iterate_items(fields=["domain", "record_hash"])]
        expected = list(state["seen"].items()) + [(state["pending"]["domain"], state["pending"]["hash"])]
        if len(observed) != len(expected) or dict(observed) != dict(expected):
            await actor.set_value("SUMMARY", {**state["summary"], "delivery_status": "ambiguous_write",
                                              "pending_domain": state["pending"]["domain"]})
            raise RuntimeError("Ambiguous dataset insert. Inspect the default dataset before replay.")
        acknowledge(state)
        await actor.set_value(STATE, state)
    crawler = Crawler()
    push = actor.push_data
    if actor.is_at_home():
        dataset_id = os.getenv("ACTOR_DEFAULT_DATASET_ID") or os.environ["APIFY_DEFAULT_DATASET_ID"]
        push = actor.new_client(max_retries=0).dataset(dataset_id).push_items
    remaining = min(state["limit"] - len(state["seen"]), budget(actor, len(targets) - state["index"]))
    while state["index"] < len(targets):
        if remaining <= 0:
            state["summary"]["skipped_by_budget"] = len(targets) - state["index"]
            state["index"] = len(targets)
            await actor.set_value(STATE, state)
            break
        start = state["index"]
        batch = []
        # The parser deduplicates explicit domains. Names can still resolve to the same site.
        for target in targets[start:start + min(remaining, CONCURRENT_DOMAINS)]:
            if not target.url or target.provided is not None:
                break
            batch.append(target)
        if not batch:
            batch.append(targets[start])
        results = await asyncio.gather(*(asyncio.to_thread(collect, target, check_dns, crawler) for target in batch),
                                       return_exceptions=True)
        for target, result in zip(batch, results, strict=True):
            if isinstance(result, ValueError):
                state["summary"]["failures"].append({"input": target.url or target.name, "reason": str(result)})
            elif isinstance(result, BaseException):
                raise result
            else:
                row, warnings = result
                if row["domain"] not in state["seen"]:
                    state["summary"]["page_warnings"].extend(warnings)
                    state["pending"] = {"domain": row["domain"], "hash": row["record_hash"],
                                        "stats": summary([row], False, [])}
                    await actor.set_value(STATE, state)
                    await push(row)
                    acknowledge(state)
                    remaining -= 1
                    await actor.set_value(STATE, state)
                    continue
            state["index"] += 1
            await actor.set_value(STATE, state)
    report = {**state["summary"], "delivery_status": "complete"}
    await actor.set_value("SUMMARY", report)
    output = {"demo": False, "datasetItems": report["datasetItems"], "summaryKey": "SUMMARY"}
    await actor.set_value("OUTPUT", output)
    return output


async def run():
    from apify import Actor
    async with Actor:
        await execute(Actor, await Actor.get_input())
