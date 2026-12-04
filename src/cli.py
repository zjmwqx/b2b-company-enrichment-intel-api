"""Run the same collector locally and export its dataset, OUTPUT and SUMMARY."""
import argparse
import json
from pathlib import Path
import sys

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "src"

from .crawl import Crawler
from .enrich import enrich
from .preview import preview
from .records import summary
from .settings import parse


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--demo", action="store_true")
    group.add_argument("--input", type=Path, help="Actor input JSON")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    value = json.loads(args.input.read_bytes()) if args.input else {}
    demo, targets, check_dns = parse(value)
    rows = {}
    if demo:
        output, report = preview()
    else:
        failures, warnings = [], []
        crawler = Crawler()
        for target in targets:
            try:
                row, issues = enrich(target, check_dns, crawler)
                rows.setdefault(row["domain"], row)
                warnings.extend(issues)
            except ValueError as exc:
                failures.append({"input": target.url or target.name, "reason": str(exc)})
        report = {**summary(list(rows.values()), False, failures), "page_warnings": warnings,
                  "delivery_status": "complete"}
        output = {"demo": False, "datasetItems": len(rows), "summaryKey": "SUMMARY"}
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for key, data in (("OUTPUT", output), ("SUMMARY", report), ("dataset", list(rows.values()))):
        (args.out_dir / (key + ".json")).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in output.items() if k != "records"}))


if __name__ == "__main__":
    main()
