"""Command-line entry point for local TTL Windows Agent diagnostics."""

from __future__ import annotations

import argparse
import json
import sys

from .discovery import discover_local_providers
from .inventory import collect_host_inventory


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ttl-windows-agent",
        description="Read-only local discovery of TTL-supported Desktop trading applications.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    scan = subparsers.add_parser("scan", help="Scan installed and running Desktop provider applications.")
    scan.add_argument(
        "--include-local-paths",
        action="store_true",
        help="Include local install/executable paths and process IDs in diagnostic output.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command != "scan":
        return 2

    inventory = collect_host_inventory()
    report = discover_local_providers(inventory)
    print(json.dumps(report.to_dict(include_local_paths=args.include_local_paths), indent=2))
    return 0 if inventory.platform_supported else 2


if __name__ == "__main__":
    sys.exit(main())
