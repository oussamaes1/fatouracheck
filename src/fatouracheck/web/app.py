"""Web page and API. Nothing is stored: each request is answered and forgotten."""
import os
from html import escape
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response

from .. import __version__
from ..models import Invoice
from ..pdf import UnreadablePdf
from ..rules import check
from ..ubl import ExportError, to_ubl
from .limits import Busy, RateLimit, read_pdf_safely

MAX_UPLOAD = 10 * 1024 * 1024
# The page checks again while someone types, so the general limit is generous.
REQUESTS, PDFS = RateLimit(per_minute=120), RateLimit(per_minute=10)
ISSUES = "https://github.com/oussamaes1/fatouracheck/issues/new"
HERE = Path(__file__).parent
Lang = Literal["en", "fr", "ar"]

app = FastAPI(title="FatouraCheck", version=__version__,
              description="Checks Moroccan invoices and exports them as UBL 2.1. By Oussama Essabti.")


def visitor(request: Request) -> str:
    """The visitor's address. Behind a proxy, CLIENT_IP_HEADER names the header in which the proxy puts it."""
    header = os.environ.get("CLIENT_IP_HEADER", "")
    return (header and request.headers.get(header)) or (request.client.host if request.client else "")


def contact() -> str:
    """Where the page's contact link goes: CONTACT is an email address or an https link."""
    value = os.environ.get("CONTACT", "").strip()
    if value.startswith("wa.me/"):
        value = "https://" + value
    if value.startswith("https://"):
        return value
    return f"mailto:{value}" if "@" in value else ISSUES


@app.middleware("http")
async def limits(request: Request, call_next):
    # Refuse big uploads before reading them. Bodies without a length are refused too.
    if request.method == "POST":
        who = visitor(request)
        if not REQUESTS.allows(who) or (request.url.path == "/api/read-pdf" and not PDFS.allows(who)):
            return Response('{"detail":"Too many requests. Try again in a minute."}', 429,
                            media_type="application/json", headers={"Retry-After": "60"})
        length = request.headers.get("content-length", "")
        if not length.isdigit():
            return Response(status_code=411)
        if int(length) > MAX_UPLOAD:
            return Response('{"detail":"The file is larger than 10 MB."}', 413, media_type="application/json")
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api/") else "no-cache"
    return response


@app.get("/", include_in_schema=False)
def page() -> HTMLResponse:
    return HTMLResponse((HERE / "index.html").read_text(encoding="utf-8").replace("{{contact}}", escape(contact())))


@app.post("/api/check")
def check_invoice(invoice: Invoice, lang: Lang = "en"):
    """Problems found, and the totals the lines add up to"""
    findings = check(invoice, lang)
    return {"valid": not any(f.severity == "error" for f in findings),
            "findings": [f.as_dict() for f in findings], "computed": invoice.computed_totals()}


@app.post("/api/read-pdf")
def read(file: UploadFile) -> Invoice:
    """A draft read from a PDF. Review it: fields that were not found are empty."""
    try:
        return read_pdf_safely(file.file.read())
    except Busy as exc:
        raise HTTPException(503, str(exc)) from exc
    except UnreadablePdf as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/ubl")
def ubl(invoice: Invoice, lang: Lang = "en") -> Response:
    """UBL 2.1 XML, or 422 with the errors to fix first"""
    try:
        return Response(to_ubl(invoice, lang), media_type="application/xml",
                        headers={"Content-Disposition": 'attachment; filename="invoice.xml"'})
    except ExportError as exc:
        raise HTTPException(422, [f.as_dict() for f in exc.findings]) from exc
