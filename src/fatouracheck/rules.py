"""
The checks. No AI: the same invoice always gives the same result.

CGI = Code général des impôts, 2026 edition. Severity:
  error    a detail the law asks for is missing, or the numbers are wrong
  warning  probably a mistake, or required only for some businesses
  info     good to know
"""
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional

from .ice import ice_key, ice_problem
from .messages import message
from .models import Invoice, Line, Party

ART_145_III = "CGI art. 145-III"
ART_145_VIII = "CGI art. 145-VIII"
RATES_SINCE_2026 = (Decimal(0), Decimal(10), Decimal(20))
NEW_RATES = date(2026, 1, 1)
HAS_REFERENCE = ("cheque", "transfer", "bill")


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    field: str
    message: str
    law: Optional[str] = None

    def as_dict(self) -> Dict[str, Optional[str]]:
        return asdict(self)


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


def check(invoice: Invoice, lang: str = "en", today: Optional[date] = None) -> List[Finding]:
    """Every problem found, errors first."""
    found: List[Finding] = []

    def add(code: str, severity: str, field: str, law: Optional[str] = None, **values) -> None:
        found.append(Finding(code, severity, field, message(code, lang, **values), law))

    # Article 145 does not apply to auto-entrepreneurs (145-XI), so only the basics are asked of them.
    standard = invoice.seller_regime == "standard"

    _identity(invoice, standard, add)
    if standard or invoice.client.ice:
        _ice(invoice.client, "client", required=invoice.client_type == "business", add=add)

    if not invoice.number:
        add("number_missing", "error", "number", ART_145_III if standard else None)
    if not invoice.issue_date:
        add("date_missing", "error", "issue_date", ART_145_III if standard else None)
    else:
        if invoice.issue_date > (today or date.today()):
            add("date_future", "warning", "issue_date")
        if invoice.due_date and invoice.due_date < invoice.issue_date:
            add("due_before_issue", "warning", "due_date")

    if not invoice.lines:
        add("no_lines", "error", "lines", ART_145_III if standard else None)
    for i, line in enumerate(invoice.lines):
        _line(line, i, standard, invoice.issue_date, add)
    if invoice.lines:
        _vat_and_totals(invoice, standard, add)

    if not invoice.payment.method:
        add("payment_missing", "error" if standard else "warning", "payment.method", ART_145_III if standard else None)
    elif invoice.payment.method in HAS_REFERENCE and not invoice.payment.reference:
        add("payment_reference", "warning", "payment.reference", ART_145_III if standard else None)
    elif invoice.payment.method == "cash":
        add("cash_stamp", "info", "payment.method", "CGI art. 252")

    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(found, key=lambda f: order[f.severity])


def _identity(invoice: Invoice, standard: bool, add) -> None:
    seller, client = invoice.seller, invoice.client
    law = ART_145_III if standard else None
    if not seller.name:
        add("seller_name", "error", "seller.name", law)
    if not client.name:
        add("client_name", "error", "client.name", law)
    if not standard:
        if seller.ice:
            _ice(seller, "seller", required=False, add=add)
        return
    if not seller.address:
        add("seller_address", "warning", "seller.address")
    if not client.address:
        add("client_address", "error", "client.address", law)
    if not seller.tax_id:
        add("if_missing", "error", "seller.tax_id", law)
    elif not re.fullmatch(r"[0-9 ]+", seller.tax_id):
        add("if_format", "warning", "seller.tax_id")
    if not seller.business_tax_id:
        add("tp_missing", "error", "seller.business_tax_id", law)
    if not seller.trade_register:
        add("rc_missing", "warning", "seller.trade_register", "Code de commerce art. 49")
    _ice(seller, "seller", required=True, add=add)
    if seller.ice and seller.ice == client.ice:
        add("same_ice", "warning", "client.ice")


