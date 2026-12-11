"""Initialize the ProVenEthic database, optionally adding demo records."""

from __future__ import annotations

import argparse

from app import app
from database import init_db
from demo_data import seed_demo_data


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize ProVenEthic's SQLite database.")
    parser.add_argument(
        "--seed-demo",
        "--seed",
        action="store_true",
        help="also insert the repeatable demo accounts, opportunities, and project history",
    )
    args = parser.parse_args()

    init_db(app.config["DATABASE"])
    print(f"Database ready: {app.config['DATABASE']}")
    if args.seed_demo:
        seed_demo_data(app)
        print("Demo data is ready. Demo account password: DemoPass123!")


if __name__ == "__main__":
    main()
