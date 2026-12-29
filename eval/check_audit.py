"""Fail CI if the locked environment introduces an unreviewed advisory."""

import argparse
import json
from pathlib import Path


def unexpected_findings(report: dict, baseline: dict) -> set[tuple[str, str]]:
    """Return package/advisory pairs absent from the reviewed baseline."""
    allowed = {(name, identifier) for name, ids in baseline.items() for identifier in ids}
    found = {
        (dependency["name"], advisory["id"])
        for dependency in report["dependencies"]
        for advisory in dependency["vulns"]
    }
    return found - allowed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument(
        "--baseline", type=Path, default=Path(__file__).with_name("audit_baseline.json")
    )
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    unexpected = unexpected_findings(report, baseline)
    if unexpected:
        for name, identifier in sorted(unexpected):
            print(f"New dependency advisory: {name} {identifier}")
        raise SystemExit(1)
    print("No new dependency advisories beyond the reviewed baseline")


if __name__ == "__main__":
    main()
