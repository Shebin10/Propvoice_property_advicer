"""Commands for generating data, indexing, and evaluation."""

import argparse
import asyncio
from pathlib import Path

from skyline.catalog import write_listings
from skyline.core.config import get_settings
from skyline.services import create_services


async def run(command: str, smoke: bool = False) -> None:
    settings = get_settings()
    if command == "seed":
        write_listings()
        services = await create_services(settings, initialize=False)
        await services.seed()
        print("Seeded 300 synthetic listings.")
    elif command == "ingest":
        services = await create_services(settings, initialize=False)
        await services.ingest(Path(settings.data_dir))
        print("Indexed listings and knowledge sections.")
    elif command == "eval":
        from skyline.evaluation import evaluate

        report = await evaluate(smoke=smoke)
        if not smoke:
            Path("docs/eval_report.md").write_text(report, encoding="utf-8")
        print(report)


def main() -> None:
    parser = argparse.ArgumentParser(prog="skyline")
    parser.add_argument("command", choices=("seed", "ingest", "eval"))
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.command, args.smoke))


if __name__ == "__main__":
    main()
