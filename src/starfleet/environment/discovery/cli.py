"""Command-line interface for environment discovery."""

import json
from dataclasses import asdict

from starfleet.environment.discovery.service import discover_environment


def main() -> None:
    """Display the discovered environment as formatted JSON."""

    report = discover_environment()

    print(json.dumps(asdict(report), indent=4))


if __name__ == "__main__":
    main()
