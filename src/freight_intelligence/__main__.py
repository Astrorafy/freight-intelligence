"""Command-line entry point for the corridor pilot."""

import argparse
import os
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from .config import Config
from .pipeline import run


def display(value, unit):
    return f"{value} {unit}" if value is not None else "unknown"


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="freight-intelligence",
        description="Decision support for commercial freight trips in Québec.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {version('freight-intelligence')}",
    )
    commands = parser.add_subparsers(dest="command")
    pilot = commands.add_parser("compare", help="Compare trips on the Boucherville–Saint-Hyacinthe corridor.")
    pilot.add_argument("--config", required=True, type=Path)
    pilot.add_argument("--db", type=Path, default=Path("data/pilot.sqlite"))
    pilot.add_argument("--output", type=Path, default=Path("data/reports"))
    args = parser.parse_args()
    if args.command is None:
        parser.print_help()
        return

    now = datetime.now(UTC)
    try:
        config = Config.load(args.config, now)
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as exc:
        parser.error(f"Invalid pilot config: {exc}")
    try:
        report = run(config, args.db, args.output, (os.environ.get("ORS_API_KEY") or "").strip(), now)
    except OSError as exc:
        parser.exit(1, f"Could not write pilot evidence: {exc}\n")
    print(f"Evidence: {report['output']}")
    diesel = report["diesel"]
    if diesel:
        print(f"Diesel: {diesel['cad_per_l']:.3f} CAD/L ({diesel['kind']}) "
              f"{diesel.get('observed_on', '')}")
    for issue in report["issues"]:
        print(f"Data issue: {issue}")
    for row in report["comparisons"]:
        print(f"Route {row['route']} | {row['departure_local']} -> {row['arrival_local']} | "
              f"{row['road_status']} | delivery {row['delivery_status']} | "
              f"possible exposure {display(row['weather_flagged_km'], 'km')} "
              f"({row['weather_coverage_pct']}% fully covered) | "
              f"fuel {display(row['fuel_cad'], 'CAD')} | profit {display(row['profit_cad'], 'CAD')} | "
              f"{row['trade_off']}")
    if not report["comparisons"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
