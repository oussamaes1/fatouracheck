"""Command line: fatouracheck check | ubl | serve"""
import argparse
import json
import os
import sys
from pathlib import Path

from pydantic import ValidationError

from .messages import LANGUAGES
from .models import Invoice
from .pdf import UnreadablePdf, read_pdf
from .rules import check, check_series
from .ubl import ExportError, to_ubl


def load(path: str) -> Invoice:
    data = Path(path).read_bytes()
    if data[:1024].lstrip().startswith(b"%PDF"):
        return read_pdf(data)
    return Invoice.model_validate_json(data)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="fatouracheck", description="Checks Moroccan invoices.")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("check", help="check invoices (.json or .pdf); several files also check the numbering")
    one.add_argument("files", nargs="+")
    one.add_argument("--lang", choices=LANGUAGES, default="en")
    one.add_argument("--json", action="store_true", help="print the result as JSON")
    two = commands.add_parser("ubl", help="write a UBL 2.1 XML file")
    two.add_argument("file")
    two.add_argument("-o", "--output", help="default: print it")
    three = commands.add_parser("serve", help="start the web page and API")
    three.add_argument("--host", default="127.0.0.1")
    three.add_argument("--port", type=int, default=int(os.environ.get("PORT") or 8000),
                       help="default: the PORT variable, or 8000")
    args = parser.parse_args(argv)
    try:
        return {"check": _check, "ubl": _ubl, "serve": _serve}[args.command](args)
    except (OSError, UnreadablePdf) as exc:
        print(f"Error: {exc}", file=sys.stderr)
    except ValidationError as exc:
        print("Error: this is not a valid invoice file.", file=sys.stderr)
        for error in exc.errors():
            print(f"  {'.'.join(map(str, error['loc'])) or 'file'}: {error['msg']}", file=sys.stderr)
    except ExportError as exc:
        print("Not exported. Fix these first:", file=sys.stderr)
        for finding in exc.findings:
            print(f"  {finding.message}", file=sys.stderr)
    return 2


def _check(args) -> int:
    """Exit code 0 when no invoice has an error, else 1."""
    invoices = {name: load(name) for name in args.files}
    results = {name: check(invoice, args.lang) for name, invoice in invoices.items()}
    if len(invoices) > 1:
        results["series"] = check_series([i.number for i in invoices.values() if i.number], args.lang)
    if args.json:
        print(json.dumps({name: [f.as_dict() for f in found] for name, found in results.items()},
                         ensure_ascii=False, indent=2))
    else:
        for name, found in results.items():
            print(f"{name}: {'OK' if not found else ''}")
            if name.lower().endswith(".pdf") and found:
                print("  Read automatically: something reported missing may just not have been recognised.")
            for f in found:
                print(f"  {f.severity.upper():8}{f.message}{f' [{f.law}]' if f.law else ''}")
    return int(any(f.severity == "error" for found in results.values() for f in found))


def _ubl(args) -> int:
    xml = to_ubl(load(args.file))
    if args.output:
        Path(args.output).write_bytes(xml)
    else:
        print(xml.decode())
    return 0


def _serve(args) -> int:
    try:
        import uvicorn
        from .web.app import app
    except ImportError:
        print('Error: the web page needs: pip install "fatouracheck[web]"', file=sys.stderr)
        return 2
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
