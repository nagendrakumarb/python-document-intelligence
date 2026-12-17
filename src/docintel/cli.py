"""Command-line adapter over the shared core."""

import argparse
import json
import sys

from docintel.core import DocumentIntelligence
from docintel.errors import DocumentIntelligenceError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="docintel", description="Extract document content.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    extract = subparsers.add_parser("extract", help="Extract a document to JSON.")
    extract.add_argument("path", help="Path to the source document.")
    extract.add_argument("--output", "-o", help="Write JSON to this file instead of stdout.")
    subparsers.add_parser("formats", help="List supported file extensions.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    service = DocumentIntelligence()
    if args.command == "formats":
        print("\n".join(service.supported_extensions))
        return 0
    try:
        payload = json.dumps(service.extract(args.path).to_dict(), ensure_ascii=False, indent=2)
        if args.output:
            with open(args.output, "w", encoding="utf-8") as output:
                output.write(payload + "\n")
        else:
            print(payload)
        return 0
    except (DocumentIntelligenceError, OSError, ValueError) as exc:
        print(f"docintel: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
