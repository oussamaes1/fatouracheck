"""
Export to UBL 2.1.

Morocco has not published its technical specification yet. This is a standard
UBL 2.1 invoice with the Moroccan identifiers added; expect the mapping to
change once the specification is out.
"""
import re
import xml.etree.ElementTree as ET
from decimal import Decimal
from typing import List

from .models import Invoice, Party, cents
from .rules import Finding, check

NS = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
for _prefix, _uri in (("", NS), ("cac", CAC), ("cbc", CBC)):
    ET.register_namespace(_prefix, _uri)

# UNCL 4461 payment means codes
PAYMENT_CODES = {"cash": "10", "cheque": "20", "transfer": "30", "bill": "44", "card": "48", "direct_debit": "49",
                 "other": "1"}


class ExportError(ValueError):
    """The invoice still has errors, so it is not exported."""

    def __init__(self, findings: List[Finding]):
        self.findings = findings
        super().__init__("; ".join(f.message for f in findings))


def _clean(text: str) -> str:
    """Drop control characters that XML 1.0 forbids."""
    return re.sub(r"[^\t\n\r\u0020-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]", "", text)


def _value(parent: ET.Element, tag: str, text, **attributes) -> ET.Element:
    element = ET.SubElement(parent, f"{{{CBC}}}{tag}", attributes)
    element.text = _clean(str(text))
    return element


def _group(parent: ET.Element, tag: str) -> ET.Element:
    return ET.SubElement(parent, f"{{{CAC}}}{tag}")


def _plain(value: Decimal) -> str:
    return f"{value.normalize():f}"


def _digits(ice: str) -> str:
    return re.sub(r"[^0-9]", "", ice)


def _party(parent: ET.Element, role: str, party: Party) -> None:
    node = _group(_group(parent, role), "Party")
    for scheme, number in (("ICE", _digits(party.ice)), ("IF", party.tax_id), ("TP", party.business_tax_id),
                           ("RC", party.trade_register)):
        if number:
            _value(_group(node, "PartyIdentification"), "ID", number, schemeID=scheme)
    _value(_group(node, "PartyName"), "Name", party.name)
    if party.address:
        _value(_group(_group(node, "PostalAddress"), "AddressLine"), "Line", party.address)
    if party.tax_id:
        scheme = _group(node, "PartyTaxScheme")
        _value(scheme, "CompanyID", party.tax_id)
        _value(_group(scheme, "TaxScheme"), "ID", "VAT")
    _value(_group(node, "PartyLegalEntity"), "RegistrationName", party.name)


def _tax_category(parent: ET.Element, tag: str, rate: Decimal, reason: str) -> None:
    category = _group(parent, tag)
    _value(category, "ID", "S" if rate else "E")
    _value(category, "Percent", _plain(rate))
    if not rate and reason:
        _value(category, "TaxExemptionReason", reason)
    _value(_group(category, "TaxScheme"), "ID", "VAT")


def to_ubl(invoice: Invoice, lang: str = "en") -> bytes:
    """UBL 2.1 XML. Raises ExportError while the invoice has errors."""
    errors = [f for f in check(invoice, lang) if f.severity == "error"]
    if errors:
        raise ExportError(errors)
    reason = invoice.exemption_reason
    if invoice.seller_regime == "auto_entrepreneur" and not reason:
        reason = "TVA non applicable, article 91 du CGI"
    money = {"currencyID": invoice.currency}
    totals = invoice.computed_totals()

    root = ET.Element(f"{{{NS}}}Invoice")
    _value(root, "UBLVersionID", "2.1")
    _value(root, "ID", invoice.number)
    _value(root, "IssueDate", invoice.issue_date.isoformat())
    if invoice.due_date:
        _value(root, "DueDate", invoice.due_date.isoformat())
    _value(root, "InvoiceTypeCode", "380")
    _value(root, "DocumentCurrencyCode", invoice.currency)
    _party(root, "AccountingSupplierParty", invoice.seller)
    _party(root, "AccountingCustomerParty", invoice.client)
    if invoice.payment.method:
        means = _group(root, "PaymentMeans")
        _value(means, "PaymentMeansCode", PAYMENT_CODES[invoice.payment.method])
        if invoice.payment.reference:
            _value(means, "PaymentID", invoice.payment.reference)

    tax = _group(root, "TaxTotal")
    _value(tax, "TaxAmount", totals.vat, **money)
    for rate, base in invoice.bases_by_rate().items():
        subtotal = _group(tax, "TaxSubtotal")
        _value(subtotal, "TaxableAmount", cents(base), **money)
        _value(subtotal, "TaxAmount", cents(base * rate / 100), **money)
        _tax_category(subtotal, "TaxCategory", rate, reason)

    monetary = _group(root, "LegalMonetaryTotal")
    _value(monetary, "LineExtensionAmount", totals.before_vat, **money)
    _value(monetary, "TaxExclusiveAmount", totals.before_vat, **money)
    _value(monetary, "TaxInclusiveAmount", totals.with_vat, **money)
    _value(monetary, "PayableAmount", totals.with_vat, **money)

    for number, line in enumerate(invoice.lines, 1):
        node = _group(root, "InvoiceLine")
        _value(node, "ID", number)
        _value(node, "InvoicedQuantity", _plain(line.quantity), unitCode="C62")
        _value(node, "LineExtensionAmount", line.amount(), **money)
        if line.discount:
            allowance = _group(node, "AllowanceCharge")
            _value(allowance, "ChargeIndicator", "false")
            _value(allowance, "Amount", cents(line.discount), **money)
        item = _group(node, "Item")
        _value(item, "Name", line.description)
        _tax_category(item, "ClassifiedTaxCategory", line.vat_rate, "")
        _value(_group(node, "Price"), "PriceAmount", _plain(line.unit_price), **money)

    ET.indent(root)
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True)
