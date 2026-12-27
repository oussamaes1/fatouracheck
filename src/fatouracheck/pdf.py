"""
Reads a French-language PDF invoice into a draft that a person must review.

It looks for labels ("ICE", "Total TTC", ...) in the PDF's own text. It does not
read scans or photos. A field it does not recognise is left empty, so an empty
field does not prove that the detail is missing from the invoice.
"""
import io
import re
import unicodedata
from datetime import date
from decimal import Decimal
from typing import BinaryIO, Dict, List, Optional, Union

import pdfplumber

from .models import Invoice, Line, Party, Payment, Totals

MAX_PAGES = 10
AMOUNT = r"-?[0-9](?:[0-9 .,\u00a0\u202f]*[0-9])?"
PAYMENT_WORDS = (("virement", "transfer"), ("cheque", "cheque"), ("espece", "cash"), ("carte", "card"),
                 ("prelevement", "direct_debit"), ("effet", "bill"), ("lettre de change", "bill"))
ADDRESS = (r"\s*(?:adresse\b|(?:n° ?)?[0-9]{1,4}(?: ?bis)?[ ,]+[a-z]|(?:rue|avenue|av|bd|boulevard|lot|lotissement|quartier|hay|"
           r"zone|route|km|residence|immeuble|imm|angle|place)\b)")
COLUMNS = {"description": ("designation", "description", "libelle", "article", "prestation"),
           "quantity": ("qte", "quantite", "qty"), "unit_price": ("p.u", "pu", "prix"),
           "vat_rate": ("tva",), "discount": ("remise",), "total": ("total", "montant")}


class UnreadablePdf(ValueError):
    """Not a PDF, protected, or without text (a scan)."""


def _plain(text: str) -> str:
    """Lower case without accents, keeping the length so positions still match."""
    out = []
    for char in text:
        base = unicodedata.normalize("NFD", char)[0]
        low = base.lower()
        out.append(low if len(low) == 1 else base)
    return "".join(out)


def parse_amount(text: str) -> Optional[Decimal]:
    """'12 000,50', '12.000,50', '12,000.50' and '12000.5' all work."""
    found = re.search(AMOUNT, text or "")
    if not found:
        return None
    value = re.sub(r"[\s\u00a0\u202f]", "", found.group())
    last = max(value.rfind(","), value.rfind("."))
    if last >= 0:
        both = "," in value and "." in value
        repeated = value.count(value[last]) > 1
        three_after = len(value) - last - 1 == 3
        # '12.000' or '12,000' with nothing else: a thousands separator.
        if repeated or (three_after and not both and value[:last].lstrip("-") not in ("", "0")):
            value = re.sub(r"[.,]", "", value)
        else:
            value = re.sub(r"[.,]", "", value[:last]) + "." + value[last + 1:]
    return Decimal(value)


def _date(text: str) -> Optional[date]:
    found = re.search(r"\b([0-9]{1,2})[/.-]([0-9]{1,2})[/.-]([0-9]{4})\b", text)
    try:
        return date(int(found[3]), int(found[2]), int(found[1])) if found else None
    except ValueError:
        return None


def _after(pattern: str, plain: str, text: str) -> str:
    """The original text captured by group 1 of a pattern matched on the plain text."""
    found = re.search(pattern, plain, re.M)
    return text[found.start(1):found.end(1)].strip() if found else ""


def _ices(plain: str) -> List[tuple]:
    return [(m.start(), re.sub(r"\D", "", m[1]))
            for m in re.finditer(r"\bi\.?c\.?e\b\.?[^0-9\n]{0,15}([0-9][0-9 ]{12,22}[0-9])", plain)]


def _address(plain: str, text: str, start: int) -> str:
    """The first of the next few lines that starts like an address."""
    position = start
    for line in plain[start:].split("\n")[:4]:
        if re.match(ADDRESS, line):
            return text[position:position + len(line)].strip(" :")[:500]
        position += len(line) + 1
    return ""


def _lines(tables: List[List[List[Optional[str]]]]) -> List[Line]:
    result = []
    for table in tables:
        columns: Dict[str, int] = {}
        for row in table:
            cells = [(cell or "").replace("\n", " ").strip() for cell in row]
            if not columns:
                for i, cell in enumerate(map(_plain, cells)):
                    name = next((n for n, words in COLUMNS.items() if any(cell.startswith(w) for w in words)), None)
                    if name and name not in columns:
                        columns[name] = i
                if not {"description", "quantity", "unit_price"} <= set(columns):
                    columns = {}
                continue
            get = {name: cells[i] for name, i in columns.items()}
            quantity, price = parse_amount(get["quantity"]), parse_amount(get["unit_price"])
            if not get["description"] or quantity is None or price is None:
                continue
            values = {"description": get["description"][:500], "quantity": quantity, "unit_price": price,
                      "total": parse_amount(get.get("total", ""))}
            rate = parse_amount(get.get("vat_rate", ""))
            if rate is not None and rate <= 100:
                values["vat_rate"] = rate
            if "%" not in get.get("discount", ""):
                values["discount"] = parse_amount(get.get("discount", "")) or Decimal(0)
            result.append(Line(**values))
    return result