def _ice(party: Party, who: str, required: bool, add) -> None:
    field = f"{who}.ice"
    if not party.ice:
        if required:
            add(f"{who}_ice_missing", "error", field, ART_145_VIII if who == "seller" else ART_145_III)
        return
    problem = ice_problem(party.ice)
    if problem == "format":
        add("ice_format", "error", field, count=len(re.sub(r"[^0-9]", "", party.ice)))
    elif problem == "key":
        digits = re.sub(r"[^0-9]", "", party.ice)
        add("ice_key", "error", field, found=digits[13:], expected=ice_key(digits[:13]))


def _line(line: Line, i: int, standard: bool, issued: Optional[date], add) -> None:
    n, law = i + 1, ART_145_III if standard else None
    if not line.description:
        add("line_description", "error", f"lines.{i}.description", law, n=n)
    if line.quantity is None:
        add("line_quantity", "error", f"lines.{i}.quantity", law, n=n)
    if line.unit_price is None:
        add("line_price", "error", f"lines.{i}.unit_price", law, n=n)
    if line.quantity is not None and line.unit_price is not None:
        if line.amount() < 0:
            add("line_negative", "error", f"lines.{i}.total", n=n)
        if line.total is not None and abs(line.total - line.amount()) > Decimal("0.01"):
            add("line_total", "error", f"lines.{i}.total", n=n, found=_money(line.total), expected=_money(line.amount()))
    # Older invoices used 7%, 14% and transition rates, so their rates are not judged.
    if line.vat_rate not in RATES_SINCE_2026 and (issued is None or issued >= NEW_RATES):
        add("vat_rate", "error", f"lines.{i}.vat_rate", "CGI art. 98-99", n=n, rate=f"{line.vat_rate.normalize():f}")


def _vat_and_totals(invoice: Invoice, standard: bool, add) -> None:
    charges_vat = any(line.vat_rate > 0 for line in invoice.lines)
    if standard:
        if any(line.vat_rate == 0 for line in invoice.lines) and not invoice.exemption_reason:
            add("exemption_missing", "error", "exemption_reason", "CGI art. 91, 92, 94")
    elif charges_vat:
        add("ae_vat", "error", "lines", "CGI art. 91")

    if any(line.quantity is None or line.unit_price is None for line in invoice.lines):
        return  # already reported; totals cannot be checked
    printed, computed = invoice.totals, invoice.computed_totals()
    # Software may round each line or each rate: allow one cent per line.
    slack = max(Decimal("0.02"), Decimal("0.01") * len(invoice.lines))
    if printed.vat is None and charges_vat:
        add("vat_total_missing", "error", "totals.vat", ART_145_III)
    for name in ("before_vat", "with_vat"):
        if getattr(printed, name) is None:
            add(f"{name}_missing", "warning", f"totals.{name}")
    for name in ("before_vat", "vat", "with_vat"):
        found, expected = getattr(printed, name), getattr(computed, name)
        if found is not None and abs(found - expected) > slack:
            add(f"{name}_wrong", "error", f"totals.{name}", found=_money(found), expected=_money(expected))


def check_series(numbers: List[str], lang: str = "en") -> List[Finding]:
    """Invoice numbers must follow a continuous series: report repeated and missing numbers."""
    found = [Finding("series_repeated", "error", "number", message("series_repeated", lang, number=number), ART_145_III)
             for number, times in Counter(numbers).items() if times > 1]
    # The counter is the last run of digits that is not a year: FA-2026-0012, 0012/2026.
    groups: Dict[tuple, List[tuple]] = defaultdict(list)
    for number in set(numbers):
        runs = list(re.finditer(r"[0-9]+", number))
        runs = [m for m in runs if not re.fullmatch(r"20[0-9]{2}", m.group())] or runs[-1:]
        if runs:
            m = runs[-1]
            groups[(number[:m.start()], number[m.end():])].append((int(m.group()), len(m.group())))
    for (before, after), counters in groups.items():
        values = {value for value, _ in counters}
        width = min(length for _, length in counters)
        for low, high in zip(sorted(values), sorted(values)[1:]):
            if high - low > 1:
                first, last = (f"{before}{v:0{width}d}{after}" for v in (low + 1, high - 1))
                code = "series_gap" if first != last else "series_gap_one"
                found.append(Finding(code, "error", "number", message(code, lang, first=first, last=last), ART_145_III))
    return found
