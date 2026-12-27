import io
import json
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from lxml import etree

from fatouracheck import ExportError, to_ubl
from fatouracheck.cli import main
from fatouracheck.pdf import UnreadablePdf, parse_amount, read_pdf, read_text
from fatouracheck.web.app import MAX_UPLOAD, app
from tests.test_rules import EXAMPLES, load

XSD = Path(__file__).parent / "xsd" / "maindoc" / "UBL-Invoice-2.1.xsd"
NS = {"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
      "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"}
client = TestClient(app)


@pytest.fixture(scope="session")
def schema():
    if not XSD.exists():
        pytest.skip("run scripts/get_ubl_schema.py first")
    return etree.XMLSchema(etree.parse(str(XSD)))


@pytest.mark.parametrize("change", [
    {}, {"due_date": None}, {"payment__method": "cash"}, {"lines__0__discount": "100", "lines__0__total": "7900", "totals": {
        "before_vat": "10200", "vat": "1990", "with_vat": "12190"}},
    {"lines__0__description": "Café & <b>thé</b> شاي \x07"}, {"client_type": "individual", "client__ice": ""},
    {"lines__2__vat_rate": "0", "totals__vat": "1960", "totals__with_vat": "12260", "exemption_reason": "Article 92 du CGI"},
])
def test_export_follows_the_official_schema(schema, change):
    tree = etree.fromstring(to_ubl(load(**change)))
    assert schema.validate(tree), schema.error_log
    total = Decimal(tree.findtext(".//cbc:TaxInclusiveAmount", namespaces=NS))
    parts = [Decimal(e.text) for e in tree.findall(".//cac:TaxSubtotal/cbc:TaxAmount", NS)]
    lines = [Decimal(e.text) for e in tree.findall(".//cac:InvoiceLine/cbc:LineExtensionAmount", NS)]
    assert total == sum(parts) + sum(lines)


def test_auto_entrepreneur_export(schema):
    invoice = load(seller_regime="auto_entrepreneur", totals={"before_vat": "10300", "with_vat": "10300"})
    for line in invoice.lines:
        line.vat_rate = Decimal(0)
    tree = etree.fromstring(to_ubl(invoice))
    assert schema.validate(tree), schema.error_log
    assert "91" in tree.findtext(".//cbc:TaxExemptionReason", namespaces=NS)


def test_bad_invoice_is_not_exported():
    with pytest.raises(ExportError) as error:
        to_ubl(load("bad"))
    assert len(error.value.findings) == 7


@pytest.mark.parametrize("text,value", [
    ("12 000,50 DH", "12000.50"), ("12.000,50", "12000.50"), ("12,000.50", "12000.50"), ("12000.5", "12000.5"),
    ("12.000", "12000"), ("1 234 567,89", "1234567.89"), ("1.234.567", "1234567"), ("0,125", "0.125"), ("20 %", "20"),
    ("-5,00", "-5.00"), ("12\u202f000,00", "12000.00"), ("abc", None), ("", None)])
def test_amounts(text, value):
    assert parse_amount(text) == (Decimal(value) if value else None)


def test_pdf_example_matches_the_json():
    read, written = read_pdf((EXAMPLES / "good.pdf").read_bytes()), load()
    written.payment.reference = ""  # not printed on the PDF
    assert read == written


def test_unclear_text_is_left_empty():
    draft = read_text("FACTURE\nClient : Untel\nICE : 001234567000062\nmerci")
    assert draft.seller.ice == draft.client.ice == "" and draft.seller.name == "" and draft.number == ""


@pytest.mark.parametrize("data", [b"", b"hello", b"%PDF-1.4 broken"])
def test_broken_pdf(data):
    with pytest.raises(UnreadablePdf):
        read_pdf(data)


def test_scan_is_explained():
    from reportlab.pdfgen import canvas
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer)
    page.rect(10, 10, 100, 100)
    page.save()
    with pytest.raises(UnreadablePdf, match="scan"):
        read_pdf(buffer.getvalue())


def test_api():
    good, bad = (json.loads((EXAMPLES / f"{n}.json").read_text(encoding="utf-8")) for n in ("good", "bad"))
    assert client.post("/api/check", json=good).json()["valid"] is True
    answer = client.post("/api/check?lang=fr", json=bad).json()
    assert answer["valid"] is False and answer["computed"]["vat"] == "2030.00"
    assert any("manque" in f["message"] for f in answer["findings"])
    assert client.post("/api/ubl", json=good).content.startswith(b"<?xml")
    assert client.post("/api/ubl", json=bad).status_code == 422
    assert client.post("/api/check?lang=xx", json=good).status_code == 422
    assert client.post("/api/check", json={"lines": [{"quantity": "NaN"}]}).status_code == 422
    assert "Oussama Essabti" in client.get("/").text


def test_api_upload():
    data = (EXAMPLES / "good.pdf").read_bytes()
    assert client.post("/api/read-pdf", files={"file": ("a.pdf", data)}).json()["number"] == "FA-2026-0042"
    assert client.post("/api/read-pdf", files={"file": ("a.pdf", b"no")}).status_code == 422
    assert client.post("/api/check", content=b"x" * (MAX_UPLOAD + 1)).status_code == 413
    assert client.post("/api/check", content=iter([b"{}"])).status_code == 411


def test_command_line(tmp_path, capsys):
    good, bad = str(EXAMPLES / "good.json"), str(EXAMPLES / "bad.json")
    assert main(["check", good]) == 0 and "OK" in capsys.readouterr().out
    assert main(["check", good, bad]) == 1 and "FA-2026-0043" in capsys.readouterr().out
    assert main(["ubl", good, "-o", str(tmp_path / "a.xml")]) == 0 and (tmp_path / "a.xml").stat().st_size > 1000
    assert main(["ubl", bad]) == 2 and main(["check", "missing.json"]) == 2
    (tmp_path / "typo.json").write_text('{"nubmer": "1"}')
    assert main(["check", str(tmp_path / "typo.json")]) == 2 and "nubmer" in capsys.readouterr().err
