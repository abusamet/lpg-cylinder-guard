# SPDX-License-Identifier: MIT
# Author: Abu Samet Ibna Haque
"""Command line entry point for lpg-cylinder-guard."""
from __future__ import annotations

import argparse
import sys
from datetime import date
from decimal import Decimal

from .core import audit, load_cylinders, load_movements, render_csv, render_json, render_text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lpg-cylinder-guard",
        description="Offline LPG cylinder safety, deposit and empty-return audit.")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("audit", help="audit cylinders + movements CSV sheets")
    run.add_argument("--cylinders", required=True, help="cylinders CSV path")
    run.add_argument("--movements", required=True, help="movements CSV path")
    run.add_argument("--as-of", default=None, help="audit date YYYY-MM-DD (default: today)")
    run.add_argument("--max-price-per-kg", default=None,
                     help="your regulated/own cap in taka per kg; sales above it are flagged")
    run.add_argument("--deposit-per-cylinder", default="0",
                     help="expected deposit held per cylinder with a customer, in taka")
    run.add_argument("--weight-tolerance-kg", type=float, default=0.3)
    run.add_argument("--stale-days", type=int, default=90)
    run.add_argument("--format", choices=["text", "json", "csv"], default="text")
    run.add_argument("--strict", action="store_true",
                     help="exit 2 when any critical flag exists")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    as_of = date.fromisoformat(args.as_of) if args.as_of else None
    result = audit(
        load_cylinders(args.cylinders), load_movements(args.movements), as_of=as_of,
        max_price_per_kg=Decimal(args.max_price_per_kg) if args.max_price_per_kg else None,
        deposit_per_cylinder=Decimal(args.deposit_per_cylinder),
        weight_tolerance_kg=args.weight_tolerance_kg, stale_days=args.stale_days)
    print({"text": render_text, "json": render_json, "csv": render_csv}[args.format](result), end="")
    return 2 if args.strict and result.critical else 0


if __name__ == "__main__":
    sys.exit(main())