def read_pdf(source: Union[bytes, BinaryIO]) -> Invoice:
    """A draft invoice. Raises UnreadablePdf when there is no text to read."""
    try:
        with pdfplumber.open(io.BytesIO(source) if isinstance(source, bytes) else source) as pdf:
            pages = pdf.pages[:MAX_PAGES]
            text = "\n".join(page.extract_text() or "" for page in pages)
            tables = [table for page in pages for table in page.extract_tables()]
    except Exception as exc:  # pdfplumber raises many unrelated types for a broken file
        raise UnreadablePdf("This file could not be read as a PDF.") from exc
    if len(text.strip()) < 20:
        raise UnreadablePdf("This PDF has no text. It is probably a scan or a photo.")
    return read_text(text, tables)


def read_text(text: str, tables: Optional[list] = None) -> Invoice:
    plain = _plain(text)
    client = re.search(r"^.*?\b(client|facture a|destinataire|doit)\b\s*:?", plain, re.M)
    at = client.end() if client else None

    seller, buyer = Party(), Party()
    ices = _ices(plain)
    if at is not None:
        after = [ice for position, ice in ices if position > at]
        before = [ice for position, ice in ices if position <= at]
        # Seller numbers are above the client block or in the footer below it.
        buyer.ice = after[0] if after and (before or len(after) > 1) else ""
        seller.ice = before[0] if before else (after[-1] if after else "")
        buyer.name = text[at:].split("\n")[0].strip(" :")[:500] or (text[at:].strip().split("\n") or [""])[0][:500]
    elif ices:
        seller.ice = ices[0][1]
    if len(ices) == 1 and at is not None:
        # One ICE next to a client label could belong to either side.
        seller.ice = buyer.ice = ""
    seller.name = text.strip().split("\n")[0].strip()[:500]
    if re.match(r"\s*facture\b", _plain(seller.name)):
        seller.name = ""
    seller.address = _address(plain, text, 0)
    if at is not None:
        buyer.address = _address(plain, text, at)
        if buyer.address == seller.address:
            seller.address = ""
    seller.tax_id = _after(r"\b(?:i\.?f\b\.?|identifiant\s+fiscal)[\s:n°.]*([0-9]{5,10})\b", plain, text)
    seller.trade_register = _after(r"\b(?:r\.?c\b\.?|registre d[eu] commerce)[ :n°.]*([0-9]{2,10}(?: [a-z]+)?)", plain, text)
    seller.business_tax_id = _after(
        r"\b(?:t\.?p\b\.?|taxe\s+professionnelle|patente)[\s:n°.]*([0-9]{5,10})\b", plain, text)

    issued = re.search(r"^.*\bdate\b(?!.{0,4}echeance)[^\n]*$", plain, re.M)
    due = re.search(r"\becheance\b[^\n]*", plain)
    paid = _after(r"\b(?:mode de |reglement par |paiement par )(?:paiement|reglement)?([^\n]+)", plain, text)
    method = next((m for word, m in PAYMENT_WORDS if word in _plain(paid)), None)

    def amount(label: str) -> Optional[Decimal]:
        return parse_amount(_after(rf"\b(?:{label})\b[^0-9\n-]*({AMOUNT})", plain, text))

    vat = [parse_amount(text[m.start(1):m.end(1)]) for m in re.finditer(
        rf"^\s*(?:total |montant )?(?:de la )?t\.?v\.?a\b\.?(?: *\(?[0-9]+(?:[.,][0-9]+)? ?%\)?)?[^0-9\n%]*({AMOUNT})[^0-9%\n]*$", plain, re.M)]
    return Invoice(
        number=_after(r"\bfacture\s*(?:n[°ou]?\.?|numero|#)?\s*:?\s*([a-z0-9][\w/.-]*[0-9][\w/.-]*)", plain, text)[:500],
        issue_date=_date(issued.group()) if issued else None,
        due_date=_date(due.group()) if due else None,
        seller=seller, client=buyer, lines=_lines(tables or [])[:1000],
        totals=Totals(before_vat=amount(r"total h\.?t|montant h\.?t"),
                      vat=sum(vat, Decimal(0)) if vat else None,
                      with_vat=amount(r"total t\.?t\.?c|montant t\.?t\.?c|net a payer")),
        payment=Payment(method=method),
        exemption_reason=_after(r"((?:exoner|tva non applicable|hors champ)[^\n]*)", plain, text)[:500],
    )
