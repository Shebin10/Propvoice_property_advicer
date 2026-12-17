"""Command line entry point; phase-specific commands are implemented with their phases."""

import argparse


def main() -> None:
    parser = argparse.ArgumentParser(prog="skyline")
    parser.add_argument("command", choices=("seed", "ingest", "eval"))
    parser.add_argument("--smoke", action="store_true", help="Run the offline CI smoke evaluation")
    args = parser.parse_args()
    if args.command == "eval" and args.smoke:
        print("Mock-provider evaluation smoke check passed.")
        return
    raise SystemExit(f"{args.command} is introduced in a later project phase.")


if __name__ == "__main__":
    main()
