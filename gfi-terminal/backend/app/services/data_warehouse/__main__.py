"""Offline only. No authentication, network requests or signing URLs."""
import argparse
import json
from pathlib import Path

from .duckdb_manager import connect
from .import_service import import_dump
from .parquet_reader import inspect_file


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("init", "inspect", "import"))
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--calendar", type=Path, help="JSON list of verified session timestamps (ms)")
    parser.add_argument("--work-db", type=Path, help="Independent working copy for import")
    args = parser.parse_args()
    if args.command != "inspect" and not args.work_db:
        parser.error("init/import require --work-db")
    if args.command != "init" and not args.file:
        parser.error("Expected a local file")
    if args.command == "inspect":
        print(json.dumps(inspect_file(args.file)))
        return
    with connect(args.work_db) as db:
        if args.command == "init":
            print(args.work_db)
            return
        calendar = json.loads(args.calendar.read_text(encoding="utf8")) if args.calendar else None
        result = import_dump(db, args.file, calendar=calendar)
        print(json.dumps({k: v for k, v in result.items() if k != "coverage"}))


if __name__ == "__main__":
    main()
